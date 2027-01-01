from __future__ import annotations

from bisect import bisect_left
import math
from typing import Sequence


def _dec_parts(x: int | float) -> tuple[int, int]:
    """Return exact `(mantissa, exp10)` such that `x == mantissa * 10**exp10` for positive finite `x`."""
    if isinstance(x, int):
        return int(x), 0
    s = repr(float(x))
    e_pos = s.find("e")
    if e_pos != -1:
        mant_s = s[:e_pos]
        exp = int(s[e_pos + 1 :])
    else:
        mant_s = s
        exp = 0
    dot_pos = mant_s.find(".")
    if dot_pos != -1:
        frac = mant_s[dot_pos + 1 :]
        if frac == "0":
            mant = int(mant_s[:dot_pos])
        else:
            exp -= len(frac)
            mant = int(mant_s[:dot_pos] + frac)
    else:
        mant = int(mant_s)
    return mant, exp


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
        if isinstance(p, int):
            if p < 0 or p > 1:
                raise ValueError("probabilities must be finite and in [0.0, 1.0]")
            validated_probs.append(float(p))
        else:
            try:
                pf = float(p)
            except OverflowError as exc:
                raise ValueError("probabilities must be finite and in [0.0, 1.0]") from exc
            if not math.isfinite(pf) or pf < 0.0 or pf > 1.0:
                raise ValueError("probabilities must be finite and in [0.0, 1.0]")
            validated_probs.append(pf)

    active: list[tuple[float, int | float]] = []
    for v, w in zip(values, weights):
        if isinstance(w, int):
            if w < 0:
                raise ValueError("weights must be finite and non-negative")
            w_val: int | float = int(w)
        else:
            try:
                wf = float(w)
            except OverflowError as exc:
                raise ValueError("weights must be finite and non-negative") from exc
            if not math.isfinite(wf) or wf < 0.0:
                raise ValueError("weights must be finite and non-negative")
            w_val = wf

        if v is None:
            continue

        try:
            vf = float(v)
        except OverflowError as exc:
            raise ValueError("non-None values must be finite") from exc
        if not math.isfinite(vf):
            raise ValueError("non-None values must be finite")

        if w_val > 0:
            active.append((vf, w_val))

    if not active:
        return None
    if not validated_probs:
        return []

    active.sort(key=lambda pair: pair[0])

    dec_weights = [_dec_parts(w) for _, w in active]
    min_exp = min(exp for _, exp in dec_weights)

    pow10_cache: dict[int, int] = {}
    distinct_vals: list[float] = []
    cum_weights: list[int] = []
    running = 0

    for (v, _), (mant, exp) in zip(active, dec_weights):
        shift = exp - min_exp
        if shift:
            scale = pow10_cache.get(shift)
            if scale is None:
                scale = 10**shift
                pow10_cache[shift] = scale
            w_int = mant * scale
        else:
            w_int = mant

        running += w_int
        if distinct_vals and distinct_vals[-1] == v:
            cum_weights[-1] = running
        else:
            distinct_vals.append(v)
            cum_weights.append(running)

    total_w = cum_weights[-1]
    out: list[float] = []
    for p in validated_probs:
        if p == 0.0:
            out.append(distinct_vals[0])
        elif p == 1.0:
            out.append(distinct_vals[-1])
        else:
            pm, pe = _dec_parts(p)
            neg_pe = -pe
            den = pow10_cache.get(neg_pe)
            if den is None:
                den = 10**neg_pe
                pow10_cache[neg_pe] = den
            target = (pm * total_w + den - 1) // den
            idx = bisect_left(cum_weights, target)
            out.append(distinct_vals[idx])

    return out
