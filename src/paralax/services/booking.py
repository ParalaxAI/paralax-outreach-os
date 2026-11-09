"""Booking links and "meeting booked" (Day 5; capability ``booking``).

- ``booking_link_for``: the self-service booking link for a campaign/lead, from the bound ``booking`` adapter
  (its config ``link``, else the owner-approved Gate 4 value ``meetings.booking_link`` passed as ``fallback``,
  else the provider's API). No binding, no link or any error → ``None``: the Conversation Manager then hands
  the meeting request to a human, as before (CM-027). Agents never book on someone's behalf.
- ``handle_booking_event``: a VERIFIED provider webhook (``web/routes/booking_webhooks.py``) → the lead
  moves to Meeting booked through ``transition_lead`` (the single write path) plus a ``meeting.booked`` event.
  Idempotent per provider booking id. Anything we can't apply cleanly (unknown lead, a state that can't move
  to Meeting booked, a cancellation) becomes a human task; nothing is guessed. No attendee personal data is
  copied into events or tasks.
"""

from __future__ import annotations

import hashlib
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.adapters.capabilities.booking import BookingEvent, lead_ref
from paralax.core.clock import Clock, SystemClock
from paralax.db.events import record_event, transition_lead
from paralax.db.models import ContactPoint, Event, HumanTask, Lead
from paralax.domain.lead_states import LeadState, can_transition

log = logging.getLogger(__name__)

# States a booking can come from without surprising anyone (a booking link is only sent after a reply).
MATCHABLE_BY_EMAIL = (LeadState.REPLIED.value, LeadState.WARM.value, LeadState.MEETING_BOOKED.value)


def booking_link_for(
    session: Session,
    campaign_id: str | None,
    *,
    lead_id: str | None = None,
    fallback: str | None = None,
    clock: Clock | None = None,
) -> str | None:
    """The booking link to send this lead, or None (→ a human handles the meeting request)."""
    from paralax.adapters.impl._common import AdapterNotConfigured
    from paralax.adapters.registry import get_adapter

    try:
        adapter = get_adapter("booking", campaign_id=campaign_id, session=session, clock=clock)
    except AdapterNotConfigured:
        return None  # nothing bound: the current behaviour (meeting request → human task)
    try:
        link = adapter.scheduling_link(lead_ref=lead_ref(lead_id), fallback=fallback or None)
    except Exception:  # noqa: BLE001 - a provider error must not break the reply; a human takes the meeting
        log.exception("booking link lookup failed (campaign %s)", campaign_id)
        return None
    return str(link) if link else None


def _booking_key(ev: BookingEvent) -> str:
    raw = f"{ev.provider}|{ev.booking_uid or ''}|{ev.kind}|{ev.lead_id or ''}|{ev.start_at or ''}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def _already_handled(session: Session, key: str) -> bool:
    q = select(Event.id).where(
        Event.entity_type == "booking", Event.entity_id == key, Event.type == "booking.received"
    )
    return session.scalars(q).first() is not None


def _find_lead(session: Session, ev: BookingEvent) -> Lead | None:
    if ev.lead_id:
        lead = session.get(Lead, ev.lead_id)
        if lead is not None:
            return lead
    if not ev.attendee_emails:
        return None
    people = {
        cp.person_id
        for cp in session.scalars(
            select(ContactPoint).where(
                ContactPoint.channel == "email",
                ContactPoint.value_normalized.in_(ev.attendee_emails),
                ContactPoint.erased_at.is_(None),
            )
        )
        if cp.person_id
    }
    if not people:
        return None
    leads = list(
        session.scalars(select(Lead).where(Lead.person_id.in_(people), Lead.state.in_(MATCHABLE_BY_EMAIL)))
    )
    return leads[0] if len(leads) == 1 else None  # ambiguous → a human decides


def _task(session: Session, lead: Lead | None, reason: str, clock: Clock) -> None:
    session.add(
        HumanTask(
            kind="manual_review",
            campaign_id=lead.campaign_id if lead is not None else None,
            lead_id=lead.id if lead is not None else None,
            reason=reason,
            due_at=clock.now(),
        )
    )


def handle_booking_event(session: Session, ev: BookingEvent, *, clock: Clock | None = None) -> dict[str, Any]:
    clock = clock or SystemClock()
    key = _booking_key(ev)
    if _already_handled(session, key):
        return {"result": "duplicate"}
    lead = _find_lead(session, ev)
    start = ev.start_at.isoformat() if ev.start_at else None
    payload = {
        "provider": ev.provider,
        "provider_event": ev.provider_event,
        "kind": ev.kind,
        "lead_id": lead.id if lead is not None else None,
        "matched_by": None if lead is None else ("reference" if ev.lead_id == lead.id else "email"),
        "start_at": start,
    }
    record_event(
        session,
        entity_type="booking",
        entity_id=key,
        type="booking.received",
        actor_type="system",
        actor_id=f"booking:{ev.provider}",
        campaign_id=lead.campaign_id if lead is not None else None,
        payload=payload,
        clock=clock,
    )
    when = f" for {start}" if start else ""
    if ev.kind == "other":
        return {"result": "ignored"}
    if lead is None:
        _task(
            session,
            None,
            f"A {ev.provider} booking ({ev.kind}{when}) could not be matched to a lead. "
            "Check the booking in the calendar and link it by hand.",
            clock,
        )
        return {"result": "unmatched"}

    def lead_event(type_: str) -> None:
        record_event(
            session,
            entity_type="lead",
            entity_id=lead.id,
            type=type_,
            actor_type="system",
            actor_id=f"booking:{ev.provider}",
            campaign_id=lead.campaign_id,
            payload={"provider": ev.provider, "booking_key": key, "start_at": start},
            clock=clock,
        )

    if ev.kind == "booked":
        if lead.state == LeadState.MEETING_BOOKED.value:
            lead_event("meeting.booked")
            return {"result": "already_booked", "lead_id": lead.id}
        if not can_transition(lead.state, LeadState.MEETING_BOOKED):
            lead_event("meeting.booked")
            _task(
                session,
                lead,
                f"They booked a meeting{when} through {ev.provider}, but the lead is "
                f"'{lead.state}', which can't move to Meeting booked automatically. Please review.",
                clock,
            )
            return {"result": "needs_review", "lead_id": lead.id}
        transition_lead(
            session,
            lead,
            LeadState.MEETING_BOOKED,
            actor_type="system",
            actor_id=f"booking:{ev.provider}",
            reason=f"meeting booked via {ev.provider}",
            clock=clock,
        )
        lead_event("meeting.booked")
        return {"result": "booked", "lead_id": lead.id}

    if ev.kind == "rescheduled":
        lead_event("meeting.rescheduled")
        return {"result": "rescheduled", "lead_id": lead.id}

    # cancelled: back to Warm when it was booked; a human follows up (no automatic re-booking chase)
    lead_event("meeting.cancelled")
    if lead.state == LeadState.MEETING_BOOKED.value and can_transition(lead.state, LeadState.WARM):
        transition_lead(
            session,
            lead,
            LeadState.WARM,
            actor_type="system",
            actor_id=f"booking:{ev.provider}",
            reason=f"meeting cancelled via {ev.provider}",
            clock=clock,
        )
    _task(session, lead, f"They cancelled the meeting{when} ({ev.provider}). Decide the next step.", clock)
    return {"result": "cancelled", "lead_id": lead.id}
