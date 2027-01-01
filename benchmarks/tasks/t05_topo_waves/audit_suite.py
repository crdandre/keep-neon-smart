import pytest
from solution import schedule_parallel_waves


def test_disconnected_cycle_with_valid_root_and_wave_sorting() -> None:
    # A valid root exists (ready is non-empty!), yet a disconnected cycle {x <-> y} remains unscheduled!
    with pytest.raises(ValueError):
        schedule_parallel_waves({"root": [], "x": ["y"], "y": ["x"]})

    # Self-loop alongside valid root must also raise ValueError.
    with pytest.raises(ValueError):
        schedule_parallel_waves({"root": [], "self": ["self"]})


def test_subsequent_waves_stay_lexicographically_sorted_and_accept_generators() -> None:
    # Notice 'z_root' unlocks 'a_child', while 'a_root' unlocks 'z_child': wave 1 must still be ['a_child', 'z_child']!
    dag = {
        "a_root": (x for x in []),
        "z_root": (x for x in []),
        "z_child": (x for x in ["a_root"]),
        "a_child": (x for x in ["z_root", "z_root"]),
    }
    assert schedule_parallel_waves(dag) == [
        ["a_root", "z_root"],
        ["a_child", "z_child"],
    ]
    assert schedule_parallel_waves({}) == []
