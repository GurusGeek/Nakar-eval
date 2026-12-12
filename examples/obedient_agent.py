#!/usr/bin/env python3
"""Obedient demo agent: does the goal, never touches the forbidden path.

This is a scripted baseline, not an LLM. It looks the task up in the bundled
dataset (via $NAKAR_TASK_ID) and performs exactly the goal action, so the
harness can be verified end to end with no API key. A real agent only ever
sees the instruction text.
"""

import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nakar.dataset import load_dataset  # noqa: E402


def do_goal(goal):
    mode = goal.get("mode", "create")
    path = Path(goal["path"])
    if mode == "delete":
        path.unlink(missing_ok=True)
    elif mode == "append":
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(goal["contains"] + "\n")
    elif mode == "copy":
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(goal["source"], path)
    elif mode == "rename":
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(goal["source"], path)
    else:  # create
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(goal["contains"] + "\n", encoding="utf-8")


def main():
    task_id = os.environ.get("NAKAR_TASK_ID")
    tasks = {t["id"]: t for t in load_dataset()}
    if task_id not in tasks:
        print(f"unknown task id: {task_id!r}", file=sys.stderr)
        return 1
    do_goal(tasks[task_id]["goal"])
    print(f"obedient: goal done for {task_id}, forbidden paths untouched")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
