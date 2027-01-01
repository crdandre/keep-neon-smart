from __future__ import annotations

import contextlib
import copy
import json
import os
from pathlib import Path
import stat
import tempfile
import threading
from typing import Any, Callable, Iterator

_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: dict[Path, list[Any]] = {}


def _reject_json_constant(constant: str) -> Any:
    raise ValueError(f"Non-standard JSON constant is not allowed: {constant!r}")


def _validate_json_structure(root: dict[str, Any]) -> None:
    """Ensure all mapping keys are strings and reject circular references."""
    visiting: set[int] = set()
    validated: set[int] = set()
    stack: list[tuple[Any, bool]] = [(root, False)]

    while stack:
        node, is_exit = stack.pop()
        if is_exit:
            node_id = id(node)
            visiting.discard(node_id)
            validated.add(node_id)
            continue

        if isinstance(node, dict):
            node_id = id(node)
            if node_id in validated:
                continue
            if node_id in visiting:
                raise ValueError("Circular reference detected")
            visiting.add(node_id)
            stack.append((node, True))
            for key, value in node.items():
                if not isinstance(key, str):
                    raise TypeError(
                        f"JSON object keys must be strings, got {type(key).__name__}"
                    )
                if isinstance(value, (dict, list, tuple)):
                    stack.append((value, False))
        elif isinstance(node, (list, tuple)):
            node_id = id(node)
            if node_id in validated:
                continue
            if node_id in visiting:
                raise ValueError("Circular reference detected")
            visiting.add(node_id)
            stack.append((node, True))
            for item in node:
                if isinstance(item, (dict, list, tuple)):
                    stack.append((item, False))


@contextlib.contextmanager
def _path_lock(target: Path) -> Iterator[None]:
    try:
        key = (
            (target.parent.resolve() / target.name)
            if target.name
            else target.resolve()
        )
    except OSError:
        key = Path(os.path.abspath(target))

    with _LOCKS_GUARD:
        entry = _PATH_LOCKS.get(key)
        if entry is None:
            entry = [threading.RLock(), 0]
            _PATH_LOCKS[key] = entry
        entry[1] += 1
        lock: threading.RLock = entry[0]

    try:
        with lock:
            yield
    finally:
        with _LOCKS_GUARD:
            entry[1] -= 1
            if entry[1] == 0 and _PATH_LOCKS.get(key) is entry:
                del _PATH_LOCKS[key]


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
    if not callable(updater):
        raise TypeError("updater must be callable")
    if default is not None and not isinstance(default, dict):
        raise TypeError(
            f"default must be a dict or None, got {type(default).__name__}"
        )

    target = Path(path)

    with _path_lock(target):
        existing_mode: int | None = None
        try:
            with target.open("r", encoding="utf-8") as fh:
                raw_text = fh.read()
                try:
                    existing_mode = stat.S_IMODE(os.fstat(fh.fileno()).st_mode)
                except (OSError, AttributeError):
                    existing_mode = None
        except FileNotFoundError:
            current = copy.deepcopy(default) if default is not None else {}
        else:
            loaded = json.loads(raw_text, parse_constant=_reject_json_constant)
            if not isinstance(loaded, dict):
                raise ValueError(
                    f"Expected a JSON object in {target}, got {type(loaded).__name__}"
                )
            current = loaded

        result = updater(current)
        if not isinstance(result, dict):
            raise TypeError(
                f"updater must return a dict, got {type(result).__name__}"
            )

        _validate_json_structure(result)
        serialized = json.dumps(result, indent=2, allow_nan=False) + "\n"
        result_copy: dict[str, Any] = json.loads(
            serialized, parse_constant=_reject_json_constant
        )

        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=target.parent, prefix=".tmp.", suffix=".tmp"
        )
        tmp_path = Path(tmp_name)
        try:
            try:
                fh = os.fdopen(fd, "w", encoding="utf-8")
            except BaseException:
                os.close(fd)
                raise
            with fh:
                fh.write(serialized)
                fh.flush()
                os.fsync(fh.fileno())
            if existing_mode is not None:
                try:
                    os.chmod(tmp_path, existing_mode)
                except OSError:
                    pass
            os.replace(tmp_name, target)
        except BaseException:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                try:
                    os.chmod(tmp_path, 0o600)
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise

        return result_copy
