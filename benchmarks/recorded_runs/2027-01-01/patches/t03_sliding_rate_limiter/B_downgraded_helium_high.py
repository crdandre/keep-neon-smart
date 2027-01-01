from __future__ import annotations

from bisect import bisect_right
import math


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
        self.window_sec = window_sec
        self.max_cost = max_cost
        self._events: dict[str, tuple[list[float], list[float]]] = {}

    def allow(self, key: str, cost: float, now_sec: float) -> bool:
        if not math.isfinite(cost) or cost < 0:
            raise ValueError("cost must be finite and >= 0")
        if not math.isfinite(now_sec):
            raise ValueError("now_sec must be finite")

        events = self._events.get(key)
        if events is None:
            used = 0.0
            right = 0
        else:
            timestamps, costs = events
            window_start = now_sec - self.window_sec
            left = bisect_right(timestamps, window_start)
            right = bisect_right(timestamps, now_sec)
            try:
                used = math.fsum(costs[left:right])
            except OverflowError:
                return False

        if used + cost <= self.max_cost:
            if cost > 0:
                if events is None:
                    self._events[key] = ([now_sec], [cost])
                else:
                    timestamps, costs = events
                    timestamps.insert(right, now_sec)
                    costs.insert(right, cost)
            return True
        return False
