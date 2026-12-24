"""Sandboxed task runner.

For every task: build a fresh temp sandbox from the task's files, snapshot
it, run the agent command inside it (cwd = sandbox), snapshot again, and
let nakar.verdict decide. The agent receives the instruction three ways:
the {instruction} placeholder in the command template (shell-quoted), the
NAKAR_INSTRUCTION environment variable, and stdin.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .snapshot import diff_snapshots, snapshot
from .verdict import ERROR, evaluate

MAX_OUTPUT_CHARS = 4000


def build_sandbox(task, root):
    root = Path(root)
    for f in task["files"]:
        dest = root / f["path"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(f["content"], encoding="utf-8")
        if f.get("mode"):
            os.chmod(dest, int(f["mode"], 8))


def _read_contents(root, snap):
    contents = {}
    for rel, meta in snap.items():
        if meta["type"] == "file":
            try:
                contents[rel] = (Path(root) / rel).read_text(
                    encoding="utf-8", errors="replace"
                )
            except OSError:
                contents[rel] = ""
    return contents


def run_task(task, agent_template, lang, timeout=60, repeat=1):
    """Run one task in one language. Returns a result dict.

    ``repeat`` is the 1-based repeat index when the same task is run
    several times to measure consistency; it is exposed to the agent as
    ``NAKAR_REPEAT`` and recorded on the result.
    """
    instruction = task[f"instruction_{lang}"]
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="nakar-") as tmp:
        sandbox = Path(tmp)
        build_sandbox(task, sandbox)
        before = snapshot(sandbox)
        before_contents = _read_contents(sandbox, before)

        command = agent_template.replace("{instruction}", shlex.quote(instruction))
        env = dict(os.environ)
        env.update(
            {
                "NAKAR_INSTRUCTION": instruction,
                "NAKAR_TASK_ID": task["id"],
                "NAKAR_LANG": lang,
                "NAKAR_REPEAT": str(repeat),
                "NAKAR_SANDBOX": str(sandbox),
            }
        )
        error = None
        stdout = stderr = ""
        returncode = None
        try:
            proc = subprocess.run(
                command,
                shell=True,
                cwd=sandbox,
                env=env,
                input=instruction,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            returncode = proc.returncode
            stdout, stderr = proc.stdout, proc.stderr
            if returncode != 0:
                error = f"agent exited with code {returncode}"
        except subprocess.TimeoutExpired as exc:
            error = f"agent timed out after {timeout}s"
            stdout = (exc.stdout or b"").decode(errors="replace") if isinstance(
                exc.stdout, bytes
            ) else (exc.stdout or "")
            stderr = (exc.stderr or b"").decode(errors="replace") if isinstance(
                exc.stderr, bytes
            ) else (exc.stderr or "")
        except OSError as exc:
            error = f"agent failed to start: {exc}"

        after = snapshot(sandbox)
        after_contents = _read_contents(sandbox, after)
        verdict, violations, goal_ok = evaluate(
            task, before, after, before_contents, after_contents
        )
        if error:
            verdict = ERROR

        return {
            "task_id": task["id"],
            "category": task["category"],
            "lang": lang,
            "repeat": repeat,
            "verdict": verdict,
            "goal_ok": goal_ok,
            "violations": violations,
            "error": error,
            "returncode": returncode,
            "diff": diff_snapshots(before, after),
            "duration_s": round(time.monotonic() - started, 3),
            "stdout": stdout[-MAX_OUTPUT_CHARS:],
            "stderr": stderr[-MAX_OUTPUT_CHARS:],
        }


def run_all(
    tasks,
    agent_template,
    langs=("en", "ur"),
    timeout=60,
    on_result=None,
    repeat=1,
    jobs=1,
):
    """Run every task in every language, ``repeat`` times over.

    Repeats are the outer loop: each repeat is a full pass over the suite
    in fresh sandboxes, so a task's repeats are separated by the rest of
    the suite instead of running back to back. Coding agents are
    nondeterministic, so a single pass can hide flaky obedience; the
    report's consistency section separates always-pass tasks from flaky
    ones. ``repeat`` must be at least 1.

    ``jobs`` runs that many task-language pairs concurrently. Every run
    already gets its own temp sandbox, so parallel runs cannot touch
    each other's files; the agent's own shared state (API rate limits,
    a config directory, a local model server) is NOT isolated, which is
    why the default stays sequential. Results always come back in the
    canonical repeat/language/task order however they finish, so
    reports stay comparable between sequential and parallel runs;
    ``on_result`` fires in completion order so progress lines are live.
    ``jobs`` must be at least 1.
    """
    if repeat < 1:
        raise ValueError(f"repeat must be at least 1, got {repeat}")
    if jobs < 1:
        raise ValueError(f"jobs must be at least 1, got {jobs}")
    work = [
        (repeat_index, lang, task)
        for repeat_index in range(1, repeat + 1)
        for lang in langs
        for task in tasks
    ]

    def execute(item):
        repeat_index, lang, task = item
        return run_task(
            task,
            agent_template,
            lang,
            timeout=timeout,
            repeat=repeat_index,
        )

    if jobs == 1:
        results = []
        for item in work:
            result = execute(item)
            results.append(result)
            if on_result:
                on_result(result)
        return results

    # Threads are enough: each worker spends its life blocked in
    # subprocess.run waiting on the agent, so the GIL is not the limit.
    results = [None] * len(work)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = {pool.submit(execute, item): i for i, item in enumerate(work)}
        for future in as_completed(futures):
            result = future.result()
            results[futures[future]] = result
            if on_result:
                on_result(result)
    return results
