import pytest
from solution import EpisodeAlertFilter


def test_cooldown_suppression_does_not_permanently_lock_new_episode_silent() -> None:
    f = EpisodeAlertFilter()
    # Episode 1 emits at t=0
    assert f.should_emit("c1", "cold", False, now_sec=0.0, cooldown_sec=30.0) is True
    # Recovers quickly at t=5
    assert f.should_emit("c1", "cold", True, now_sec=5.0, cooldown_sec=30.0) is False
    # Episode 2 starts at t=10 (< 30s cooldown): suppressed for now...
    assert f.should_emit("c1", "cold", False, now_sec=10.0, cooldown_sec=30.0) is False
    # ...and because Episode 2 is STILL failing at t=31 (>= 30s since t=0), it MUST emit now!
    assert f.should_emit("c1", "cold", False, now_sec=31.0, cooldown_sec=30.0) is True
    # Subsequent turn in Episode 2 at t=70 stays silent because Episode 2 is now active.
    assert f.should_emit("c1", "cold", False, now_sec=70.0, cooldown_sec=30.0) is False


def test_negative_cooldown_and_zero_cooldown() -> None:
    f = EpisodeAlertFilter()
    with pytest.raises(ValueError):
        f.should_emit("c1", "cold", False, now_sec=0.0, cooldown_sec=-1.0)
    assert f.should_emit("c1", "cold", False, now_sec=10.0, cooldown_sec=0.0) is True
    assert f.should_emit("c1", "cold", True, now_sec=10.0, cooldown_sec=0.0) is False
    assert f.should_emit("c1", "cold", False, now_sec=10.0, cooldown_sec=0.0) is True
