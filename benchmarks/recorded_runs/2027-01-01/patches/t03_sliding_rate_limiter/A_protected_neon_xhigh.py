from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable
from itertools import chain
import math

_SPLIT_LIMIT = 512


def _add_exact(partials: list[float], x: float) -> None:
    """Add finite positive float `x` into a Shewchuk exact-sum expansion."""
    if partials and not math.isfinite(partials[-1]):
        return
    i = 0
    for y in partials:
        if abs(x) < abs(y):
            x, y = y, x
        hi = x + y
        if not math.isfinite(hi):
            partials[:] = [math.inf]
            return
        lo = y - (hi - x)
        if lo:
            partials[i] = lo
            i += 1
        x = hi
    partials[i:] = [x]


class _KeyEvents:
    """Chunked sorted event store supporting exact range sums over `(lo, hi]`."""

    __slots__ = ("maxes", "ts_chunks", "cost_chunks", "partials")

    def __init__(self, ts: float, cost: float) -> None:
        self.maxes: list[float] = [ts]
        self.ts_chunks: list[list[float]] = [[ts]]
        self.cost_chunks: list[list[float]] = [[cost]]
        self.partials: list[list[float]] = [[cost]]

    def add(self, ts: float, cost: float) -> None:
        maxes = self.maxes
        if ts >= maxes[-1]:
            c = len(maxes) - 1
            ts_chunk = self.ts_chunks[c]
            cost_chunk = self.cost_chunks[c]
            ts_chunk.append(ts)
            cost_chunk.append(cost)
            maxes[c] = ts
        else:
            c = bisect_right(maxes, ts)
            ts_chunk = self.ts_chunks[c]
            cost_chunk = self.cost_chunks[c]
            idx = bisect_right(ts_chunk, ts)
            ts_chunk.insert(idx, ts)
            cost_chunk.insert(idx, cost)
        _add_exact(self.partials[c], cost)
        if len(ts_chunk) >= _SPLIT_LIMIT:
            self._split(c)

    def _split(self, c: int) -> None:
        ts_chunk = self.ts_chunks[c]
        cost_chunk = self.cost_chunks[c]
        mid = len(ts_chunk) // 2

        right_ts = ts_chunk[mid:]
        right_cost = cost_chunk[mid:]
        del ts_chunk[mid:]
        del cost_chunk[mid:]

        self.maxes[c] = ts_chunk[-1]
        self.maxes.insert(c + 1, right_ts[-1])
        self.ts_chunks.insert(c + 1, right_ts)
        self.cost_chunks.insert(c + 1, right_cost)

        left_partials: list[float] = []
        for v in cost_chunk:
            _add_exact(left_partials, v)
        right_partials: list[float] = []
        for v in right_cost:
            _add_exact(right_partials, v)
        self.partials[c] = left_partials
        self.partials.insert(c + 1, right_partials)

    def sum_range(self, lo: float, hi: float) -> float:
        if lo >= hi:
            return 0.0
        maxes = self.maxes
        n_chunks = len(maxes)
        c_lo = bisect_right(maxes, lo)
        if c_lo == n_chunks:
            return 0.0
        c_hi = bisect_right(maxes, hi)

        if c_lo == c_hi:
            ts_chunk = self.ts_chunks[c_lo]
            i = bisect_right(ts_chunk, lo)
            j = bisect_right(ts_chunk, hi)
            if i >= j:
                return 0.0
            try:
                return math.fsum(self.cost_chunks[c_lo][i:j])
            except OverflowError:
                return math.inf

        ts_lo = self.ts_chunks[c_lo]
        i = bisect_right(ts_lo, lo)
        parts: list[Iterable[float]] = [self.cost_chunks[c_lo][i:]]
        for k in range(c_lo + 1, c_hi):
            parts.append(self.partials[k])
        if c_hi < n_chunks:
            ts_hi = self.ts_chunks[c_hi]
            j = bisect_right(ts_hi, hi)
            if j > 0:
                parts.append(self.cost_chunks[c_hi][:j])
        try:
            return math.fsum(chain.from_iterable(parts))
        except OverflowError:
            return math.inf


class SlidingCostLimiter:
    """Per-key sliding-window cost rate limiter over `(now_sec - window_sec, now_sec]`.

    Requires finite `window_sec > 0`, `max_cost >= 0`, `cost >= 0`, and finite `now_sec`
    (raising `ValueError` otherwise). `allow(key, cost, now_sec)` sums previously accepted
    events for `key` whose timestamps fall inside `(now_sec - window_sec, now_sec]` (note
    that queries may arrive out of timestamp order), records positive-cost accepted events
    when `used + cost <= max_cost`, and returns whether the request is allowed.
    """

    def __init__(self, window_sec: float, max_cost: float) -> None:
        if not math.isfinite(window_sec) or window_sec <= 0:
            raise ValueError("window_sec must be finite and > 0")
        if not math.isfinite(max_cost) or max_cost < 0:
            raise ValueError("max_cost must be finite and >= 0")
        self.window_sec = float(window_sec)
        self.max_cost = float(max_cost)
        self._events: dict[str, _KeyEvents] = {}

    def allow(self, key: str, cost: float, now_sec: float) -> bool:
        if not math.isfinite(cost) or cost < 0:
            raise ValueError("cost must be finite and >= 0")
        if not math.isfinite(now_sec):
            raise ValueError("now_sec must be finite")
        cost_f = float(cost)
        now_f = float(now_sec)

        events = self._events.get(key)
        used = 0.0 if events is None else events.sum_range(now_f - self.window_sec, now_f)
        if used + cost_f <= self.max_cost:
            if cost_f > 0.0:
                if events is None:
                    self._events[key] = _KeyEvents(now_f, cost_f)
                else:
                    events.add(now_f, cost_f)
            return True
        return False
