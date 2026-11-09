"""Coverage and market-size statistics (MM-033, MM-035). Pure functions.

- Coverage = matched / sample, with a Wilson score interval [S16].
- Two-source capture-recapture [S13]: Lincoln-Petersen n1*n2/m; Chapman (n1+1)(n2+1)/(m+1) - 1 with Seber's
  variance and a normal interval; the Chao lower bound n + f1^2 / (4 f2) as a dependence check.
"""

from __future__ import annotations

import math
from statistics import NormalDist
from typing import Any


def z_for(level: float) -> float:
    """Two-sided normal quantile for a confidence level (0.95 -> 1.95996...)."""
    if not 0 < level < 1:
        raise ValueError("confidence level must be between 0 and 1")
    return NormalDist().inv_cdf(1 - (1 - level) / 2)


def wilson_interval(successes: int, n: int, level: float) -> tuple[float, float]:
    if n <= 0:
        raise ValueError("n must be positive")
    if not 0 <= successes <= n:
        raise ValueError("successes must be between 0 and n")
    z = z_for(level)
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def coverage_from_counts(
    matched: int, sample: int, *, level: float, target: float, min_sample: int
) -> dict[str, Any]:
    lo, hi = wilson_interval(matched, sample, level)
    point = matched / sample
    return {
        "sample": sample,
        "matched": matched,
        "point": round(point, 4),
        "ci95": [round(lo, 4), round(hi, 4)],
        "ci_method": "wilson",
        "ci_level": level,
        "target": target,
        "target_met": point >= target,
        "sample_below_min": sample < min_sample,
    }


def lincoln_petersen(n1: int, n2: int, m: int) -> float | None:
    return None if m <= 0 else n1 * n2 / m


def chapman(n1: int, n2: int, m: int, *, level: float) -> dict[str, Any]:
    n_hat = (n1 + 1) * (n2 + 1) / (m + 1) - 1
    var = (n1 + 1) * (n2 + 1) * (n1 - m) * (n2 - m) / ((m + 1) ** 2 * (m + 2))
    z = z_for(level)
    sd = math.sqrt(max(var, 0.0))
    return {"n_hat": n_hat, "variance": var, "ci95": [n_hat - z * sd, n_hat + z * sd]}


def chao_lower_bound(n1: int, n2: int, m: int) -> float | None:
    """n + f1^2 / (4 f2) with n = n1 + n2 - m, f1 = n1 + n2 - 2m (seen once), f2 = m (seen twice)."""
    if m <= 0:
        return None
    n = n1 + n2 - m
    f1 = n1 + n2 - 2 * m
    return n + f1 * f1 / (4 * m)


def size_estimates(n1: int, n2: int, m: int, *, level: float, min_overlap: int) -> dict[str, Any]:
    flags: list[str] = []
    out: dict[str, Any] = {"n1": n1, "n2": n2, "m": m, "coverage_point": round(m / n2, 4) if n2 else None}
    if m < min_overlap:
        flags.append("overlap_too_small")
        out.update({"lower_bound": n1 + n2 - m, "flags": flags, "note": "overlap too small; only bounds"})
        return out
    lp = lincoln_petersen(n1, n2, m)
    ch = chapman(n1, n2, m, level=level)
    chao = chao_lower_bound(n1, n2, m)
    if chao is not None and chao > ch["ci95"][1]:
        flags.append("dependence_suspected")  # Chao above Chapman's upper bound: positive dependence
    out.update(
        {
            "lincoln_petersen": round(lp, 2) if lp is not None else None,
            "chapman": {
                "n_hat": round(ch["n_hat"], 2),
                "ci95": [round(x, 2) for x in ch["ci95"]],
                "variance": round(ch["variance"], 3),
            },
            "chao_lower_bound": round(chao, 2) if chao is not None else None,
            "flags": flags,
        }
    )
    return out
