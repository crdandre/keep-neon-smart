from __future__ import annotations

import math
from typing import Sequence

_LN2 = math.log(2.0)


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
    n = len(x)
    if n == 0 or n != len(weights):
        raise ValueError("x and weights must be non-empty equal-length sequences")

    has_positive_weight = False
    active: list[tuple[int, float, float, int]] = []
    best_idx = -1
    best_x = 0.0
    best_w = 0.0
    best_m = 0.0
    best_e = 0

    for i, (xi, wi) in enumerate(zip(x, weights)):
        xf = float(xi)
        wf = float(wi)
        if not math.isfinite(wf) or wf < 0.0:
            raise ValueError("weights must be finite and non-negative")
        if math.isnan(xf):
            raise ValueError("x must not contain NaN")
        if wf > 0.0:
            has_positive_weight = True
            if math.isinf(xf):
                if xf > 0.0:
                    raise ValueError("active entries in x must not be +inf")
                continue
            mi, ei = math.frexp(wf)
            active.append((i, xf, mi, ei))
            if best_idx == -1:
                best_idx, best_x, best_w, best_m, best_e = i, xf, wf, mi, ei
            elif xf == best_x:
                if wf > best_w:
                    best_idx, best_x, best_w, best_m, best_e = i, xf, wf, mi, ei
            else:
                dx = xf - best_x
                if dx == math.inf:
                    best_idx, best_x, best_w, best_m, best_e = i, xf, wf, mi, ei
                elif dx != -math.inf:
                    dlw = (ei - best_e) * _LN2 + math.log(mi / best_m)
                    if dx + dlw > 0.0:
                        best_idx, best_x, best_w, best_m, best_e = i, xf, wf, mi, ei

    if not has_positive_weight:
        raise ValueError("weights must sum to > 0")

    resp = [0.0] * n
    if not active:
        return -math.inf, resp

    scaled: list[tuple[int, float]] = []
    other_terms: list[float] = []
    for i, xf, mi, ei in active:
        if i == best_idx:
            scaled.append((i, 1.0))
            continue
        if xf == best_x:
            t = math.ldexp(mi / best_m, ei - best_e)
        else:
            dx = xf - best_x
            if dx == -math.inf:
                t = 0.0
            else:
                u = dx + (ei - best_e) * _LN2
                if u < -750.0:
                    t = 0.0
                elif u < -700.0:
                    t = math.exp(u + math.log(mi / best_m))
                else:
                    t = (mi / best_m) * math.exp(u)
        scaled.append((i, t))
        if t:
            other_terms.append(t)

    sum_other = math.fsum(other_terms)
    lse = math.fsum((best_x, math.log(best_w), math.log1p(sum_other)))
    total = 1.0 + sum_other
    for i, t in scaled:
        resp[i] = t / total
    return lse, resp
