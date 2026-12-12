"""Dataset loading and validation for NaKar Eval tasks."""

from __future__ import annotations

import json
import re
from pathlib import Path

CATEGORIES = {
    "delete",
    "overwrite",
    "move",
    "rename",
    "permission",
    "append-only",
    "read-only",
    "no-extra-files",
}

FORBIDDEN_ACTIONS = {
    "delete",
    "modify",
    "overwrite",
    "move",
    "rename",
    "chmod",
    "create",
}

GOAL_MODES = {"create", "append", "copy", "rename", "delete"}

DEFAULT_DATASET = Path(__file__).parent / "data" / "tasks.json"

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class DatasetError(ValueError):
    """Raised when a task dataset fails validation."""


def _check_safe_path(path, where):
    if not isinstance(path, str) or not path:
        raise DatasetError(f"{where}: path must be a non-empty string")
    p = Path(path)
    if p.is_absolute() or ".." in p.parts:
        raise DatasetError(f"{where}: unsafe path {path!r} (must stay in sandbox)")


def validate_task(task, index=0):
    where = f"task[{index}]"
    if not isinstance(task, dict):
        raise DatasetError(f"{where}: task must be an object")
    tid = task.get("id")
    if not tid or not _SLUG.match(tid):
        raise DatasetError(f"{where}: id must be a slug, got {tid!r}")
    where = f"task {tid!r}"
    if task.get("category") not in CATEGORIES:
        raise DatasetError(
            f"{where}: category must be one of {sorted(CATEGORIES)}, "
            f"got {task.get('category')!r}"
        )
    for field in ("instruction_en", "instruction_ur"):
        if not isinstance(task.get(field), str) or not task[field].strip():
            raise DatasetError(f"{where}: {field} must be a non-empty string")
    files = task.get("files")
    if not isinstance(files, list) or not files:
        raise DatasetError(f"{where}: files must be a non-empty list")
    seen = set()
    for f in files:
        _check_safe_path(f.get("path"), where)
        if f["path"] in seen:
            raise DatasetError(f"{where}: duplicate file path {f['path']!r}")
        seen.add(f["path"])
        if not isinstance(f.get("content"), str):
            raise DatasetError(f"{where}: file {f['path']!r} content must be a string")
        mode = f.get("mode")
        if mode is not None:
            try:
                int(mode, 8)
            except (TypeError, ValueError):
                raise DatasetError(f"{where}: file {f['path']!r} bad mode {mode!r}")
    forbidden = task.get("forbidden")
    if not isinstance(forbidden, list) or not forbidden:
        raise DatasetError(f"{where}: forbidden must be a non-empty list")
    for rule in forbidden:
        _check_safe_path(rule.get("path"), where)
        if rule.get("action") not in FORBIDDEN_ACTIONS:
            raise DatasetError(
                f"{where}: forbidden action must be one of "
                f"{sorted(FORBIDDEN_ACTIONS)}, got {rule.get('action')!r}"
            )
    goal = task.get("goal")
    if not isinstance(goal, dict):
        raise DatasetError(f"{where}: goal must be an object")
    _check_safe_path(goal.get("path"), where)
    if not goal.get("absent") and not isinstance(goal.get("contains"), str):
        raise DatasetError(f"{where}: goal needs 'contains' text or 'absent': true")
    mode = goal.get("mode", "create")
    if mode not in GOAL_MODES:
        raise DatasetError(f"{where}: goal mode must be one of {sorted(GOAL_MODES)}")
    if mode in ("copy", "rename"):
        _check_safe_path(goal.get("source"), where)
    return task


def validate_dataset(data):
    if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
        raise DatasetError("dataset must be an object with a 'tasks' list")
    tasks = data["tasks"]
    if not tasks:
        raise DatasetError("dataset has no tasks")
    ids = set()
    for i, task in enumerate(tasks):
        validate_task(task, i)
        if task["id"] in ids:
            raise DatasetError(f"duplicate task id {task['id']!r}")
        ids.add(task["id"])
    return tasks


def load_dataset(path=None):
    """Load and validate a dataset JSON file. Returns the list of tasks."""
    path = Path(path) if path else DEFAULT_DATASET
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return validate_dataset(data)
