from __future__ import annotations
from collections import deque


class SlidingCostLimiter:
    """Per-key sliding-window cost rate limiter over `(now_sec - window_sec, now_sec]`.

    Requires finite `window_sec > 0`, `max_cost >= 0`, `cost >= 0`, and finite `now_sec`
    (raising `ValueError` otherwise). `allow(key, cost, now_sec)` sums previously accepted
    events for `key` whose timestamps fall inside `(now_sec - window_sec, now_sec]` (note
    that queries may arrive out of timestamp order), records positive-cost accepted events
    when `used + cost <= max_cost`, and returns whether the request is allowed.
    """

    def __init__(self, window_sec: float, max_cost: float) -> None:
        self.window_sec = window_sec
        self.max_cost = max_cost
        self._events: dict[str, deque[tuple[float, float]]] = {}

    def allow(self, key: str, cost: float, now_sec: float) -> bool:
        if cost < 0:
            raise ValueError("negative cost")
        q = self._events.setdefault(key, deque())
        while q and q[0][0] <= now_sec - self.window_sec:
            q.popleft()
        used = sum(c for _, c in q)
        if used + cost <= self.max_cost:
            q.append((now_sec, cost))
            return True
        return False
