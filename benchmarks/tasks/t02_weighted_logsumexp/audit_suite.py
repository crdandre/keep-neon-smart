import math
import pytest
from solution import weighted_logsumexp


def test_zero_weight_with_pos_inf_and_all_neg_inf_active() -> None:
    # Zero weight on +inf must be masked cleanly without 0 * inf -> nan.
    lse, r = weighted_logsumexp([3.5, math.inf, -math.inf], [2.0, 0.0, 1.0])
    assert math.isclose(lse, 3.5 + math.log(2.0), rel_tol=1e-12)
    assert r == [1.0, 0.0, 0.0]

    # All active entries equal to -inf must return (-inf, [0.0, ...]), never nan.
    lse_neg, r_neg = weighted_logsumexp([-math.inf, 500.0, -math.inf], [0.4, 0.0, 0.6])
    assert lse_neg == -math.inf
    assert r_neg == [0.0, 0.0, 0.0]


def test_nan_and_inf_validation_edges() -> None:
    # NaN in x must raise even when its weight is 0.0.
    with pytest.raises(ValueError):
        weighted_logsumexp([1.0, math.nan], [1.0, 0.0])
    # Infinite weight or active +inf in x must raise ValueError.
    with pytest.raises(ValueError):
        weighted_logsumexp([1.0, 2.0], [1.0, math.inf])
    with pytest.raises(ValueError):
        weighted_logsumexp([1.0, math.inf], [1.0, 0.5])
