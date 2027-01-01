from __future__ import annotations

import math
import sys
from typing import Sequence

_MIN_NORMAL = sys.float_info.min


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
    active: list[tuple[int, float, float]] = []
    for i, (xi, wi) in enumerate(zip(x, weights)):
        if not math.isfinite(wi) or wi < 0.0:
            raise ValueError("weights must be finite and non-negative")
        if math.isnan(xi):
            raise ValueError("x must not contain NaN")
        if wi > 0.0:
            has_positive_weight = True
            if xi == math.inf:
                raise ValueError("active entries in x must not be +inf")
            if xi > -math.inf:
                active.append((i, float(xi), float(wi)))

    if not has_positive_weight:
        raise ValueError("weights must sum to a positive value")

    if not active:
        return -math.inf, [0.0] * n

    m_x = max(xi for _, xi, _ in active)
    m_w = max(wi for _, _, wi in active)
    log_m_w = math.log(m_w)

    scores: list[tuple[int, float]] = []
    argmax_pos = 0
    m_s = -math.inf
    for pos, (i, xi, wi) in enumerate(active):
        ratio = wi / m_w
        dlw = math.log(ratio) if ratio >= _MIN_NORMAL else math.log(wi) - log_m_w
        s = (xi - m_x) + dlw
        scores.append((i, s))
        if s > m_s:
            m_s = s
            argmax_pos = pos

    terms: list[float] = []
    other_terms: list[float] = []
    for pos, (_, s) in enumerate(scores):
        if pos == argmax_pos:
            t = 1.0
        else:
            t = math.exp(s - m_s)
            other_terms.append(t)
        terms.append(t)

    rest = math.fsum(other_terms)
    total = 1.0 + rest

    resp = [0.0] * n
    for (i, _), t in zip(scores, terms):
        resp[i] = t / total

    lse = math.fsum((m_x, log_m_w, m_s, math.log1p(rest)))
    return lse, resp
