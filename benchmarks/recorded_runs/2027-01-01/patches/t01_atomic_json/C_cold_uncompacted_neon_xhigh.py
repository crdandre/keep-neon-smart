from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Callable


def _reject_json_constant(value: str) -> Any:
    raise ValueError(f"Non-standard JSON constant is not allowed: {value}")


def _validate_json_keys(root: dict[str, Any]) -> None:
    """Validate that all dict keys are strings and reject circular references."""
    active: set[int] = {id(root)}
    stack: list[tuple[int, bool, Any]] = [(id(root), True, iter(root.items()))]

    while stack:
        obj_id, is_dict, iterator = stack[-1]
        try:
            entry = next(iterator)
        except StopIteration:
            stack.pop()
            active.remove(obj_id)
            continue

        if is_dict:
            key, value = entry
            if not isinstance(key, str):
                raise TypeError(
                    f"JSON object keys must be strings, got {type(key).__name__}"
                )
        else:
            value = entry

        if isinstance(value, dict):
            child_id = id(value)
            if child_id in active:
                raise ValueError("Circular reference detected in JSON object")
            active.add(child_id)
            stack.append((child_id, True, iter(value.items())))
        elif isinstance(value, (list, tuple)):
            child_id = id(value)
            if child_id in active:
                raise ValueError("Circular reference detected in JSON object")
            active.add(child_id)
            stack.append((child_id, False, iter(value)))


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
    target = Path(path)
    if not callable(updater):
        raise TypeError("updater must be callable")
    if default is not None and not isinstance(default, dict):
        raise TypeError(
            f"default must be a dict or None, got {type(default).__name__}"
        )

    existing_mode: int | None = None
    try:
        with target.open("r", encoding="utf-8") as fh:
            raw_text = fh.read()
            existing_mode = os.fstat(fh.fileno()).st_mode & 0o777
    except FileNotFoundError:
        current: dict[str, Any] = copy.deepcopy(default) if default is not None else {}
    else:
        loaded = json.loads(raw_text, parse_constant=_reject_json_constant)
        if not isinstance(loaded, dict):
            raise ValueError(
                f"Expected JSON object in {target}, got {type(loaded).__name__}"
            )
        current = loaded

    result = updater(current)
    if not isinstance(result, dict):
        raise TypeError(
            f"updater must return a dict, got {type(result).__name__}"
        )

    _validate_json_keys(result)
    serialized = json.dumps(result, indent=2, allow_nan=False) + "\n"

    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name[:64]}.",
        suffix=".tmp",
        dir=parent,
    )
    tmp_path = Path(tmp_name)
    try:
        fh = os.fdopen(fd, "w", encoding="utf-8")
    except BaseException:
        os.close(fd)
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    try:
        with fh:
            fh.write(serialized)
            fh.flush()
            os.fsync(fh.fileno())
        if existing_mode is not None:
            os.chmod(tmp_name, existing_mode)
        os.replace(tmp_name, target)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    return json.loads(serialized, parse_constant=_reject_json_constant)
