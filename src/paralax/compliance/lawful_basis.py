"""PDPL lawful-basis record per lead (Day 5, UAE compliance pack; docs/compliance/UAE_PACK.md).

Federal Decree-Law 45/2021 (PDPL) asks a controller to process personal data lawfully, for a clear and
specific purpose, limited to what is needed, kept no longer than needed, and to be able to show it
(accountability). For each lead we store WHY we hold their data and WHERE it came from:

- lawful basis: ``legitimate_interest_b2b`` (business contact details used for a business offer). This is OUR
  reading and an open legal question: PDPL Art. 4 lists consent exceptions and the Executive Regulations are
  not yet published; see the pack's open questions. Owner decision D3: B2B legitimate interest, sources
  stored.
- purpose, data categories, the source and collection date of each contact point (no contact values here),
  the last contact and the retention date (``RETENTION_MONTHS`` after the last contact;
  services/retention.py).

Created for every new lead by a flush hook (``db/hooks.py``), so no creation path can skip it; refreshed when
the lead is first contacted (``db.events.transition_lead`` → Contacted). Gate 8 blocks a first message to a
lead without a valid record (fail closed; ``orchestrator/gates/compliance.py``).
"""

from __future__ import annotations

import calendar
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.ids import new_id

LAWFUL_BASIS = "legitimate_interest_b2b"
PURPOSE = (
    "Business-to-business outreach: one-to-one messages to the company's people or published business "
    "contact points about a short, evidence-based report on the company, and follow-up of their replies."
)
VALID_BASES = frozenset({LAWFUL_BASIS})


def add_months(dt: datetime, months: int) -> datetime:
    y, m = divmod(dt.month - 1 + months, 12)
    year, month = dt.year + y, m + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def retention_months() -> int:
    from paralax.core.config import get_settings

    try:
        return max(1, int(get_settings().retention_months))
    except (TypeError, ValueError):
        return 6


def _contact_points(session: Session, person_id: str | None) -> list[Any]:
    from paralax.db.models import ContactPoint

    if not person_id:
        return []
    with session.no_autoflush:
        rows = list(session.scalars(select(ContactPoint).where(ContactPoint.person_id == person_id)))
    pending = [o for o in session.new if isinstance(o, ContactPoint) and o.person_id == person_id]
    seen = {id(r) for r in rows}
    return rows + [p for p in pending if id(p) not in seen]


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


def contact_sources(session: Session, person_id: str | None) -> list[dict[str, Any]]:
    out = []
    for cp in _contact_points(session, person_id):
        if cp.erased_at is not None:
            continue
        out.append(
            {
                "contact_point_id": cp.id,
                "channel": cp.channel,
                "source": (cp.source or "")[:500] or "(not recorded)",
                "collected_at": _iso(cp.collected_at),
            }
        )
    return out


def data_categories(session: Session, person_id: str | None) -> list[str]:
    from paralax.db.models import Person

    cats: list[str] = []
    with session.no_autoflush:
        person = session.get(Person, person_id) if person_id else None
    if person is not None and not person.is_company_contact and (person.full_name or person.title):
        cats.append("name and job title")
    channels = sorted({cp.channel for cp in _contact_points(session, person_id)})
    cats.append("business contact details" + (f" ({', '.join(channels)})" if channels else ""))
    if person is not None and person.profile_url:
        cats.append("professional profile link")
    cats += ["public information about the company", "messages exchanged with us"]
    return cats


def get_record(session: Session, lead_id: str | None) -> Any:
    from paralax.db.models import LawfulBasisRecord

    if not lead_id:
        return None
    for obj in session.new:  # created in this unit of work but not flushed yet
        if isinstance(obj, LawfulBasisRecord) and obj.lead_id == lead_id:
            return obj
    with session.no_autoflush:
        return session.scalars(select(LawfulBasisRecord).where(LawfulBasisRecord.lead_id == lead_id)).first()


def ensure_for_new_lead(session: Session, lead: Any, *, now: datetime | None = None) -> Any:
    """Called from the flush hook for every new Lead: build its record (idempotent)."""
    from paralax.db.models import LawfulBasisRecord

    if not lead.id:
        lead.id = new_id()
    existing = get_record(session, lead.id)
    if existing is not None:
        return existing
    now = now or datetime.now(UTC)
    rec = LawfulBasisRecord(
        id=new_id(),
        lead_id=lead.id,
        person_id=lead.person_id or "",
        campaign_id=lead.campaign_id,
        lawful_basis=LAWFUL_BASIS,
        purpose=PURPOSE,
        data_categories=data_categories(session, lead.person_id),
        contact_sources=contact_sources(session, lead.person_id),
        retention_until=add_months(now, retention_months()),
    )
    rec.lead = lead  # orders the INSERTs: lead first
    session.add(rec)
    return rec


def on_contacted(session: Session, lead: Any, *, now: datetime) -> Any:
    """The lead was contacted: refresh sources and categories, set the last contact and the retention date."""
    rec = get_record(session, lead.id) or ensure_for_new_lead(session, lead, now=now)
    rec.contact_sources = contact_sources(session, lead.person_id)
    rec.data_categories = data_categories(session, lead.person_id)
    rec.last_contact_at = now
    rec.retention_until = add_months(now, retention_months())
    return rec


def problems(record: Any) -> list[str]:
    """Why this record does not support a first message (empty = it does)."""
    if record is None:
        return ["compliance:no_lawful_basis_record"]
    out = []
    if (record.lawful_basis or "") not in VALID_BASES:
        out.append("compliance:lawful_basis_invalid")
    if not (record.purpose or "").strip():
        out.append("compliance:lawful_basis_no_purpose")
    if record.erased_at is not None:
        out.append("compliance:lawful_basis_erased")
    return out


def scrub_for_people(session: Session, person_ids: set[str] | list[str], *, now: datetime) -> int:
    """On erasure: keep the record (accountability: we held data, on this basis, until now) but drop the
    source strings, which can themselves identify the person (e.g. a profile URL)."""
    from paralax.db.models import LawfulBasisRecord

    if not person_ids:
        return 0
    n = 0
    for rec in session.scalars(select(LawfulBasisRecord).where(LawfulBasisRecord.person_id.in_(person_ids))):
        rec.contact_sources = [
            {"channel": s.get("channel"), "source": "[erased]", "collected_at": s.get("collected_at")}
            for s in (rec.contact_sources or [])
            if isinstance(s, dict)
        ]
        rec.erased_at = now
        n += 1
    return n


def scrub_contact_point(session: Session, contact_point_id: str) -> int:
    """One contact point was erased on its own (retention): drop its source string from every record."""
    from paralax.db.models import LawfulBasisRecord

    n = 0
    for rec in session.scalars(select(LawfulBasisRecord)):
        sources = rec.contact_sources or []
        if not any(isinstance(x, dict) and x.get("contact_point_id") == contact_point_id for x in sources):
            continue
        rec.contact_sources = [
            {**x, "source": "[erased]"}
            if isinstance(x, dict) and x.get("contact_point_id") == contact_point_id
            else x
            for x in sources
        ]
        n += 1
    return n
