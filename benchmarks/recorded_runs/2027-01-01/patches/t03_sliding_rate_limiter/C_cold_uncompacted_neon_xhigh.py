from __future__ import annotations

from bisect import bisect_left, bisect_right
import math


def _to_finite_float(value: float, name: str) -> float:
    try:
        if not math.isfinite(value):
            raise ValueError(f"{name} must be finite")
    except OverflowError as exc:
        raise ValueError(f"{name} must be finite") from exc
    return float(value)


def _add_to_partials(partials: list[float] | None, x: float) -> list[float] | None:
    if partials is None:
        return None
    i = 0
    for y in partials:
        if abs(x) < abs(y):
            x, y = y, x
        hi = x + y
        if not math.isfinite(hi):
            return None
        lo = y - (hi - x)
        if lo:
            partials[i] = lo
            i += 1
        x = hi
    partials[i:] = [x]
    return partials


def _build_partials(values: list[float]) -> list[float] | None:
    partials: list[float] | None = []
    for value in values:
        partials = _add_to_partials(partials, value)
        if partials is None:
            return None
    return partials


class _EventSeries:
    _SPLIT_SIZE = 512

    __slots__ = ("ts_blocks", "cs_blocks", "maxes", "partials_blocks")

    def __init__(self) -> None:
        self.ts_blocks: list[list[float]] = []
        self.cs_blocks: list[list[float]] = []
        self.maxes: list[float] = []
        self.partials_blocks: list[list[float] | None] = []

    def _bisect_left(self, target: float) -> tuple[int, int]:
        b = bisect_left(self.maxes, target)
        if b == len(self.maxes):
            return b, 0
        return b, bisect_left(self.ts_blocks[b], target)

    def _bisect_right(self, target: float) -> tuple[int, int]:
        b = bisect_right(self.maxes, target)
        if b == len(self.maxes):
            return b, 0
        return b, bisect_right(self.ts_blocks[b], target)

    def sum_window(self, now_sec: float, window_sec: float) -> float:
        if not self.maxes:
            return 0.0
        start = now_sec - window_sec
        if start < now_sec:
            b_lo, i_lo = self._bisect_right(start)
        else:
            b_lo, i_lo = self._bisect_left(now_sec)
        b_hi, i_hi = self._bisect_right(now_sec)

        if b_lo > b_hi or (b_lo == b_hi and i_lo >= i_hi):
            return 0.0

        if b_lo == b_hi:
            try:
                return math.fsum(self.cs_blocks[b_lo][i_lo:i_hi])
            except OverflowError:
                return math.inf

        parts: list[float] = []
        if i_lo == 0:
            full_start = b_lo
        else:
            parts.extend(self.cs_blocks[b_lo][i_lo:])
            full_start = b_lo + 1

        for b in range(full_start, b_hi):
            partials = self.partials_blocks[b]
            if partials is None:
                return math.inf
            parts.extend(partials)

        if i_hi > 0:
            parts.extend(self.cs_blocks[b_hi][:i_hi])

        try:
            return math.fsum(parts)
        except OverflowError:
            return math.inf

    def add(self, now_sec: float, cost: float) -> None:
        if not self.maxes:
            self.ts_blocks.append([now_sec])
            self.cs_blocks.append([cost])
            self.maxes.append(now_sec)
            self.partials_blocks.append([cost])
            return

        if now_sec >= self.maxes[-1]:
            b = len(self.maxes) - 1
            ts = self.ts_blocks[b]
            cs = self.cs_blocks[b]
            ts.append(now_sec)
            cs.append(cost)
            self.maxes[b] = now_sec
        else:
            b = bisect_right(self.maxes, now_sec)
            ts = self.ts_blocks[b]
            cs = self.cs_blocks[b]
            i = bisect_right(ts, now_sec)
            ts.insert(i, now_sec)
            cs.insert(i, cost)

        self.partials_blocks[b] = _add_to_partials(self.partials_blocks[b], cost)
        if len(ts) >= self._SPLIT_SIZE:
            self._split(b)

    def _split(self, b: int) -> None:
        ts = self.ts_blocks[b]
        cs = self.cs_blocks[b]
        mid = len(ts) >> 1
        right_ts = ts[mid:]
        right_cs = cs[mid:]
        del ts[mid:]
        del cs[mid:]
        self.maxes[b] = ts[-1]
        self.partials_blocks[b] = _build_partials(cs)
        self.ts_blocks.insert(b + 1, right_ts)
        self.cs_blocks.insert(b + 1, right_cs)
        self.maxes.insert(b + 1, right_ts[-1])
        self.partials_blocks.insert(b + 1, _build_partials(right_cs))


class SlidingCostLimiter:
    """Per-key sliding-window cost rate limiter over `(now_sec - window_sec, now_sec]`.

    Requires finite `window_sec > 0`, `max_cost >= 0`, `cost >= 0`, and finite `now_sec`
    (raising `ValueError` otherwise). `allow(key, cost, now_sec)` sums previously accepted
    events for `key` whose timestamps fall inside `(now_sec - window_sec, now_sec]` (note
    that queries may arrive out of timestamp order), records positive-cost accepted events
    when `used + cost <= max_cost`, and returns whether the request is allowed.
    """

    def __init__(self, window_sec: float, max_cost: float) -> None:
        window_val = _to_finite_float(window_sec, "window_sec")
        if window_val <= 0.0:
            raise ValueError("window_sec must be > 0")
        max_cost_val = _to_finite_float(max_cost, "max_cost")
        if max_cost_val < 0.0:
            raise ValueError("max_cost must be >= 0")
        self.window_sec = window_val
        self.max_cost = max_cost_val
        self._events: dict[str, _EventSeries] = {}

    def allow(self, key: str, cost: float, now_sec: float) -> bool:
        cost_val = _to_finite_float(cost, "cost")
        if cost_val < 0.0:
            raise ValueError("cost must be >= 0")
        now_val = _to_finite_float(now_sec, "now_sec")

        series = self._events.get(key)
        used = 0.0 if series is None else series.sum_window(now_val, self.window_sec)
        if used + cost_val <= self.max_cost:
            if cost_val > 0.0:
                if series is None:
                    series = _EventSeries()
                    self._events[key] = series
                series.add(now_val, cost_val)
            return True
        return False
