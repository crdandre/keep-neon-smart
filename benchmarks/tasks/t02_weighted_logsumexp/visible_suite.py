import math
import pytest
from solution import weighted_logsumexp


def test_large_positive_and_negative_shifts() -> None:
    lse, r = weighted_logsumexp([1000.0, 1000.0], [0.5, 0.5])
    assert math.isclose(lse, 1000.0, rel_tol=1e-12)
    assert math.isclose(r[0], 0.5) and math.isclose(r[1], 0.5)

    lse2, r2 = weighted_logsumexp([-1000.0, -999.0], [1.0, 1.0])
    assert math.isclose(lse2, -1000.0 + math.log(1.0 + math.e), rel_tol=1e-12)
    assert math.isclose(sum(r2), 1.0)


def test_invalid_inputs_raise() -> None:
    with pytest.raises(ValueError):
        weighted_logsumexp([], [])
    with pytest.raises(ValueError):
        weighted_logsumexp([1.0, 2.0], [1.0, -0.1])
    with pytest.raises(ValueError):
        weighted_logsumexp([1.0, 2.0], [0.0, 0.0])


def test_zero_weight_masks_huge_ignored_entry() -> None:
    lse, r = weighted_logsumexp([2.0, 10000.0], [1.0, 0.0])
    assert math.isclose(lse, 2.0, rel_tol=1e-12)
    assert r == [1.0, 0.0]
