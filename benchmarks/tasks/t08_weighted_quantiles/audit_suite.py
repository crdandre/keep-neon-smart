import math
import pytest
from solution import weighted_quantiles


def test_p_one_floating_point_drift_and_nan_validation() -> None:
    # 0.1 + 0.2 + 0.7 or 1/3 weights where sum(w) < 1.0 * total_w due to FP rounding if not careful!
    vals = [1.0, 2.0, 3.0]
    ws = [0.1, 0.2, 0.3]
    res = weighted_quantiles(vals, ws, [0.0, 0.5, 1.0])
    assert res == [1.0, 2.0, 3.0]

    # NaN in values must raise even if weight == 0.0, and NaN in probs must raise even if all values are None!
    with pytest.raises(ValueError):
        weighted_quantiles([math.nan], [0.0], [0.5])
    with pytest.raises(ValueError):
        weighted_quantiles([None], [1.0], [math.nan])
    assert weighted_quantiles([0.0], [1.0], []) == []


def test_exact_decimal_boundary_quantiles_at_p010_and_p055() -> None:
    assert weighted_quantiles(list(range(1, 11)), [1.0] * 10, [0.10]) == [1.0]
    assert weighted_quantiles(list(range(1, 101)), [1.0] * 100, [0.55]) == [55.0]
