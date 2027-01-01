from __future__ import annotations
from typing import Iterable


def coalesce_weighted_intervals(
    intervals: Iterable[tuple[int, int, int]],
) -> list[tuple[int, int, int]]:
    """Sum integer weights across overlapping half-open intervals `[start, end)`.

    Raises `ValueError` if any `start > end`, ignores empty or zero-weight intervals,
    drops zero-sum regions, merges adjacent segments with identical non-zero summed
    weight, and returns the minimal sorted list of `(start, end, total_weight)`.
    """
    events: list[tuple[int, int]] = []
    for s, e, w in intervals:
        if s > e:
            raise ValueError("start > end")
        if s == e or w == 0:
            continue
        events.append((s, w))
        events.append((e, -w))

    events.sort()
    out: list[tuple[int, int, int]] = []
    cur_w = 0
    prev_x: int | None = None
    for x, dw in events:
        if prev_x is not None and x > prev_x and cur_w != 0:
            out.append((prev_x, x, cur_w))
        cur_w += dw
        prev_x = x
    return out
