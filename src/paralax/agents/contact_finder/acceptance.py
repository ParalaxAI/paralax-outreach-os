"""Acceptance rule for the Contact Finder's handover (what Agent 10, the Channel Operator, checks before it
sends to a contact point): "only verified details are handed over; nothing unverified is ever sent to"
(CF-001, CF-042, CF-044). Recorded as a ``HandoverCheck`` (contact_finder -> channel_operator)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from paralax.agents.handover import check_handover
from paralax.core.clock import Clock
from paralax.db.models import ContactPoint, Person

FROM_AGENT = "contact_finder"


def contact_handover_failures(session: Session, contact_point_id: str) -> list[str]:
    from paralax.domain.suppression import is_suppressed

    cp = session.get(ContactPoint, contact_point_id)
    if cp is None:
        return ["unknown contact point"]
    fails = []
    if cp.verification != "verified":
        fails.append(f"verification is {cp.verification!r}")
    if not (cp.source or "").strip() or cp.collected_at is None:
        fails.append("no source or collection date (CF-044)")
    if not cp.verifier or cp.verified_at is None:
        fails.append("no verifier or verified_at (CF-004)")
    if cp.erased_at is not None:
        fails.append("erased")
    if not (cp.value_normalized or "").strip():
        fails.append("empty value")
    person = session.get(Person, cp.person_id) if cp.person_id else None
    if person is None or person.erased_at is not None:
        fails.append("person missing or erased")
    if cp.channel == "whatsapp" and (cp.details or {}).get("confidence") not in (0.9, 0.75):
        fails.append("WhatsApp without a CF-023 confidence")
    if cp.channel == "linkedin" and not cp.provider_ref:
        fails.append("LinkedIn without a provider id (sends are addressed to it)")
    hits = is_suppressed(
        session,
        person_id=cp.person_id,
        company_id=cp.company_id,
        contact_values=[(cp.channel, cp.value_normalized)] if cp.erased_at is None else [],
    )
    fails += hits
    return fails


def check_contact_handover(
    session: Session, contact_point_id: str, *, clock: Clock, to_agent: str = "channel_operator"
) -> bool:
    return check_handover(
        session,
        from_agent=FROM_AGENT,
        to_agent=to_agent,
        subject_type="contact_point",
        subject_id=contact_point_id,
        check_fn=lambda: contact_handover_failures(session, contact_point_id),
        clock=clock,
    )
