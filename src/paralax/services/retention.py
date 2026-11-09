"""Retention job (Day 5; PDPL storage limitation): erase people who never replied, N months after last
contact.

Runs daily (``retention.run`` job, queued by the scheduler; ``paralax retention`` by hand, ``--dry-run`` to
see what would go). For each PERSON (erasure is per person, so every lead of theirs must qualify):
- none of their leads ever replied: no inbound message, no thread with an inbound time, and no lead in a
  state that only a reply leads to (replied, warm, meeting booked, proposal sent, won, lost). People who
  replied follow the Conversation Manager's lifecycle and are NEVER touched here;
- their last contact (latest outbound message sent to any of their leads; a never-contacted lead counts from
  when it was created) is older than ``RETENTION_MONTHS`` (default 6) months;
- not already erased.
They go through ``services.erasure.erase`` (the same path as an erasure request): suppressed first by salted
hash (kept forever, so they are never re-added), personal data scrubbed, leads to Do-not-contact, jobs
cancelled. Companies, company-level findings and the anonymous history are kept. Suppression rows are never
deleted. Each erasure logs ``retention.erased``; each run logs ``retention.run``. Dry run writes NOTHING.
Idempotent: an erased person is skipped next time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.compliance.lawful_basis import add_months, retention_months
from paralax.core.clock import Clock, SystemClock
from paralax.db.events import record_event
from paralax.db.models import Lead, Message, Person, Thread
from paralax.domain.lead_states import LeadState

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


@dataclass
class RetentionCandidate:
    person_id: str
    lead_ids: list[str]
    last_contact_at: datetime


@dataclass
class RetentionResult:
    dry_run: bool
    months: int
    cutoff: datetime
    candidates: list[RetentionCandidate] = field(default_factory=list)
    erased: list[str] = field(default_factory=list)
    erasure_request_ids: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "months": self.months,
            "cutoff": self.cutoff.isoformat(),
            "eligible": len(self.candidates),
            "erased": len(self.erased),
        }


def _aware(dt: datetime | None) -> datetime | None:
    from datetime import UTC

    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def find_candidates(session: Session, *, now: datetime, months: int) -> list[RetentionCandidate]:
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
    erased_people = set(session.scalars(select(Person.id).where(Person.erased_at.is_not(None))))

    out: list[RetentionCandidate] = []
    for pid, leads in by_person.items():
        if pid in erased_people:
            continue
        if any(lead.id in replied_leads or lead.state in REPLIED_STATES for lead in leads):
            continue
        stamps = [_aware(last_out.get(lead.id)) or _aware(lead.created_at) for lead in leads]
        stamps = [s for s in stamps if s is not None]
        if not stamps:
            continue
        last = max(stamps)
        if last <= cutoff:
            out.append(RetentionCandidate(pid, sorted(lead.id for lead in leads), last))
    out.sort(key=lambda c: (c.last_contact_at, c.person_id))
    return out


def run_retention(
    session: Session,
    *,
    clock: Clock | None = None,
    months: int | None = None,
    dry_run: bool = False,
) -> RetentionResult:
    from paralax.services.erasure import erase

    clock = clock or SystemClock()
    now = clock.now()
    months = int(months) if months else retention_months()
    res = RetentionResult(dry_run=dry_run, months=months, cutoff=add_months(now, -months))
    res.candidates = find_candidates(session, now=now, months=months)
    if dry_run:
        return res  # nothing written: the owner sees what WOULD be erased

    for c in res.candidates:
        er = erase(
            session,
            person_id=c.person_id,
            requested_by=ACTOR,
            clock=clock,
            reason="retention",
            source="retention_job",
            actor_type="system",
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
