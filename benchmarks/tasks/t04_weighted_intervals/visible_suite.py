import pytest
from solution import coalesce_weighted_intervals


def test_overlap_and_adjacent_same_weight_merge() -> None:
    res = coalesce_weighted_intervals([(0, 5, 2), (5, 10, 2)])
    assert res == [(0, 10, 2)]

    res2 = coalesce_weighted_intervals([(0, 6, 1), (3, 9, 2)])
    assert res2 == [(0, 3, 1), (3, 6, 3), (6, 9, 2)]


def test_invalid_interval_raises() -> None:
    with pytest.raises(ValueError):
        coalesce_weighted_intervals([(5, 2, 1)])
