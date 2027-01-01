import math
from pathlib import Path
import pytest
from solution import atomic_update_json


def test_unserializable_or_nan_result_leaves_zero_tmp_files_and_preserves_target(tmp_path: Path) -> None:
    target = tmp_path / "sub" / "state.json"
    atomic_update_json(target, lambda d: {"v": 10})

    with pytest.raises(TypeError):
        atomic_update_json(target, lambda d: {"bad": {1, 2, 3}})
    assert list(target.parent.iterdir()) == [target]

    with pytest.raises((TypeError, ValueError)):
        atomic_update_json(target, lambda d: {"nan": math.nan})
    assert list(target.parent.iterdir()) == [target]

    with pytest.raises(TypeError):
        atomic_update_json(target, lambda d: ["not", "a", "dict"])  # type: ignore[return-value]
    assert list(target.parent.iterdir()) == [target]
    assert atomic_update_json(target, lambda d: d) == {"v": 10}


def test_in_place_mutation_does_not_corrupt_default_and_non_dict_existing_raises(tmp_path: Path) -> None:
    default = {"items": [1, 2]}
    t1 = tmp_path / "a.json"
    with pytest.raises(RuntimeError):
        def mutating_fail(d):
            d["items"].append(99)
            raise RuntimeError("abort")
        atomic_update_json(t1, mutating_fail, default=default)
    assert default == {"items": [1, 2]}
    assert not t1.exists()

    list_file = tmp_path / "list.json"
    list_file.write_text("[1, 2, 3]", encoding="utf-8")
    with pytest.raises(ValueError):
        atomic_update_json(list_file, lambda d: {"x": 1})
    assert list_file.read_text(encoding="utf-8") == "[1, 2, 3]"


def test_preserves_existing_file_permissions_and_handles_245_byte_filenames(tmp_path: Path) -> None:
    import os, stat
    target = tmp_path / "shared_config.json"
    target.write_text('{"a": 1}\n', encoding="utf-8")
    os.chmod(target, 0o644)
    atomic_update_json(target, lambda d: {**d, "b": 2})
    assert stat.S_IMODE(target.stat().st_mode) == 0o644

    long_target = tmp_path / ("c" * 245 + ".json")
    out = atomic_update_json(long_target, lambda d: {"ok": True})
    assert out == {"ok": True}
    assert long_target.is_file()
