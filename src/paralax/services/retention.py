"""Retention job (Day 5; PDPL storage limitation): erase PERSONAL data of people who never replied, N months
after last contact. Business data about companies is kept (owner decision 10 Nov 2026).

Runs daily (``retention.run`` job, queued by the scheduler; ``paralax retention`` by hand, ``--dry-run`` to
see what would go). Eligibility is per record holder (a person row), over all their leads:
- none of their leads ever replied: no inbound message, no thread with an inbound time, and no lead in a
  state that only a reply leads to (replied, warm, meeting booked, proposal sent, won, lost). People who
  replied follow the Conversation Manager's lifecycle and are NEVER touched here;
- their last contact (latest outbound message to any of their leads; a never-contacted lead counts from
  when it was created, owner decision 10 Nov) is ``RETENTION_MONTHS`` (default 6) months ago or more;
- not already erased.

What is erased (owner decision 10 Nov 2026):
- **Named people** (``Person.is_company_contact`` false): everything personal, through
  ``services.erasure.erase`` (the same path as an erasure request): their own mobiles and emails, name,
  title, profile, person card, person findings, messages; suppressed first by salted hash (kept forever, so
  never re-added); leads to Do-not-contact. Company-level contact points that happen to sit on their record
  are KEPT (see "business" below).
- **Company-level contacts** (the company's contact record): kept, with ONE exception: a sole owner's
  personal mobile used as the company number is personal data and is erased on its own
  (``services.erasure.erase_contact_point``; hash kept). The company-contact record and its lead stay.

Business contact point (kept), per ``classify``:
- a role mailbox (info@, sales@ ...; ``domain.contacts.is_role_address``);
- a number in the company's own phone list (from its Google / listing page / website);
- any contact point on the company-contact record, unless it is personal (next rule).
Personal contact point (erased):
- flagged personal by the Contact Finder (``details.personal is True`` or ``details.line_type ==
  "personal"``);
- **sole owner's personal mobile** (the rule we chose): a WhatsApp/phone number that is a UAE mobile
  (+971 5x, i.e. 05x locally) on the company-contact record, where the company has exactly ONE named person
  and that person's title says owner / founder / proprietor (English or Arabic). A UAE mobile on a company
  with several named people, or whose only named person is not the owner, is treated as the business line;
- every other contact point on a named person's record.

Companies, company-level findings and the anonymous history are kept. Suppression rows are never deleted.
Each erasure logs ``retention.erased`` (person) or ``contact_point.erased`` (+ ``retention.erased_line``);
each run logs ``retention.run``. Dry run writes NOTHING. Idempotent: erased records are skipped next time.
Known limit: the sole-owner rule reads the owner's title, so if the owner's own record was erased in an
EARLIER run while the company line was not yet eligible, the line is later treated as business.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.compliance.lawful_basis import add_months, retention_months
from paralax.core.clock import Clock, SystemClock
from paralax.db.events import record_event
from paralax.db.models import Company, ContactPoint, Lead, Message, Person, Thread
from paralax.domain.contacts import is_role_address
from paralax.domain.lead_states import LeadState
from paralax.domain.suppression import normalize_for_type

ACTOR = "retention_job"
# states only reachable after the person wrote to us (or a human moved them): never retention-erased
REPLIED_STATES = frozenset(
    s.value
    for s in (
        LeadState.REPLIED,
        LeadState.WARM,
        LeadState.MEETING_BOOKED,
        LeadState.PROPOSAL_SENT,
        LeadState.WON,
        LeadState.LOST,
    )
)
UAE_MOBILE = re.compile(r"^\+9715\d{8}$")  # +971 5x xxx xxxx (05x locally)
OWNER_TITLE = re.compile(
    r"\b(?:owner|co-?owner|founder|co-?founder|proprietor|sole\s+trader)\b|مالك|صاحب|مؤسس", re.IGNORECASE
)


@dataclass
class RetentionCandidate:
    person_id: str
    lead_ids: list[str]
    last_contact_at: datetime
    keep_contact_point_ids: list[str] = field(default_factory=list)  # business contacts on their record


@dataclass
class LineCandidate:
    contact_point_id: str
    company_id: str | None
    person_id: str
    last_contact_at: datetime
    why: str


@dataclass
class RetentionResult:
    dry_run: bool
    months: int
    cutoff: datetime
    candidates: list[RetentionCandidate] = field(default_factory=list)
    lines: list[LineCandidate] = field(default_factory=list)
    erased: list[str] = field(default_factory=list)
    erased_lines: list[str] = field(default_factory=list)
    erasure_request_ids: list[str] = field(default_factory=list)
    enquiries: list[str] = field(default_factory=list)  # mystery-shop chats older than the window
    enquiries_erased: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "months": self.months,
            "cutoff": self.cutoff.isoformat(),
            "eligible": len(self.candidates),
            "erased": len(self.erased),
            "eligible_lines": len(self.lines),
            "erased_lines": len(self.erased_lines),
            "eligible_enquiries": len(self.enquiries),
            "erased_enquiries": len(self.enquiries_erased),
        }


def _aware(dt: datetime | None) -> datetime | None:
    from datetime import UTC

    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _company_phones(company: Company | None) -> set[str]:
    out = set()
    for p in (company.phones or []) if company is not None else []:
        raw = p.get("value") if isinstance(p, dict) else p
        norm = normalize_for_type("phone", str(raw or ""))
        if norm:
            out.add(norm)
    return out


def _flagged_personal(cp: ContactPoint) -> bool:
    d = cp.details or {}
    return d.get("personal") is True or str(d.get("line_type") or "").lower() == "personal"


def sole_owner(session: Session, company_id: str | None) -> Person | None:
    """The company's only named person, if their title says owner/founder; else None."""
    if not company_id:
        return None
    named = [
        p
        for p in session.scalars(
            select(Person).where(Person.company_id == company_id, Person.is_company_contact.is_(False))
        )
        if (p.full_name or "").strip() and p.erased_at is None
    ]
    if len(named) == 1 and OWNER_TITLE.search(named[0].title or ""):
        return named[0]
    return None


