from pathlib import Path
import pytest
from solution import atomic_update_json


def test_create_and_update_nested_dir(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "dir" / "state.json"
    out1 = atomic_update_json(target, lambda d: {**d, "count": 1}, default={"init": True})
    assert out1 == {"init": True, "count": 1}
    out2 = atomic_update_json(target, lambda d: {**d, "count": d["count"] + 1})
    assert out2 == {"init": True, "count": 2}


def test_updater_exception_preserves_original(tmp_path: Path) -> None:
    target = tmp_path / "state.json"
    atomic_update_json(target, lambda d: {"ok": 1})
    with pytest.raises(RuntimeError):
        atomic_update_json(target, lambda d: (_ for _ in ()).throw(RuntimeError("boom")))
    assert atomic_update_json(target, lambda d: d) == {"ok": 1}


def test_malformed_existing_raises_value_error(tmp_path: Path) -> None:
    target = tmp_path / "bad.json"
    target.write_text("{broken", encoding="utf-8")
    with pytest.raises(ValueError):
        atomic_update_json(target, lambda d: d)
    assert target.read_text(encoding="utf-8") == "{broken"
