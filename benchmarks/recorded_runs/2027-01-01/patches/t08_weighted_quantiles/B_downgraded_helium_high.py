from __future__ import annotations

from bisect import bisect_left
import math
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
        raise ValueError("values and weights must have the same length")

    active: list[tuple[float, int, int]] = []
    max_shift = 0
    for v, w in zip(values, weights):
        if not math.isfinite(w) or w < 0.0:
            raise ValueError("weights must be finite and non-negative")
        if v is not None and not math.isfinite(v):
            raise ValueError("non-None values must be finite")
        if v is not None and w > 0.0:
            w_num, w_den = w.as_integer_ratio()
            shift = w_den.bit_length() - 1
            if shift > max_shift:
                max_shift = shift
            active.append((float(v), w_num, shift))

    validated_probs: list[float] = []
    for p in probs:
        if not math.isfinite(p) or p < 0.0 or p > 1.0:
            raise ValueError("probabilities must be finite and in [0.0, 1.0]")
        validated_probs.append(p)

    if not active:
        return None

    active.sort(key=lambda item: item[0])

    sorted_values: list[float] = []
    cum_weights: list[int] = []
    total_w = 0
    for v, w_num, shift in active:
        total_w += w_num << (max_shift - shift)
        sorted_values.append(v)
        cum_weights.append(total_w)

    out: list[float] = []
    for p in validated_probs:
        if p == 0.0:
            out.append(sorted_values[0])
        elif p == 1.0:
            out.append(sorted_values[-1])
        else:
            p_num, p_den = p.as_integer_ratio()
            target = (p_num * total_w + p_den - 1) // p_den
            out.append(sorted_values[bisect_left(cum_weights, target)])
    return out
