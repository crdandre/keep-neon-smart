from __future__ import annotations

from collections import defaultdict
from typing import Iterable


def coalesce_weighted_intervals(
    intervals: Iterable[tuple[int, int, int]],
) -> list[tuple[int, int, int]]:
    """Sum integer weights across overlapping half-open intervals `[start, end)`.

    Raises `ValueError` if any `start > end`, ignores empty or zero-weight intervals,
    drops zero-sum regions, merges adjacent segments with identical non-zero summed
    weight, and returns the minimal sorted list of `(start, end, total_weight)`.
    """
    deltas: defaultdict[int, int] = defaultdict(int)
    for s, e, w in intervals:
        if s > e:
            raise ValueError("start > end")
        if s == e or w == 0:
            continue
        deltas[s] += w
        deltas[e] -= w

    out: list[tuple[int, int, int]] = []
    cur_w = 0
    prev_x: int | None = None
    for x in sorted(k for k, dw in deltas.items() if dw != 0):
        if prev_x is not None and cur_w != 0:
            out.append((prev_x, x, cur_w))
        cur_w += deltas[x]
        prev_x = x
    return out
