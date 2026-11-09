"""Append-only event log helper and the single write path for lead state changes."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from paralax.core.clock import Clock, SystemClock
from paralax.db.models import Event, Lead
from paralax.domain.lead_states import LeadState, check_transition


def record_event(
    session: Session,
    *,
    entity_type: str,
    entity_id: str,
    type: str,
    actor_type: str,
    actor_id: str = "",
    campaign_id: str | None = None,
    payload: dict[str, Any] | None = None,
    job_id: str | None = None,
    clock: Clock | None = None,
) -> Event:
    ev = Event(
        occurred_at=(clock or SystemClock()).now(),
        campaign_id=campaign_id,
        entity_type=entity_type,
        entity_id=entity_id,
        type=type,
        payload=payload or {},
        actor_type=actor_type,
        actor_id=actor_id,
        job_id=job_id,
    )
    session.add(ev)
    return ev


def transition_lead(
    session: Session,
    lead: Lead,
    to: LeadState | str,
    *,
    actor_type: str,
    actor_id: str = "",
    reason: str = "",
    admin: bool = False,
    job_id: str | None = None,
    clock: Clock | None = None,
) -> Event:
    """The ONLY way to change a lead's state. Raises IllegalTransition; always writes an event."""
    clock = clock or SystemClock()
    src = LeadState(lead.state)
    dst = check_transition(src, to, admin=admin)
    lead.state = dst.value
    lead.state_changed_at = clock.now()
    if dst == LeadState.CONTACTED:
        # PDPL record: sources, last contact and retention date as of the first contact (compliance pack)
        from paralax.compliance.lawful_basis import on_contacted

        on_contacted(session, lead, now=clock.now())
    return record_event(
        session,
        entity_type="lead",
        entity_id=lead.id,
        type="lead.state_changed",
        actor_type=actor_type,
        actor_id=actor_id,
        campaign_id=lead.campaign_id,
        payload={"from": src.value, "to": dst.value, "reason": reason},
        job_id=job_id,
        clock=clock,
    )
