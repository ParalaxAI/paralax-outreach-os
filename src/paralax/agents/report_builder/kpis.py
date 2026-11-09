"""Report Builder KPI (SOP Agent 5): the share of P1/P2 companies with a finished report page before their
first message. A company counts when its first ``Report`` row was created before the first message sent to
anyone at that company; a company not contacted yet counts when it has a report.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock

KPI_KEY = "report_builder.p12_report_before_first_message"
KPI_DEFINITION = {
    "agent": "report_builder",
    "key": KPI_KEY,
    "description": "Share of P1/P2 companies with a report page (rank + headline) before their first message",
    "target": 1.0,
    "direction": "up",
    "unit": "ratio",
}


def first_report_at(session: Session, campaign_company_id: str) -> datetime | None:
    from paralax.db.models import Report

    return session.scalar(
        select(func.min(Report.created_at)).where(Report.campaign_company_id == campaign_company_id)
    )


def p12_report_before_first_message(session: Session, campaign_id: str) -> dict[str, Any]:
    from paralax.agents.proxy_researcher.acceptance import p1_p2_campaign_companies
    from paralax.agents.proxy_researcher.kpis import first_message_at

    ccs = p1_p2_campaign_companies(session, campaign_id)
    hits, misses = [], []
    for cc in ccs:
        made = first_report_at(session, cc.id)
        sent = first_message_at(session, cc.id)
        ok = made is not None and (sent is None or made <= sent)
        (hits if ok else misses).append(cc.id)
    n = len(ccs)
    return {
        "key": KPI_KEY,
        "value": (len(hits) / n) if n else None,
        "numerator": len(hits),
        "denominator": n,
        "missing": misses,
    }


def record_snapshot(session: Session, campaign_id: str, *, clock: Clock) -> Any:
    from paralax.db.models import KpiDefinition, KpiSnapshot

    if session.scalars(select(KpiDefinition).where(KpiDefinition.key == KPI_KEY)).first() is None:
        session.add(KpiDefinition(**KPI_DEFINITION))
    k = p12_report_before_first_message(session, campaign_id)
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
