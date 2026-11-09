"""Qualifier KPIs over the database (SOP: qualification precision, P1 vs P3 positive-reply rate, target 2x).

- ``p1_vs_p3``: per priority, companies contacted (any lead past ``new``) and companies with a positive reply
  (a lead at ``warm`` or beyond: the lead-state proxy until the Conversation Manager classifies replies), then
  ``calibration.evaluate``: RR with a Katz interval and pass / fail / inconclusive / insufficient_data
  (QL-033,
  QL-034), the sample still needed and any recalibration trigger (QL-035).
- ``priority_distribution``: how many companies sit in P1, P2, P3 and excluded.
- ``handover_quality``: 1 - the share of the Qualifier's handovers that Agents 3 and 4 rejected.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.handover import quality_score, rejection_rate
from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.qualifier.calibration import evaluate
from paralax.db.models import CampaignCompany, Lead

AGENT = "qualifier"
POSITIVE_STATES = frozenset({"warm", "meeting_booked", "proposal_sent", "won"})
NOT_CONTACTED = frozenset({"new"})


def _defaults(defaults: EffectiveDefaults | None) -> EffectiveDefaults:
    if defaults is not None:
        return defaults
    kb = KnowledgeBase.load(AGENT)
    return EffectiveDefaults(agent=AGENT, base=dict(kb.defaults))


def priority_counts(session: Session, campaign_id: str) -> dict[int, dict[str, int]]:
    """{priority: {"companies", "contacted", "positive"}} for qualified companies."""
    rows = session.execute(
        select(CampaignCompany.id, CampaignCompany.priority, Lead.state)
        .join(Lead, Lead.campaign_company_id == CampaignCompany.id, isouter=True)
        .where(CampaignCompany.campaign_id == campaign_id, CampaignCompany.status == "qualified")
    ).all()
    per: dict[str, dict[str, Any]] = {}
    for cc_id, pri, state in rows:
        d = per.setdefault(cc_id, {"priority": pri, "contacted": False, "positive": False})
        if state and state not in NOT_CONTACTED:
            d["contacted"] = True
        if state in POSITIVE_STATES:
            d["positive"] = True
    out: dict[int, dict[str, int]] = {p: {"companies": 0, "contacted": 0, "positive": 0} for p in (1, 2, 3)}
    for d in per.values():
        p = int(d["priority"] or 0)
        if p not in out:
            continue
        out[p]["companies"] += 1
        out[p]["contacted"] += int(d["contacted"])
        out[p]["positive"] += int(d["positive"] and d["contacted"])
    return out


def p1_vs_p3(
    session: Session, campaign_id: str, *, defaults: EffectiveDefaults | None = None
) -> dict[str, Any]:
    d = _defaults(defaults)
    counts = priority_counts(session, campaign_id)
    p1 = {"contacted": counts[1]["contacted"], "positive_replies": counts[1]["positive"]}
    p3 = {"contacted": counts[3]["contacted"], "positive_replies": counts[3]["positive"]}
    rep = evaluate(
        p1,
        p3,
        d,
        playbook_version=str(d.get("playbook_version")),
        handover_reject_rate=rejection_rate(session, AGENT),
    )
    return {"kpi": "p1_vs_p3_positive_reply_ratio", "campaign_id": campaign_id, "counts": counts, **rep}


def priority_distribution(session: Session, campaign_id: str) -> dict[str, int]:
    rows = session.execute(
        select(CampaignCompany.status, CampaignCompany.priority, func.count(CampaignCompany.id))
        .where(CampaignCompany.campaign_id == campaign_id)
        .group_by(CampaignCompany.status, CampaignCompany.priority)
    ).all()
    out = {"p1": 0, "p2": 0, "p3": 0, "excluded": 0, "unscored": 0}
    for status, pri, n in rows:
        if status == "excluded":
            out["excluded"] += int(n)
        elif status == "qualified" and pri in (1, 2, 3):
            out[f"p{pri}"] += int(n)
        else:
            out["unscored"] += int(n)
    return out


def handover_quality(session: Session) -> dict[str, Any]:
    return {
        "kpi": "handover_quality",
        "quality": quality_score(session, AGENT),
        "rejection_rate": rejection_rate(session, AGENT),
    }
