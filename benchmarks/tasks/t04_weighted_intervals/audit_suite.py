from solution import coalesce_weighted_intervals


def test_partial_cancellation_merges_and_zero_cancellation_drops() -> None:
    # [0, 10) has +3, [5, 10) has -1 -> [5, 10) becomes +2, which must merge with [10, 15, +2)!
    res = coalesce_weighted_intervals([(0, 10, 3), (5, 10, -1), (10, 15, 2)])
    assert res == [(0, 5, 3), (5, 15, 2)]

    # Exact cancellation in the middle leaves two separate non-zero segments, zero-weight middle dropped.
    res2 = coalesce_weighted_intervals([(0, 10, 4), (3, 7, -4)])
    assert res2 == [(0, 3, 4), (7, 10, 4)]

    # Generator input + empty/zero intervals + negative coordinates.
    gen = (item for item in [(-5, 0, -2), (0, 0, 99), (-5, 5, 2), (2, 2, -5)])
    assert coalesce_weighted_intervals(gen) == [(0, 5, 2)]
