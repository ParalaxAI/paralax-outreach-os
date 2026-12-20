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


def _suppress_cp(
    session: Session, cp: ContactPoint, *, reason: str, source: str, created_by: str, clock: Clock
) -> None:
    if not cp.value_normalized or cp.erased_at is not None:
        return
    try:
        t = suppression_type_for(cp.channel)
    except ValueError:
        return
    if normalize_for_type(t, cp.value_normalized):
        suppress(
            session,
            type=t,
            value=cp.value_normalized,
            reason=reason,
            source=source,
            created_by=created_by,
            clock=clock,
        )


def erase_contact_point(
    session: Session,
    cp: ContactPoint,
    *,
    requested_by: str,
    clock: Clock | None = None,
    reason: str = "erasure",
    source: str = "erasure_request",
    actor_type: str = "user",
) -> bool:
    """Erase ONE contact point that is personal data although it sits on a company-level record (retention:
    a sole owner's personal mobile used as the company number). Suppressed by hash first (kept forever), then
    the value, platform id and WhatsApp profile name go, it is removed from the company's phone list, the
    messages sent to it are scrubbed and the lawful-basis records drop its source. The person record, the
    company and the lead stay. Returns False if it was already erased."""
    from paralax.db.models import Company

    clock = clock or SystemClock()
    now = clock.now()
    if cp.erased_at is not None:
        return False
    _suppress_cp(session, cp, reason=reason, source=source, created_by=requested_by, clock=clock)
    value = cp.value_normalized
    hashes: set[str] = set()
    try:
        hashes.add(hash_value(suppression_type_for(cp.channel), value))
    except ValueError:
        pass
    if cp.channel in ("whatsapp", "phone"):
        _scrub_whatsapp_checks(session, value)
        company = session.get(Company, cp.company_id) if cp.company_id else None
        if company is not None and company.phones:
            norm = normalize_for_type("phone", value)
            company.phones = [
                p
                for p in company.phones
                if normalize_for_type("phone", str(p.get("value") if isinstance(p, dict) else p)) != norm
            ]
    for m in session.scalars(select(Message).where(Message.contact_point_id == cp.id)):
        m.subject, m.body = ERASED, ERASED
    cp.value_normalized = f"erased:{cp.id}"
    cp.provider_ref = ""
    cp.erased_at = now
    for sup in session.scalars(select(Suppression).where(Suppression.value_hash.in_(hashes))):
        sup.value_display = ""
    from paralax.compliance.lawful_basis import scrub_contact_point

    scrub_contact_point(session, cp.id)
    record_event(
        session,
        entity_type="contact_point",
        entity_id=cp.id,
        type="contact_point.erased",
        actor_type=actor_type,
        actor_id=requested_by,
        payload={"reason": reason, "channel": cp.channel, "company_id": cp.company_id},
        clock=clock,
    )
    session.flush()
    return True


def _erase_trail(session: Session, people: set[str]) -> int:
    """The agent trail keeps nothing about an erased person: their steps and outputs (and those of their
    leads) are deleted. The company-level steps of the same jobs stay; they never name the person (spec §9.4).
    The retention job erases through ``erase`` too, so it removes the same rows."""
    from sqlalchemy import delete, or_

    from paralax.db.models import TrailOutput, TrailStep

    if not people:
        return 0
    lead_ids = set(session.scalars(select(Lead.id).where(Lead.person_id.in_(people))))
    n = 0
    for model in (TrailStep, TrailOutput):
        conds = [model.person_id.in_(people)]
        if lead_ids:
            conds.append(model.lead_id.in_(lead_ids))
        if model is TrailOutput:
            conds.append(TrailOutput.output_id.in_(people | lead_ids))
        n += session.execute(delete(model).where(or_(*conds))).rowcount or 0
    return n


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
    keep_contact_point_ids: frozenset[str] | set[str] = frozenset(),
) -> ErasureResult:
    """``reason``/``source``/``actor_type`` let the retention job (services/retention.py) reuse this exact
    path while saying why: ``retention`` / ``retention_job`` / ``system``.

    ``keep_contact_point_ids`` (retention only; owner decision 10 Nov): company-level contact points held on
    a named person's record (the main office line, a role mailbox, the number the company publishes) are
    business data: they are neither scrubbed nor suppressed. An erasure REQUEST never passes this."""
    from paralax.orchestrator.queue import cancel_jobs

    clock = clock or SystemClock()
    now = clock.now()
    identifiers = [(k, v) for k, v in (("email", email), ("phone", phone), ("linkedin", linkedin)) if v]
    if not identifiers and not person_id:
        raise ValueError("give an email, phone, LinkedIn URL or person id")

    from paralax.services.workflow_privacy import scrub_operations

    scrub_operations(session, email=email, linkedin=linkedin, person_id=person_id)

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
        scrub_operations(session, person_id=pid)
    for pid in people:
        if not keep_contact_point_ids:
            suppress_person_everywhere(
                session, pid, reason, source=source, created_by=requested_by, clock=clock
            )
            continue
        suppress(
            session,
            type="person",
            value=pid,
            reason=reason,
            source=source,
            created_by=requested_by,
            clock=clock,
        )
        person = session.get(Person, pid)
        if person is not None and person.profile_url and "linkedin" in person.profile_url.lower():
            suppress(
                session,
                type="linkedin",
                value=person.profile_url,
                reason=reason,
                source=source,
                created_by=requested_by,
                clock=clock,
            )
        for cp in session.scalars(select(ContactPoint).where(ContactPoint.person_id == pid)):
            if cp.id not in keep_contact_point_ids:
                _suppress_cp(session, cp, reason=reason, source=source, created_by=requested_by, clock=clock)

    _erase_trail(session, people)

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
        if person.company_id:
            from paralax.services.site_snapshots import erase_company_snapshots

            erase_company_snapshots(session, person.company_id, clock=clock)
        if person.profile_url:
            cp_hashes.add(hash_value("linkedin", person.profile_url))
        person.full_name, person.title, person.profile_url, person.card = "", "", "", {}
        person.erased_at = now
        for cp in session.scalars(select(ContactPoint).where(ContactPoint.person_id == pid)):
            if cp.id in keep_contact_point_ids:
                continue  # company-level business contact (retention only): kept as is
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
