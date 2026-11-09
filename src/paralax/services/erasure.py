"""Erasure on request (guardrail 7; owner decision D3): honoured immediately, on every channel.

Given any identifier (email, phone, LinkedIn URL) or a person id:
1. Suppress first: the person id, every contact point they have, and the identifiers given (even ones we
   never stored), as salted hashes, so no channel or account can reach them again.
2. Scrub personal data: name, title, profile URL and person card; contact values; message subjects and
   bodies to and from them; person-level findings and hooks; the readable copy on suppression rows.
3. Move their leads to Do-not-contact and cancel their pending jobs.
4. Keep the anonymous skeleton (ids, timestamps, states, events) so history and KPIs stay correct, and
   record an ErasureRequest that holds no personal data.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock, SystemClock
from paralax.db.events import record_event, transition_lead
from paralax.db.models import ContactPoint, ErasureRequest, Finding, Lead, Message, Person, Suppression
from paralax.domain.lead_states import LeadState, can_transition
from paralax.domain.suppression import (
    hash_value,
    normalize_for_type,
    suppress,
    suppress_person_everywhere,
    suppression_type_for,
)

ERASED = "[erased]"


@dataclass
class ErasureResult:
    request_id: str
    people: list[str] = field(default_factory=list)
    contact_points: int = 0
    messages: int = 0
    findings: int = 0
    leads_to_dnc: int = 0
    jobs_cancelled: int = 0


def _matching_people(session: Session, identifiers: list[tuple[str, str]]) -> set[str]:
    people: set[str] = set()
    channel_types = {"email": ("email",), "phone": ("phone", "whatsapp"), "linkedin": ("linkedin",)}
    for kind, value in identifiers:
        norm = normalize_for_type(kind, value)
        for cp in session.scalars(
            select(ContactPoint).where(
                ContactPoint.channel.in_(channel_types[kind]), ContactPoint.value_normalized == norm
            )
        ):
            if cp.person_id:
                people.add(cp.person_id)
        if kind == "linkedin":
            for p in session.scalars(select(Person).where(Person.profile_url == norm)):
                people.add(p.id)
    return people


def _scrub_whatsapp_checks(session: Session, number: str) -> None:
    """The WhatsApp check ledger is keyed by salted hash; the profile name it kept as evidence goes."""
    from paralax.db.models import WhatsAppNumberCheck

    h = hash_value("phone", number)
    for row in session.scalars(select(WhatsAppNumberCheck).where(WhatsAppNumberCheck.number_hash == h)):
        row.profile_name = ""


def erase(
    session: Session,
    *,
    email: str | None = None,
    phone: str | None = None,
    linkedin: str | None = None,
    person_id: str | None = None,
    requested_by: str,
    clock: Clock | None = None,
    reason: str = "erasure",
    source: str = "erasure_request",
    actor_type: str = "user",
) -> ErasureResult:
    """``reason``/``source``/``actor_type`` let the retention job (services/retention.py) reuse this exact
    path while saying why: ``retention`` / ``retention_job`` / ``system``."""
    from paralax.orchestrator.queue import cancel_jobs

    clock = clock or SystemClock()
    now = clock.now()
    identifiers = [(k, v) for k, v in (("email", email), ("phone", phone), ("linkedin", linkedin)) if v]
    if not identifiers and not person_id:
        raise ValueError("give an email, phone, LinkedIn URL or person id")

    # 1) suppress first, including identifiers we never stored
    for kind, value in identifiers:
        suppress(
            session,
            type=kind,
            value=value,
            reason=reason,
            source=source,
            created_by=requested_by,
            clock=clock,
        )
        if kind == "phone":
            _scrub_whatsapp_checks(session, value)
    people = _matching_people(session, identifiers)
    if person_id:
        people.add(person_id)
    for pid in people:
        suppress_person_everywhere(session, pid, reason, source=source, created_by=requested_by, clock=clock)

    label = ",".join(f"{k}:{hash_value(k, v)[:12]}" for k, v in identifiers) or "person"
    req = ErasureRequest(subject=label, requested_at=now, tables_scrubbed=[])
    session.add(req)
    session.flush()
    res = ErasureResult(request_id=req.id, people=sorted(people))

    # 2) scrub
    cp_hashes: set[str] = set()
    for pid in people:
        person = session.get(Person, pid)
        if person is None:
            continue
        if person.profile_url:
            cp_hashes.add(hash_value("linkedin", person.profile_url))
        person.full_name, person.title, person.profile_url, person.card = "", "", "", {}
        person.erased_at = now
        for cp in session.scalars(select(ContactPoint).where(ContactPoint.person_id == pid)):
            if cp.channel in ("whatsapp", "phone") and cp.erased_at is None:
                _scrub_whatsapp_checks(session, cp.value_normalized)
            if cp.erased_at is None and cp.value_normalized:
                try:  # its suppression row's readable copy goes too (erasure by person id gave no values)
                    cp_hashes.add(hash_value(suppression_type_for(cp.channel), cp.value_normalized))
                except ValueError:
                    pass
            cp.value_normalized = f"erased:{cp.id}"
            cp.provider_ref = ""  # the platform id identifies the person too
            cp.erased_at = now
            res.contact_points += 1
        for f in session.scalars(select(Finding).where(Finding.person_id == pid)):
            f.text, f.source_url, f.extra = ERASED, "", {}
            res.findings += 1
        for lead in session.scalars(select(Lead).where(Lead.person_id == pid)):
            for m in session.scalars(select(Message).where(Message.lead_id == lead.id)):
                m.subject, m.body = ERASED, ERASED
                res.messages += 1
            # 3) Do-not-contact + cancel pending work
            if can_transition(lead.state, LeadState.DO_NOT_CONTACT):
                transition_lead(
                    session,
                    lead,
                    LeadState.DO_NOT_CONTACT,
                    actor_type=actor_type,
                    actor_id=requested_by,
                    reason="erasure request" if reason == "erasure" else f"{reason}: personal data erased",
                    clock=clock,
                )
                res.leads_to_dnc += 1
            res.jobs_cancelled += cancel_jobs(session, lead_id=lead.id)
        record_event(
            session,
            entity_type="person",
            entity_id=pid,
            type="person.erased",
            actor_type=actor_type,
            actor_id=requested_by,
            payload={"erasure_request_id": req.id, "reason": reason},
            clock=clock,
        )

    # the readable copy on suppression rows goes too; the hashes stay so they're never contacted again
    hashes = {hash_value(k, v) for k, v in identifiers} | {hash_value("person", p) for p in people}
    hashes |= cp_hashes
    for sup in session.scalars(select(Suppression).where(Suppression.value_hash.in_(hashes))):
        sup.value_display = ""

    # the PDPL lawful-basis records stay (accountability) without their source strings
    from paralax.compliance.lawful_basis import scrub_for_people

    scrub_for_people(session, people, now=now)

    req.tables_scrubbed = [
        "people",
        "contact_points",
        "findings",
        "messages",
        "suppressions.value_display",
        "lawful_basis_records.contact_sources",
    ]
    req.completed_at = clock.now()
    session.flush()
    return res
