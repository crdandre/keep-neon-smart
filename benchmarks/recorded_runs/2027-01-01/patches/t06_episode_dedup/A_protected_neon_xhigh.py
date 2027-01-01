from __future__ import annotations

import math


class EpisodeAlertFilter:
    """Per-`(conv_id, alert_type)` episode deduplicator with recovery and cooldown.

    `should_emit(conv_id, alert_type, is_recovered, now_sec, cooldown_sec)` requires
    finite `now_sec` and `cooldown_sec >= 0` (`ValueError` otherwise). Once an alert emits
    for `(conv_id, alert_type)`, that episode stays suppressed until `is_recovered=True`
    resets that pair (returning `False`). When not in an active emitted episode and
    `is_recovered=False`, emit `True` once cooldown since the pair's last emission has elapsed.
    """

    def __init__(self) -> None:
        self._last: dict[tuple[str, str], float] = {}
        self._active: set[tuple[str, str]] = set()

    def should_emit(
        self,
        conv_id: str,
        alert_type: str,
        is_recovered: bool,
        now_sec: float,
        cooldown_sec: float,
    ) -> bool:
        if isinstance(now_sec, bool) or not math.isfinite(now_sec):
            raise ValueError("now_sec must be finite")
        if (
            isinstance(cooldown_sec, bool)
            or not math.isfinite(cooldown_sec)
            or cooldown_sec < 0
        ):
            raise ValueError("cooldown_sec must be finite and >= 0")

        key = (conv_id, alert_type)
        if is_recovered:
            self._active.discard(key)
            return False
        if key in self._active:
            return False
        prev = self._last.get(key)
        if prev is None or (now_sec - prev) >= cooldown_sec:
            self._last[key] = now_sec
            self._active.add(key)
            return True
        return False