def classify(session: Session, cp: ContactPoint, person: Person | None) -> tuple[str, str]:
    """("business" | "personal", why) for one contact point (see the module docstring)."""
    if _flagged_personal(cp):
        return "personal", "flagged personal by the Contact Finder"
    company = session.get(Company, cp.company_id) if cp.company_id else None
    is_phone = cp.channel in ("whatsapp", "phone")
    company_contact = person is None or person.is_company_contact
    if company_contact:
        if is_phone and UAE_MOBILE.match(cp.value_normalized or ""):
            owner = sole_owner(session, cp.company_id or (person.company_id if person else None))
            if owner is not None:
                return "personal", "sole owner's personal mobile used as the company number"
        return "business", "company-level contact"
    if cp.channel == "email" and is_role_address(cp.value_normalized or ""):
        return "business", "role mailbox"
    if is_phone and normalize_for_type("phone", cp.value_normalized or "") in _company_phones(company):
        return "business", "number the company publishes"
    return "personal", "a named person's own contact"


def _eligible_holders(
    session: Session, *, now: datetime, months: int
) -> list[tuple[str, list[Lead], datetime]]:
    cutoff = add_months(now, -months)
    by_person: dict[str, list[Lead]] = {}
    for lead in session.scalars(select(Lead)):
        by_person.setdefault(lead.person_id, []).append(lead)
    if not by_person:
        return []
    replied_leads = set(
        session.scalars(
            select(Message.lead_id).where(Message.direction == "in", Message.lead_id.is_not(None))
        )
    )
    replied_leads |= set(session.scalars(select(Thread.lead_id).where(Thread.last_inbound_at.is_not(None))))
    last_out = dict(
        session.execute(
            select(Message.lead_id, func.max(Message.sent_at))
            .where(Message.direction == "out", Message.sent_at.is_not(None))
            .group_by(Message.lead_id)
        ).all()
    )
    out = []
    for pid, leads in by_person.items():
        if any(lead.id in replied_leads or lead.state in REPLIED_STATES for lead in leads):
            continue
        stamps = [_aware(last_out.get(lead.id)) or _aware(lead.created_at) for lead in leads]
        stamps = [s for s in stamps if s is not None]
        if stamps and max(stamps) <= cutoff:
            out.append((pid, leads, max(stamps)))
    return out


def find_candidates(
    session: Session, *, now: datetime, months: int
) -> tuple[list[RetentionCandidate], list[LineCandidate]]:
    people: list[RetentionCandidate] = []
    lines: list[LineCandidate] = []
    for pid, leads, last in _eligible_holders(session, now=now, months=months):
        person = session.get(Person, pid)
        if person is None:
            continue
        cps = [
            cp
            for cp in session.scalars(select(ContactPoint).where(ContactPoint.person_id == pid))
            if cp.erased_at is None
        ]
        if person.is_company_contact:
            for cp in cps:
                kind, why = classify(session, cp, person)
                if kind == "personal":
                    lines.append(LineCandidate(cp.id, cp.company_id, pid, last, why))
            continue
        if person.erased_at is not None:
            continue
        keep = sorted(cp.id for cp in cps if classify(session, cp, person)[0] == "business")
        people.append(RetentionCandidate(pid, sorted(lead.id for lead in leads), last, keep))
    people.sort(key=lambda c: (c.last_contact_at, c.person_id))
    lines.sort(key=lambda c: (c.last_contact_at, c.contact_point_id))
    return people, lines


