"""Contact Finder KPIs over the database (CF-042).

- ``primary_verified_share``: the share of wave-1 leads with >= 1 verified contact point on their primary
  channel (target 80%). Company-level contacts count with WhatsApp as their primary channel (WhatsApp first,
  owner 10 Nov 2026) unless their card says otherwise.
- ``verified_by``: verified contact points by channel and by source kind.
- ``handover_quality``: 1 - the share of handovers the Channel Operator rejected.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.contact_finder.rules import classify_source_string
from paralax.agents.handover import quality_score, rejection_rate
from paralax.db.models import Company, ContactPoint, Lead, Person

AGENT = "contact_finder"


def primary_verified_share(session: Session, campaign_id: str, *, target: float = 0.80) -> dict[str, Any]:
    leads = session.scalars(select(Lead).where(Lead.campaign_id == campaign_id, Lead.wave == 1)).all()
    total = hit = 0
    for lead in leads:
        person = session.get(Person, lead.person_id)
        if person is None or person.erased_at is not None:
            continue
        primary = str(
            (person.card or {}).get("primary_channel")
            or ("whatsapp" if person.is_company_contact else "email")
        )
        total += 1
        ok = session.scalars(
            select(ContactPoint.id).where(
                ContactPoint.person_id == person.id,
                ContactPoint.channel == primary,
                ContactPoint.verification == "verified",
                ContactPoint.erased_at.is_(None),
            )
        ).first()
        hit += ok is not None
    share = hit / total if total else None
    return {
        "kpi": "wave1_primary_channel_verified_share",
        "campaign_id": campaign_id,
        "people": total,
        "verified": hit,
        "share": share,
        "target": target,
        "met": share is not None and share >= target,
    }


def verified_by(session: Session, campaign_id: str) -> dict[str, dict[str, int]]:
    rows = session.execute(
        select(ContactPoint, Company.normalized_domain)
        .join(Person, Person.id == ContactPoint.person_id)
        .join(Lead, Lead.person_id == Person.id)
        .join(Company, Company.id == ContactPoint.company_id, isouter=True)
        .where(Lead.campaign_id == campaign_id, ContactPoint.verification == "verified")
    ).all()
    by_channel: dict[str, int] = {}
    by_source: dict[str, int] = {}
    for cp, dom in rows:
        by_channel[cp.channel] = by_channel.get(cp.channel, 0) + 1
        kind = classify_source_string(cp.source or "", company_domain=dom or "").type or "none"
        by_source[kind] = by_source.get(kind, 0) + 1
    return {"by_channel": by_channel, "by_source": by_source}


def handover_quality(session: Session) -> dict[str, Any]:
    return {
        "kpi": "handover_quality",
        "quality": quality_score(session, AGENT),
        "rejection_rate": rejection_rate(session, AGENT),
    }
