from __future__ import annotations

from bisect import bisect_left
import math
from operator import itemgetter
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
        raise ValueError("values and weights must have equal length")

    validated_probs: list[float] = []
    for p in probs:
        pf = float(p)
        if not math.isfinite(pf) or pf < 0.0 or pf > 1.0:
            raise ValueError("probabilities must be finite and in [0.0, 1.0]")
        validated_probs.append(pf)

    active: list[tuple[float, float]] = []
    for v, w in zip(values, weights):
        wf = float(w)
        if not math.isfinite(wf) or wf < 0.0:
            raise ValueError("weights must be finite and non-negative")
        if v is None:
            continue
        vf = float(v)
        if not math.isfinite(vf):
            raise ValueError("non-None values must be finite")
        if wf > 0.0:
            active.append((vf, wf))

    if not active:
        return None

    if not validated_probs:
        return []

    active.sort(key=itemgetter(0))

    max_w = max(w for _, w in active)
    _, max_exp = math.frexp(max_w)
    if max_exp > 500:
        shift = 500 - max_exp
    elif max_exp < 0:
        shift = -max_exp
    else:
        shift = 0

    unique_vals: list[float] = []
    cum_weights: list[float] = []
    partials: list[float] = []

    n = len(active)
    for idx, (v, w) in enumerate(active):
        x = math.ldexp(w, shift) if shift else w
        if x:
            i = 0
            for y in partials:
                if abs(x) < abs(y):
                    x, y = y, x
                hi = x + y
                lo = y - (hi - x)
                if lo:
                    partials[i] = lo
                    i += 1
                x = hi
            partials[i:] = [x]
        if idx + 1 == n or active[idx + 1][0] != v:
            unique_vals.append(v)
            if not partials:
                cum_weights.append(0.0)
            elif len(partials) == 1:
                cum_weights.append(partials[0])
            elif len(partials) == 2:
                cum_weights.append(partials[0] + partials[1])
            else:
                cum_weights.append(math.fsum(partials))

    total_w = cum_weights[-1]
    min_v = unique_vals[0]
    max_v = unique_vals[-1]

    out: list[float] = []
    for p in validated_probs:
        if p == 0.0:
            out.append(min_v)
        elif p == 1.0:
            out.append(max_v)
        else:
            target = p * total_w
            pos = bisect_left(cum_weights, target)
            if pos >= len(unique_vals):
                pos = len(unique_vals) - 1
            out.append(unique_vals[pos])
    return out
