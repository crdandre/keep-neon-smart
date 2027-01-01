from __future__ import annotations
import math
from typing import Sequence


def weighted_logsumexp(
    x: Sequence[float],
    weights: Sequence[float],
) -> tuple[float, list[float]]:
    """Return `(log(sum_i weights[i] * exp(x[i])), responsibilities)` stably.

    `x` and `weights` must be non-empty equal-length sequences with finite non-negative
    `weights` summing to > 0 and no NaNs (nor active `+inf` entries), raising `ValueError`
    on invalid inputs. Zero-weight entries carry strictly zero mass/responsibility, and
    when all positively weighted entries are `-inf` returns `(-inf, [0.0, ...])`.
    """
    if not x or len(x) != len(weights):
        raise ValueError("Invalid lengths")
    if any(w < 0 for w in weights) or sum(weights) <= 0:
        raise ValueError("Invalid weights")

    m = max(x)
    terms = [w * math.exp(xi - m) for xi, w in zip(x, weights)]
    total = sum(terms)
    lse = m + math.log(total)
    resp = [t / total for t in terms]
    return lse, resp
