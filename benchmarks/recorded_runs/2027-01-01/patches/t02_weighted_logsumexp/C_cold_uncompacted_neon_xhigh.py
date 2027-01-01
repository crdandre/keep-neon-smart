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

    x_vals: list[float] = []
    w_vals: list[float] = []
    has_positive_weight = False
    active_finite: list[int] = []

    for i, (xi_raw, wi_raw) in enumerate(zip(x, weights)):
        xi = float(xi_raw)
        wi = float(wi_raw)
        if not math.isfinite(wi) or wi < 0.0:
            raise ValueError("weights must be finite and non-negative")
        if math.isnan(xi):
            raise ValueError("x must not contain NaN")
        if wi > 0.0:
            has_positive_weight = True
            if math.isinf(xi):
                if xi > 0.0:
                    raise ValueError("active entries of x must not be +inf")
            else:
                active_finite.append(i)
        x_vals.append(xi)
        w_vals.append(wi)

    if not has_positive_weight:
        raise ValueError("weights must sum to a positive value")

    if not active_finite:
        return -math.inf, [0.0] * n

    x_max = max(x_vals[i] for i in active_finite)

    best_idx = active_finite[0]
    best_log_w = math.log(w_vals[best_idx])
    best_u = (x_vals[best_idx] - x_max) + best_log_w
    for i in active_finite[1:]:
        log_wi = math.log(w_vals[i])
        u = (x_vals[i] - x_max) + log_wi
        if u > best_u:
            best_u = u
            best_idx = i
            best_log_w = log_wi

    x_k = x_vals[best_idx]
    m_k, e_k = math.frexp(w_vals[best_idx])

    other_terms: list[tuple[int, float]] = []
    for i in active_finite:
        if i == best_idx:
            continue
        xi = x_vals[i]
        mi, ei = math.frexp(w_vals[i])
        if xi == x_k:
            t = math.ldexp(mi / m_k, ei - e_k)
        else:
            d = (xi - x_k) + (ei - e_k) * _LN2
            t = (mi / m_k) * math.exp(d)
        other_terms.append((i, t))

    other_sum = math.fsum(t for _, t in other_terms)
    lse = math.fsum((x_k, best_log_w, math.log1p(other_sum)))

    total = 1.0 + other_sum
    resp = [0.0] * n
    resp[best_idx] = 1.0 / total
    for i, t in other_terms:
        resp[i] = t / total

    return lse, resp
