"""The Analyst's small-sample statistics (playbook section C). Pure functions, no scipy.

Reused from the siblings so one question never gets two answers: Wilson and Garwood and the two-proportion
sample size from the Channel Strategist (``channel_strategist.engine``), Katz and Newcombe from the Qualifier
(``qualifier.calibration``). Added here: Fisher's exact test, power at a given n, Benjamini-Hochberg, the
O'Brien-Fleming look decision and the KPI status rule (AN-029, AN-030).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from statistics import NormalDist
from typing import Any

from paralax.agents.channel_strategist.engine import Z80, Z95, garwood, sends_per_arm, wilson
from paralax.agents.qualifier.calibration import katz_rr, newcombe_difference

__all__ = [
    "Z80",
    "Z95",
    "benjamini_hochberg",
    "fisher_exact",
    "garwood",
    "katz",
    "kpi_status",
    "median_interval",
    "newcombe",
    "power_at",
    "required_n_per_arm",
    "wilson",
]

_N = NormalDist()


def newcombe(k1: int, n1: int, k2: int, n2: int) -> dict[str, Any]:
    """Arm 2 minus arm 1: the difference, its Newcombe hybrid-score 95% interval, Fisher's two-sided p and the
    rate ratio (AN-031)."""
    lo, hi = newcombe_difference(k2, n2, k1, n1, level=0.95)
    p1, p2 = k1 / n1, k2 / n2
    return {
        "value": round(p2 - p1, 4),
        "interval": [round(lo, 4), round(hi, 4)],
        "fisher_p": round(fisher_exact(k1, n1, k2, n2), 4),
        "rate_ratio": round(p2 / p1, 3) if p1 else None,
        "method": "newcombe",
    }


def katz(k1: int, n1: int, k2: int, n2: int) -> dict[str, Any]:
    """Rate ratio arm 1 / arm 2 with the Katz log interval (Haldane +0.5 when a cell is 0)."""
    r = katz_rr(k1, n1, k2, n2, level=0.95)
    return {"value": round(r["rr"], 4), "interval": [round(r["ci"][0], 4), round(r["ci"][1], 4)]}


def _log_comb(n: int, k: int) -> float:
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


def fisher_exact(k1: int, n1: int, k2: int, n2: int) -> float:
    """Two-sided Fisher exact p for the 2x2 table [[k1, n1-k1], [k2, n2-k2]] (sum of the tables no more likely
    than the one observed)."""
    total_k, total_n = k1 + k2, n1 + n2
    lo, hi = max(0, total_k - n2), min(total_k, n1)
    denom = _log_comb(total_n, total_k)

    def prob(x: int) -> float:
        return math.exp(_log_comb(n1, x) + _log_comb(n2, total_k - x) - denom)

    observed = prob(k1)
    p = sum(prob(x) for x in range(lo, hi + 1) if prob(x) <= observed * (1 + 1e-7))
    return min(1.0, p)


def required_n_per_arm(p0: float, p1: float) -> int:
    """Per arm, alpha 0.05 two-sided, power 0.80 (AN-046)."""
    return math.ceil(sends_per_arm(p0, p1))


def power_at(p0: float, p1: float, n_per_arm: int) -> float:
    """Power of a two-sided 5% test of p0 vs p1 with n per arm (AN-032)."""
    if n_per_arm <= 0 or p0 == p1:
        return 0.0
    pbar = (p0 + p1) / 2
    num = abs(p1 - p0) * math.sqrt(n_per_arm) - Z95 * math.sqrt(2 * pbar * (1 - pbar))
    return _N.cdf(num / math.sqrt(p0 * (1 - p0) + p1 * (1 - p1)))


def benjamini_hochberg(pvalues: Mapping[str, float], q: float) -> list[str]:
    """Keys whose p passes BH at false-discovery rate q (AN-033), in input order."""
    items = sorted(pvalues.items(), key=lambda kv: kv[1])
    m = len(items)
    cut = 0
    for i, (_, p) in enumerate(items, start=1):
        if p <= i * q / m:
            cut = i
    keep = {k for k, _ in items[:cut]}
    return [k for k in pvalues if k in keep]


def one_sided_p_below(k: int, n: int, target: float) -> float:
    """P(X <= k | p = target): small when the rate is below target (for BH screening)."""
    return min(
        1.0,
        sum(
            math.exp(_log_comb(n, i) + i * math.log(target) + (n - i) * math.log(1 - target))
            for i in range(0, k + 1)
        ),
    )


def median_interval(values: Sequence[float]) -> tuple[float | None, float | None, float | None]:
    """Median and a distribution-free 95% interval from order statistics (binomial ranks)."""
    xs = sorted(float(v) for v in values)
    n = len(xs)
    if not n:
        return None, None, None
    med = xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2
    half = Z95 * math.sqrt(n) / 2
    j = max(0, math.floor(n / 2 - half) - 1)
    k = min(n - 1, math.ceil(n / 2 + half))
    return med, xs[j], xs[k]


def p90(values: Iterable[float]) -> float | None:
    xs = sorted(float(v) for v in values)
    if not xs:
        return None
    return xs[min(len(xs) - 1, math.ceil(0.9 * len(xs)) - 1)]


def kpi_status(
    *,
    interval: Sequence[float] | None,
    point: float | None,
    n: int,
    events: int | None,
    target: float | None,
    direction: str = "up",
    min_n: int = 30,
    min_events: int = 10,
    min_n_pass: int = 100,
    count_kpi: bool = False,
) -> str:
    """AN-029 / AN-030: status from the interval, never from the point alone.

    insufficient_data: denominator below ``min_n`` (or fewer than ``min_events`` events for a count KPI);
    fail: the whole interval on the wrong side of the target; pass: n >= ``min_n_pass`` and the point on the
    right side; inconclusive otherwise. ``direction`` "down" mirrors it (bounce rate, cost)."""
    if point is None or interval is None or target is None:
        return "insufficient_data"
    if (count_kpi and (events or 0) < min_events) or (not count_kpi and n < min_n):
        return "insufficient_data"
    lo, hi = float(interval[0]), float(interval[1])
    eps = 1e-12
    if direction == "down":
        if lo > target + eps:
            return "fail"
        if n >= min_n_pass and point <= target + eps:
            return "pass"
        return "inconclusive"
    if hi < target - eps:
        return "fail"
    if n >= min_n_pass and point >= target - eps:
        return "pass"
    return "inconclusive"
