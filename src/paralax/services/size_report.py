"""Read-only: how big are the companies in a campaign, measured by the numbers the Market Mapper recorded?

The Qualifier's "big" and "very big" thresholds (defaults.yaml ``size_thresholds``) are starting values nobody
has checked against real companies. This report shows, per size signal, the spread of the real numbers and how
many companies the current thresholds call big, so the owner can move a threshold on data. It never changes a
threshold (a threshold change is a knowledge-base edit that must pass its eval again)."""

from __future__ import annotations

from statistics import median
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import CampaignCompany, Company


def _pct(sorted_values: list[float], q: float) -> float:
    if not sorted_values:
        return 0.0
    i = min(len(sorted_values) - 1, max(0, round(q * (len(sorted_values) - 1))))
    return float(sorted_values[i])


def size_distribution(
    session: Session, campaign_id: str, *, thresholds: dict[str, dict[str, float]] | None = None
) -> dict[str, Any]:
    """{kind: {n, min, p25, median, p75, p90, max, big_at, counted_big}} over the campaign's companies.
    ``thresholds`` maps a signal kind to {"big": x, "very_big": y} for the industry being checked."""
    rows = session.execute(
        select(Company.size_signals)
        .join(CampaignCompany, CampaignCompany.company_id == Company.id)
        .where(CampaignCompany.campaign_id == campaign_id, CampaignCompany.status != "excluded")
    ).all()
    per_kind: dict[str, list[float]] = {}
    for (sig,) in rows:
        best: dict[str, float] = {}
        for s in (sig or {}).get("signals") or []:
            try:
                value = float(s.get("value"))
            except (TypeError, ValueError):
                continue
            kind = str(s.get("kind") or "")
            if kind:
                best[kind] = max(best.get(kind, value), value)  # one number per company and kind
        for kind, value in best.items():
            per_kind.setdefault(kind, []).append(value)
    out: dict[str, Any] = {}
    for kind, values in sorted(per_kind.items()):
        vs = sorted(values)
        entry: dict[str, Any] = {
            "n": len(vs),
            "min": vs[0],
            "p25": _pct(vs, 0.25),
            "median": float(median(vs)),
            "p75": _pct(vs, 0.75),
            "p90": _pct(vs, 0.9),
            "max": vs[-1],
        }
        limit = (thresholds or {}).get(kind) or {}
        if "big" in limit:
            entry["big_at"] = limit["big"]
            entry["counted_big"] = sum(1 for v in vs if v >= limit["big"])
        out[kind] = entry
    return {"companies": len(rows), "kinds": out}
