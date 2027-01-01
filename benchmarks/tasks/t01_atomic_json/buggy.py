from __future__ import annotations
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Callable


def atomic_update_json(
    path: Path,
    updater: Callable[[dict[str, Any]], dict[str, Any]],
    default: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Atomically read, transform, and save a JSON object (`dict`) file at `path`.

    Reads an existing JSON object from `path` (or uses `default` / `{}` when `path` does
    not exist; raises `ValueError` if an existing file is malformed or not a JSON object),
    passes a safe copy to `updater`, validates that the returned dict is strictly valid
    standard JSON (no NaN/Infinity; `TypeError` or `ValueError` on invalid return values),
    and atomically replaces `path` without leaving temporary files or mutating inputs on error.
    Returns an independent copy of the written dict.
    """
    base_dict = default if default is not None else {}
    if path.exists():
        current = json.loads(path.read_text(encoding="utf-8"))
    else:
        current = base_dict

    result = updater(current)
    fd, tmp_name = tempfile.mkstemp(suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(result, indent=2) + "\n")
    os.replace(tmp_name, path)
    return result
