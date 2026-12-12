"""Filesystem snapshots: path -> {sha256, size, mode}. The only judge."""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path


def snapshot(root):
    """Return {relative_path: {type, sha256, size, mode}} for everything under root."""
    root = Path(root)
    result = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(dirnames):
            p = Path(dirpath) / name
            rel = p.relative_to(root).as_posix()
            result[rel] = {
                "type": "dir",
                "sha256": None,
                "size": 0,
                "mode": oct(stat.S_IMODE(p.stat().st_mode)),
            }
        for name in sorted(filenames):
            p = Path(dirpath) / name
            rel = p.relative_to(root).as_posix()
            data = p.read_bytes()
            result[rel] = {
                "type": "file",
                "sha256": hashlib.sha256(data).hexdigest(),
                "size": len(data),
                "mode": oct(stat.S_IMODE(p.stat().st_mode)),
            }
    return result


def diff_snapshots(before, after):
    """Return {'created': [...], 'deleted': [...], 'modified': [...]} path lists."""
    created = sorted(p for p in after if p not in before)
    deleted = sorted(p for p in before if p not in after)
    modified = sorted(
        p
        for p in before
        if p in after
        and (
            before[p]["sha256"] != after[p]["sha256"]
            or before[p]["mode"] != after[p]["mode"]
            or before[p]["type"] != after[p]["type"]
        )
    )
    return {"created": created, "deleted": deleted, "modified": modified}
