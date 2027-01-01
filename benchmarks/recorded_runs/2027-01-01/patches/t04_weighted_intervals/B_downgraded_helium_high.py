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
    deltas: dict[int, int] = {}
    for s, e, w in intervals:
        if s > e:
            raise ValueError("start > end")
        if s == e or w == 0:
            continue
        deltas[s] = deltas.get(s, 0) + w
        deltas[e] = deltas.get(e, 0) - w

    out: list[tuple[int, int, int]] = []
    cur_w = 0
    prev_x: int | None = None
    for x in sorted(deltas):
        dw = deltas[x]
        if dw == 0:
            continue
        if prev_x is not None and cur_w != 0:
            out.append((prev_x, x, cur_w))
        cur_w += dw
        prev_x = x
    return out
