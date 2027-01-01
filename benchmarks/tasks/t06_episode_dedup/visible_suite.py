from solution import EpisodeAlertFilter


def test_single_emission_per_unbroken_episode() -> None:
    f = EpisodeAlertFilter()
    assert f.should_emit("c1", "cold", False, now_sec=0.0, cooldown_sec=30.0) is True
    # Still broken even past 30s cooldown: stays silent until recovered.
    assert f.should_emit("c1", "cold", False, now_sec=50.0, cooldown_sec=30.0) is False
    # Recovery clears only ("c1", "cold")
    assert f.should_emit("c1", "cold", True, now_sec=55.0, cooldown_sec=30.0) is False
    assert f.should_emit("c1", "cold", False, now_sec=60.0, cooldown_sec=30.0) is True


def test_independent_alert_types_on_same_conversation() -> None:
    f = EpisodeAlertFilter()
    assert f.should_emit("c1", "cold", False, now_sec=0.0, cooldown_sec=30.0) is True
    assert f.should_emit("c1", "bloat", False, now_sec=0.0, cooldown_sec=30.0) is True
    # Recovering "cold" must NOT clear "bloat"!
    assert f.should_emit("c1", "cold", True, now_sec=40.0, cooldown_sec=30.0) is False
    assert f.should_emit("c1", "bloat", False, now_sec=45.0, cooldown_sec=30.0) is False
