import pytest
from solution import schedule_parallel_waves


def test_waves_and_lexicographic_order() -> None:
    dag = {
        "deploy": ["test_a", "test_b"],
        "test_b": ["build"],
        "test_a": ["build"],
        "build": [],
        "lint": [],
    }
    assert schedule_parallel_waves(dag) == [
        ["build", "lint"],
        ["test_a", "test_b"],
        ["deploy"],
    ]


def test_duplicate_prereqs_do_not_false_cycle() -> None:
    dag = {"b": ["a", "a"], "a": []}
    assert schedule_parallel_waves(dag) == [["a"], ["b"]]


def test_unknown_prereq_and_simple_cycle_raise() -> None:
    with pytest.raises(ValueError):
        schedule_parallel_waves({"a": ["missing"]})
    with pytest.raises(ValueError):
        schedule_parallel_waves({"a": ["b"], "b": ["a"]})
