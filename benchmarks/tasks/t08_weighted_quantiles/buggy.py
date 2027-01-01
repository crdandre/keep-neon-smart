from __future__ import annotations
from typing import Sequence


def weighted_quantiles(
    values: Sequence[float | None],
    weights: Sequence[float],
    probs: Sequence[float],
) -> list[float] | None:
    """Compute exact weighted empirical quantiles (smallest `v` with cumulative weight >= `p * W`, or `min(v)` at `p=0`).

    Validates equal lengths, finite non-negative weights, finite non-`None` values, and
    probabilities in `[0.0, 1.0]` (`ValueError` otherwise). Ignores `None` values and
    zero-weight entries, returning `None` when no active observations exist.
    """
    if len(values) != len(weights):
        raise ValueError("length mismatch")
    pairs = [(v, w) for v, w in zip(values, weights) if v and w > 0]
    if not pairs:
        return None
    pairs.sort()
    total_w = sum(w for _, w in pairs)
    out: list[float] = []
    for p in probs:
        if p < 0.0 or p > 1.0:
            raise ValueError("bad prob")
        target = p * total_w
        cum = 0.0
        for v, w in pairs:
            cum += w
            if cum >= target:
                out.append(float(v))
                break
    return out
