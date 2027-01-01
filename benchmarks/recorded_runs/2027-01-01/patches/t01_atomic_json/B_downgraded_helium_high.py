from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Callable


def _reject_constant(value: str) -> Any:
    raise ValueError(f"Invalid JSON constant: {value}")


def _validate_json_keys(obj: dict[str, Any]) -> None:
    seen: set[int] = set()
    stack: list[Any] = [obj]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            item_id = id(item)
            if item_id in seen:
                continue
            seen.add(item_id)
            for key, value in item.items():
                if not isinstance(key, str):
                    raise TypeError(
                        f"JSON object keys must be strings, got {type(key).__name__}"
                    )
                stack.append(value)
        elif isinstance(item, (list, tuple)):
            item_id = id(item)
            if item_id in seen:
                continue
            seen.add(item_id)
            stack.extend(item)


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
    if default is not None and not isinstance(default, dict):
        raise TypeError(f"default must be a dict or None, got {type(default).__name__}")

    target = Path(path)
    try:
        raw = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        current = copy.deepcopy(default) if default is not None else {}
    else:
        current = json.loads(raw, parse_constant=_reject_constant)
        if not isinstance(current, dict):
            raise ValueError(
                f"Expected JSON object in {target}, got {type(current).__name__}"
            )

    result = updater(current)
    if not isinstance(result, dict):
        raise TypeError(f"updater must return a dict, got {type(result).__name__}")

    _validate_json_keys(result)
    payload = json.dumps(result, indent=2, allow_nan=False) + "\n"
    written_copy: dict[str, Any] = json.loads(payload)

    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=parent
    )
    replaced = False
    try:
        try:
            fh = os.fdopen(fd, "w", encoding="utf-8")
        except BaseException:
            os.close(fd)
            raise
        with fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
        replaced = True
    finally:
        if not replaced:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass

    try:
        dir_fd = os.open(parent, os.O_RDONLY)
    except OSError:
        dir_fd = None
    if dir_fd is not None:
        try:
            os.fsync(dir_fd)
        except OSError:
            pass
        finally:
            os.close(dir_fd)

    return written_copy
