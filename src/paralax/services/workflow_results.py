"""Distinct-company outcomes over the Analyst's existing, sandbox-filtered event facts."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, select

from paralax.agents.analyst.kpis import load_facts
from paralax.core.clock import SystemClock
from paralax.db.models import AdapterCall, CampaignCompany, ContactPoint, Lead, Message


def campaign_outcomes(session, campaign_id: str, *, clock=None) -> dict:
    facts = load_facts(session, campaign_id, (clock or SystemClock()).now())
    contacted = {p.company_id for p in facts.people.values() if p.first_touch_at}
    interested = {
        p.company_id
        for p in facts.people.values()
        if p.first_touch_at and p.positive_at and p.positive_at >= p.first_touch_at
    }
    meetings = {p.company_id for p in facts.people.values() if p.first_touch_at and p.meeting_event}
    won = {p.company_id for p in facts.people.values() if p.first_touch_at and p.won_event}
    costs: dict[str, Decimal] = {}
    for capability, amount in session.execute(
        select(AdapterCall.capability, AdapterCall.cost_usd).where(
            AdapterCall.campaign_id == campaign_id,
        )
    ):
        costs[capability] = costs.get(capability, Decimal(0)) + Decimal(str(amount or 0))
    spend = sum(costs.values(), Decimal(0))
    return {
        "contacted": len(contacted),
        "interested": len(interested),
        "meetings": len(meetings),
        "won": len(won),
        "spend": spend,
        "costs": costs,
        "cost_per_interested": spend / len(interested) if interested else None,
        "meetings_per_100": 100 * len(meetings) / len(contacted) if contacted else None,
        "client_conversion": len(won) / len(contacted) if contacted else None,
        "test_sends_excluded": facts.test_sends_excluded,
        "evidence_ids": [
            e.id
            for e in facts.events
            if e.type
            in (
                "conversation.classified",
                "meeting.booked",
                "deal.won",
            )
        ],
    }


def workflow_stages(session, campaign) -> list[dict]:
    company_count = (
        session.scalar(
            select(func.count())
            .select_from(CampaignCompany)
            .where(
                CampaignCompany.campaign_id == campaign.id,
            )
        )
        or 0
    )
    approved_count = (
        session.scalar(
            select(func.count())
            .select_from(CampaignCompany)
            .where(
                CampaignCompany.campaign_id == campaign.id,
                CampaignCompany.in_approved_target_list.is_(True),
            )
        )
        or 0
    )
    verified = (
        session.scalar(
            select(func.count(func.distinct(Lead.id)))
            .join(
                ContactPoint,
                ContactPoint.person_id == Lead.person_id,
            )
            .where(Lead.campaign_id == campaign.id, ContactPoint.verification == "verified")
        )
        or 0
    )
    drafts = (
        session.scalar(
            select(func.count())
            .select_from(Message)
            .join(Lead)
            .where(
                Lead.campaign_id == campaign.id,
                Message.direction == "out",
            )
        )
        or 0
    )
    replies = (
        session.scalar(
            select(func.count())
            .select_from(Message)
            .join(Lead)
            .where(
                Lead.campaign_id == campaign.id,
                Message.direction == "in",
            )
        )
        or 0
    )
    return [
        {
            "name": "Learn",
            "detail": "Brief approved" if campaign.approved_brief_id else "Review your brief",
            "href": f"/campaigns/{campaign.id}",
        },
        {
            "name": "Target",
            "detail": f"{approved_count} approved / {company_count} discovered",
            "href": "/approvals?kind=target_list",
        },
        {
            "name": "Find",
            "detail": f"{verified} people with verified contacts",
            "href": f"/leads?campaign_id={campaign.id}",
        },
        {"name": "Write", "detail": f"{drafts} messages prepared", "href": "/approvals?kind=message_sample"},
        {
            "name": "Reply",
            "detail": f"{replies} inbound messages",
            "href": f"/inbox?campaign_id={campaign.id}",
        },
    ]
