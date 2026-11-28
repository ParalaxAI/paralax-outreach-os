"""Channel Strategist KPIs.

- ``kpi_by_channel``: the SOP KPI, cost per booked meeting by channel vs the base forecast within +/-25%, with
  the CS-033 status (``pass | fail | inconclusive | insufficient_data``). Meetings are attributed to the
  channel of the lead's first reply (CS-025); costs come from the caller (the Analyst's cost ledger), since
  sending, fixed and human costs are not in the database.
- ``plan_coverage``: how many wave-1 leads have a stored plan, the first-touch channel mix and the share
  flagged single-channel (CS-014).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.channel_strategist.engine import kpi_status
from paralax.db.models import Lead, Sequence

BOOKED = ("meeting_booked", "won")


def meetings_by_channel(session: Session, campaign_id: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for lead in session.scalars(select(Lead).where(Lead.campaign_id == campaign_id, Lead.state.in_(BOOKED))):
        from paralax.services.traffic import real_replies

        replies = sorted(real_replies(session, [lead.id]), key=lambda m: m.received_at or m.created_at)
        first_in = replies[0] if replies else None  # an out-of-office is not where the meeting came from
        ch = first_in.channel if first_in is not None else "unattributed"
        out[ch] = out.get(ch, 0) + 1
    return out


def kpi_by_channel(
    session: Session,
    campaign_id: str,
    *,
    total_cost_usd: Mapping[str, float],
    base_cpm_usd: Mapping[str, float],
    d: Any,
) -> dict[str, dict[str, Any]]:
    meetings = meetings_by_channel(session, campaign_id)
    return {
        ch: kpi_status(int(meetings.get(ch, 0)), float(total_cost_usd.get(ch, 0.0)), float(base), d=d)
        for ch, base in base_cpm_usd.items()
    }


def plan_coverage(session: Session, campaign_id: str) -> dict[str, Any]:
    leads = session.scalars(select(Lead).where(Lead.campaign_id == campaign_id, Lead.wave == 1)).all()
    planned = single = by_brief = 0
    mix: dict[str, int] = {}
    for lead in leads:
        rows = session.scalars(
            select(Sequence).where(Sequence.lead_id == lead.id, Sequence.status.in_(("active", "paused")))
        ).all()
        plan = next((r.plan for r in rows if (r.plan or {}).get("kind") == "channel_plan"), None)
        if plan is None:
            continue
        planned += 1
        single += bool(plan.get("single_channel_flag"))
        by_brief += bool(plan.get("single_channel_by_brief"))
        ch = (plan.get("first_touch") or {}).get("channel") or "none"
        mix[ch] = mix.get(ch, 0) + 1
    return {
        "kpi": "channel_plan_coverage",
        "campaign_id": campaign_id,
        "wave1_leads": len(leads),
        "planned": planned,
        "first_touch_mix": mix,
        "single_channel_share": (single / planned) if planned else None,
        # of the single-channel plans: those the brief chose, and those that are a real coverage gap
        "single_channel_by_brief_share": (by_brief / planned) if planned else None,
        "single_channel_gap_share": ((single - by_brief) / planned) if planned else None,
    }
