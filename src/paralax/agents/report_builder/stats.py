"""Deterministic report statistics (README "Core computations"; RB-003, RB-005, RB-007 to RB-012, RB-027).

- censored values (``censored: true`` or a ">x" value) are worse than every observed value and tie;
- rank = 1 + peers strictly better (competition ranking, "joint" on ties);
- median and IQR with numpy's default linear interpolation, censored as +inf for lower-is-better metrics;
- threshold shares count censored values too; never a mean.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

INF = math.inf
LATENCY_METRICS = frozenset({"first_human_reply_working_minutes", "first_human_reply_wall_minutes"})
DEFAULT_DIRECTION = {
    "first_human_reply_working_minutes": "lower_better",
    "booking_next_available_days": "lower_better",
    "owner_response_days_median": "lower_better",
    "owner_response_rate": "higher_better",
    "social_enquiry_reply_share": "higher_better",
}


@dataclass
class Point:
    company_id: str
    finding_id: str
    value: float  # +inf (lower-better) / -inf (higher-better) when censored
    censored: bool
    window: float | None = None  # the censoring bound (">3600" -> 3600)
    raw: Mapping[str, Any] = field(default_factory=dict)


def parse_value(v: Any, censored: bool | None = None) -> tuple[float | None, bool, float | None]:
    """(value, censored, window). ">3600" -> (inf, True, 3600.0)."""
    if isinstance(v, str):
        s = v.strip()
        if s.startswith(">"):
            try:
                w = float(s[1:].strip().split()[0])
            except ValueError:
                w = None
            return INF, True, w
        try:
            return float(s), bool(censored), None
        except ValueError:
            return None, bool(censored), None
    if isinstance(v, bool) or v is None:
        return None, bool(censored), None
    f = float(v)
    if censored:
        return INF, True, f
    return f, False, None


def direction_of(metric: str, directions: Mapping[str, Any] | None) -> str | None:
    d = dict(DEFAULT_DIRECTION)
    for k, v in (directions or {}).items():
        if isinstance(v, str):
            d[k] = v
    not_ranked = set((directions or {}).get("not_ranked") or [])
    if metric in not_ranked:
        return None
    return d.get(metric)


def points(findings: Sequence[Mapping[str, Any]], direction: str) -> list[Point]:
    out = []
    for f in findings:
        v, cens, window = parse_value(f.get("value"), f.get("censored"))
        if v is None:
            continue
        if cens and direction == "higher_better":
            v = -INF
        out.append(
            Point(str(f.get("company_id")), str(f.get("finding_id") or f.get("id") or ""), v, cens, window, f)
        )
    return out


def _better(a: float, b: float, direction: str) -> bool:
    return a < b if direction == "lower_better" else a > b


@dataclass
class Rank:
    rank: int
    joint: bool
    n: int
    better: int
    worse: int


def rank_of(pts: Sequence[Point], target: str, direction: str) -> Rank | None:
    me = next((p for p in pts if p.company_id == target), None)
    if me is None:
        return None
    better = sum(1 for p in pts if p is not me and _better(p.value, me.value, direction))
    worse = sum(1 for p in pts if p is not me and _better(me.value, p.value, direction))
    ties = sum(1 for p in pts if p is not me and p.value == me.value)
    return Rank(rank=1 + better, joint=ties > 0, n=len(pts), better=better, worse=worse)


def quantile(sorted_vals: Sequence[float], q: float) -> float | None:
    """numpy 'linear' interpolation; None when it touches an infinite (censored) value."""
    n = len(sorted_vals)
    if n == 0:
        return None
    pos = (n - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    a, b = sorted_vals[lo], sorted_vals[hi]
    if math.isinf(a) or math.isinf(b):
        return None
    return a + (b - a) * (pos - lo)


def round1(x: float | None) -> float | None:
    return None if x is None else round(x, 1)


def clean_num(x: float | None) -> float | int | None:
    if x is None:
        return None
    return int(x) if float(x).is_integer() else x


def pct(count: int, n: int) -> int:
    return int(math.floor(100.0 * count / n + 0.5)) if n else 0


def band_index(rank: int, n: int) -> int:
    return min(3, (4 * (rank - 1)) // n) if n else 0


def percentile(r: Rank) -> int | None:
    if r.n < 2:
        return None
    return (100 * r.worse) // (r.n - 1)


def top_group_size(n: int, cfg: Mapping[str, Any]) -> tuple[int, str]:
    if n >= int(cfg.get("top_10_percent_min_n", 30)):
        return math.ceil(0.1 * n), "top_10_percent (n>=30)"
    if n >= int(cfg.get("top_3_min_n", 10)):
        return 3, "top_3 (10<=n<30)"
    return 0, ""


def ordered(pts: Sequence[Point], direction: str) -> list[Point]:
    return sorted(pts, key=lambda p: p.value if direction == "lower_better" else -p.value)
