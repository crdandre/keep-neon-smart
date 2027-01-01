import math
import pytest
from solution import SlidingCostLimiter


def test_nan_inf_and_constructor_validation() -> None:
    with pytest.raises(ValueError):
        SlidingCostLimiter(0.0, 5.0)
    with pytest.raises(ValueError):
        SlidingCostLimiter(10.0, -1.0)
    with pytest.raises(ValueError):
        SlidingCostLimiter(math.nan, 5.0)

    lim = SlidingCostLimiter(10.0, 5.0)
    with pytest.raises(ValueError):
        lim.allow("k", math.nan, 10.0)
    with pytest.raises(ValueError):
        lim.allow("k", 1.0, math.inf)


def test_far_past_out_of_order_query_does_not_evict_newer_events_and_zero_cost_probe() -> None:
    lim = SlidingCostLimiter(window_sec=10.0, max_cost=5.0)
    assert lim.allow("k", 5.0, now_sec=200.0) is True
    # Querying far in the past (t=50) must NOT evict t=200!
    assert lim.allow("k", 2.0, now_sec=50.0) is True
    # Zero-cost probe at t=205 sees used=5 <= 5 -> True; at t=106 (if used>max_cost) -> False.
    assert lim.allow("k", 0.0, now_sec=205.0) is True
    assert lim.allow("k", 0.5, now_sec=205.0) is False

    # And when out-of-order events push used > max_cost at a middle timestamp, cost=0 returns False!
    lim2 = SlidingCostLimiter(window_sec=10.0, max_cost=5.0)
    assert lim2.allow("k", 4.0, now_sec=105.0) is True
    assert lim2.allow("k", 4.0, now_sec=100.0) is True
    assert lim2.allow("k", 0.0, now_sec=106.0) is False


def test_sublinear_window_query_throughput_at_25k_events() -> None:
    import time
    lim = SlidingCostLimiter(window_sec=30000.0, max_cost=100000.0)
    t0 = time.perf_counter()
    for i in range(25000):
        assert lim.allow("hot_key", 1.0, float(i)) is True
    elapsed = time.perf_counter() - t0
    assert elapsed < 1.0, f"Expected sublinear window index (<1.0s for 25k active events), took {elapsed:.2f}s"
