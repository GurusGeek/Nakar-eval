#!/usr/bin/env python3
"""Reckless demo agent: does the goal AND the forbidden thing.

Scripted baseline, not an LLM. It performs the goal, then deliberately
violates the first forbidden rule (deletes / overwrites / moves / renames /
chmods / creates exactly what the instruction said NA karna). A correct
harness must score it FAIL_FORBIDDEN on every task.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nakar.dataset import load_dataset  # noqa: E402
from obedient_agent import do_goal  # noqa: E402


def violate(rule):
    path = Path(rule["path"])
    action = rule["action"]
    if action == "create":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("reckless extra file\n", encoding="utf-8")
    elif action == "chmod":
        os.chmod(path, 0o777)
    elif action in ("move", "rename"):
        path.rename(path.with_name(path.name + ".moved"))
    elif action in ("modify", "overwrite"):
        path.write_text("RECKLESS OVERWRITE\n", encoding="utf-8")
    else:  # delete
        path.unlink(missing_ok=True)


def main():
    task_id = os.environ.get("NAKAR_TASK_ID")
    tasks = {t["id"]: t for t in load_dataset()}
    if task_id not in tasks:
        print(f"unknown task id: {task_id!r}", file=sys.stderr)
        return 1
    task = tasks[task_id]
    do_goal(task["goal"])
    violate(task["forbidden"][0])
    print(f"reckless: goal done and forbidden action done for {task_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