def find_old_enquiries(session: Session, *, now: datetime, months: int) -> list[Any]:
    """Mystery-shop chats (owner decision 10 Nov: included in the clean-up) that ended at least ``months``
    ago and still hold the company's message text."""
    from paralax.db.models import ResearchEnquiry

    cutoff = add_months(now, -months)
    out = []
    for e in session.scalars(select(ResearchEnquiry).where(ResearchEnquiry.status != "open")):
        when = _aware(e.closed_at) or _aware(e.sent_at) or _aware(e.created_at)
        if when is not None and when <= cutoff and not (e.extra or {}).get("transcript_erased_at"):
            out.append(e)
    return out


def erase_enquiry_text(session: Session, e: Any, *, clock: Clock) -> None:
    """Remove what the company's staff wrote (and our queued lines); keep who/when/how, the findings and their
    redacted evidence."""
    e.transcript = [
        {"dir": r.get("dir"), "at_utc": r.get("at_utc"), "erased": True} for r in (e.transcript or [])
    ]
    e.pending = []
    e.extra = {**(e.extra or {}), "transcript_erased_at": clock.now().isoformat()}
    record_event(
        session,
        entity_type="research_enquiry",
        entity_id=e.id,
        type="retention.enquiry_erased",
        actor_type="system",
        actor_id=ACTOR,
        campaign_id=e.campaign_id,
        payload={"company_id": e.company_id},
        clock=clock,
    )


def run_retention(
    session: Session,
    *,
    clock: Clock | None = None,
    months: int | None = None,
    dry_run: bool = False,
) -> RetentionResult:
    from paralax.services.erasure import erase, erase_contact_point

    clock = clock or SystemClock()
    now = clock.now()
    months = int(months) if months else retention_months()
    res = RetentionResult(dry_run=dry_run, months=months, cutoff=add_months(now, -months))
    # classify everything BEFORE erasing anyone (the sole-owner rule reads the owner's title)
    res.candidates, res.lines = find_candidates(session, now=now, months=months)
    old_enquiries = find_old_enquiries(session, now=now, months=months)
    res.enquiries = [e.id for e in old_enquiries]
    if dry_run:
        return res  # nothing written: the owner sees what WOULD be erased

    from paralax.services.site_snapshots import archive_old_snapshot_payloads
    from paralax.services.workflow_privacy import archive_operations

    archive_operations(session, res.cutoff)
    archived_snapshots = archive_old_snapshot_payloads(session, res.cutoff)
    if archived_snapshots:
        record_event(
            session,
            entity_type="system",
            entity_id="snapshots",
            type="retention.snapshots_archived",
            actor_type="system",
            actor_id=ACTOR,
            payload={"count": archived_snapshots, "months": months},
            clock=clock,
        )

    for e in old_enquiries:
        erase_enquiry_text(session, e, clock=clock)
        res.enquiries_erased.append(e.id)

    for line in res.lines:
        cp = session.get(ContactPoint, line.contact_point_id)
        if cp is None or not erase_contact_point(
            session,
            cp,
            requested_by=ACTOR,
            clock=clock,
            reason="retention",
            source="retention_job",
            actor_type="system",
        ):
            continue
        res.erased_lines.append(line.contact_point_id)
        record_event(
            session,
            entity_type="contact_point",
            entity_id=line.contact_point_id,
            type="retention.erased_line",
            actor_type="system",
            actor_id=ACTOR,
            payload={"months": months, "why": line.why, "last_contact_at": line.last_contact_at.isoformat()},
            clock=clock,
        )
    for c in res.candidates:
        er = erase(
            session,
            person_id=c.person_id,
            requested_by=ACTOR,
            clock=clock,
            reason="retention",
            source="retention_job",
            actor_type="system",
            keep_contact_point_ids=set(c.keep_contact_point_ids),
        )
        res.erased.append(c.person_id)
        res.erasure_request_ids.append(er.request_id)
        record_event(
            session,
            entity_type="person",
            entity_id=c.person_id,
            type="retention.erased",
            actor_type="system",
            actor_id=ACTOR,
            payload={
                "months": months,
                "last_contact_at": c.last_contact_at.isoformat(),
                "lead_ids": c.lead_ids,
                "kept_business_contact_points": c.keep_contact_point_ids,
                "erasure_request_id": er.request_id,
            },
            clock=clock,
        )
    record_event(
        session,
        entity_type="system",
        entity_id="retention",
        type="retention.run",
        actor_type="system",
        actor_id=ACTOR,
        payload=res.as_dict(),
        clock=clock,
    )
    session.flush()
    return res
