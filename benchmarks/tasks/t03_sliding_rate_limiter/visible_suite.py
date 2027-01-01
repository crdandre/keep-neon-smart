import pytest
from solution import SlidingCostLimiter


def test_basic_window_expiry_and_rejection() -> None:
    lim = SlidingCostLimiter(window_sec=10.0, max_cost=5.0)
    assert lim.allow("u1", 3.0, now_sec=100.0) is True
    assert lim.allow("u1", 3.0, now_sec=105.0) is False
    assert lim.allow("u1", 2.0, now_sec=105.0) is True
    # At 110.0, event at 100.0 is at boundary (110 - 10 = 100), so outside (100, 110].
    assert lim.allow("u1", 3.0, now_sec=110.0) is True


def test_out_of_order_timestamps_preserve_future_events() -> None:
    lim = SlidingCostLimiter(window_sec=10.0, max_cost=5.0)
    assert lim.allow("u1", 4.0, now_sec=105.0) is True
    # Out-of-order query at 100.0 does not count future event at 105.0 inside (90, 100].
    assert lim.allow("u1", 4.0, now_sec=100.0) is True
    # Now at 106.0, BOTH 100.0 (cost 4) and 105.0 (cost 4) fall in (96, 106] -> used = 8 > 5!
    assert lim.allow("u1", 1.0, now_sec=106.0) is False


def test_negative_cost_raises() -> None:
    lim = SlidingCostLimiter(window_sec=10.0, max_cost=5.0)
    with pytest.raises(ValueError):
        lim.allow("u1", -1.0, now_sec=1.0)
