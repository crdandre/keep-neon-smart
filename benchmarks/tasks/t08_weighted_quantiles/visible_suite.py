import pytest
from solution import weighted_quantiles


def test_zero_value_preserved_and_none_ignored() -> None:
    res = weighted_quantiles([0.0, None, 10.0, 20.0], [2.0, 5.0, 1.0, 1.0], [0.0, 0.5, 1.0])
    assert res == [0.0, 0.0, 20.0]


def test_all_missing_returns_none_and_bad_prob_raises() -> None:
    assert weighted_quantiles([None, 5.0], [1.0, 0.0], [0.5]) is None
    with pytest.raises(ValueError):
        weighted_quantiles([1.0], [1.0], [1.5])
