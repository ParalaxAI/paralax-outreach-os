"""Proxy Researcher KPI (SOP Agent 4): the share of P1/P2 companies with a measured finding (with evidence)
before outreach starts. A company counts when its first measured, evidenced finding is older than the first
message sent to anyone at that company; a company not contacted yet counts when it has such a finding.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock

KPI_KEY = "proxy_researcher.p12_findings_before_outreach"
KPI_DEFINITION = {
    "agent": "proxy_researcher",
    "key": KPI_KEY,
    "description": "Share of P1/P2 companies with >= 1 measured finding with evidence before their "
    "first message",
    "target": 1.0,
    "direction": "up",
    "unit": "ratio",
}


def first_message_at(session: Session, campaign_company_id: str) -> datetime | None:
    from paralax.db.models import Lead, Message

    return session.scalar(
        select(func.min(Message.sent_at))
        .join(Lead, Lead.id == Message.lead_id)
        .where(
            Lead.campaign_company_id == campaign_company_id,
            Message.direction == "out",
            Message.sent_at.is_not(None),
        )
    )


def first_measured_finding_at(session: Session, campaign_id: str, company_id: str) -> datetime | None:
    from paralax.db.models import Evidence, Finding

    return session.scalar(
        select(func.min(Finding.observed_at))
        .join(Evidence, Evidence.finding_id == Finding.id)
        .where(
            Finding.campaign_id == campaign_id, Finding.company_id == company_id, Finding.kind == "measured"
        )
    )


def p12_findings_before_outreach(session: Session, campaign_id: str) -> dict[str, Any]:
    from paralax.agents.proxy_researcher.acceptance import p1_p2_campaign_companies

    ccs = p1_p2_campaign_companies(session, campaign_id)
    hits, misses = [], []
    for cc in ccs:
        found = first_measured_finding_at(session, campaign_id, cc.company_id)
        sent = first_message_at(session, cc.id)
        ok = found is not None and (sent is None or found <= sent)
        (hits if ok else misses).append(cc.id)
    n = len(ccs)
    return {
        "key": KPI_KEY,
        "value": (len(hits) / n) if n else None,
        "numerator": len(hits),
        "denominator": n,
        "missing": misses,
    }


def ensure_definition(session: Session) -> Any:
    from paralax.db.models import KpiDefinition

    row = session.scalars(select(KpiDefinition).where(KpiDefinition.key == KPI_KEY)).first()
    if row is None:
        row = KpiDefinition(**KPI_DEFINITION)
        session.add(row)
        session.flush()
    return row


def record_snapshot(session: Session, campaign_id: str, *, clock: Clock) -> Any:
    from paralax.db.models import KpiSnapshot

    ensure_definition(session)
    k = p12_findings_before_outreach(session, campaign_id)
    snap = KpiSnapshot(
        kpi_key=KPI_KEY,
        campaign_id=campaign_id,
        computed_at=clock.now(),
        value=k["value"],
        numerator=float(k["numerator"]),
        denominator=float(k["denominator"]),
    )
    session.add(snap)
    session.flush()
    return snap
