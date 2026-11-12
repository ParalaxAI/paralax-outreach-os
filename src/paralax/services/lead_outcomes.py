"""Owner-recorded commercial outcomes for the Analyst funnel.

Bookings enter automatically from a calendar provider. What happened in the meeting, whether a proposal was
sent, and the commercial result are owner facts, so only an admin can record them through the dashboard.
Each fact is an append-only event and every state change still uses ``transition_lead``.
"""

from __future__ import annotations

from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event, transition_lead
from paralax.db.models import Event, Lead
from paralax.domain.lead_states import LeadState, can_transition

OUTCOMES: Final = {
    "meeting_attended": ("meeting.attended", "Meeting attended"),
    "meeting_no_show": ("meeting.no_show", "Meeting did not happen"),
    "proposal_sent": ("proposal.sent", "Proposal sent"),
    "deal_won": ("deal.won", "Deal won"),
    "deal_lost": ("deal.lost", "Deal lost"),
}
OUTCOME_STATES: Final = {
    "meeting_attended": frozenset({LeadState.MEETING_BOOKED, LeadState.PROPOSAL_SENT}),
    "meeting_no_show": frozenset({LeadState.MEETING_BOOKED}),
    "proposal_sent": frozenset({LeadState.MEETING_BOOKED}),
    "deal_won": frozenset({LeadState.PROPOSAL_SENT}),
    "deal_lost": frozenset(
        {LeadState.REPLIED, LeadState.WARM, LeadState.MEETING_BOOKED, LeadState.PROPOSAL_SENT}
    ),
}


def available_outcomes(session: Session, lead: Lead) -> list[tuple[str, str]]:
    """Actions that are valid for this lead now and have not already been recorded."""
    seen = set(
        session.scalars(
            select(Event.type).where(Event.entity_type == "lead", Event.entity_id == lead.id)
        )
    )
    state = LeadState(lead.state)
    return [
        (key, label)
        for key, (event_type, label) in OUTCOMES.items()
        if state in OUTCOME_STATES[key] and event_type not in seen
    ]


def record_outcome(
    session: Session,
    lead: Lead,
    outcome: str,
    *,
    user_id: str,
    note: str = "",
    clock: Clock,
) -> str:
    """Record one owner-observed outcome, updating lead state where that outcome has one."""
    if outcome not in OUTCOMES:
        raise ValueError("choose a recognised outcome")
    note = note.strip()
    if len(note) > 1000:
        raise ValueError("the note must be 1,000 characters or fewer")

    event_type, label = OUTCOMES[outcome]
    state = LeadState(lead.state)
    if state not in OUTCOME_STATES[outcome]:
        state_label = state.value.replace("_", " ")
        raise ValueError(f"{label.lower()} cannot be recorded while this lead is {state_label}")
    if event_type in set(
        session.scalars(select(Event.type).where(Event.entity_type == "lead", Event.entity_id == lead.id))
    ):
        raise ValueError(f"{label.lower()} has already been recorded for this lead")
    transitions = {
        "meeting_no_show": LeadState.WARM,
        "proposal_sent": LeadState.PROPOSAL_SENT,
        "deal_won": LeadState.WON,
        "deal_lost": LeadState.LOST,
    }
    to = transitions.get(outcome)
    if to is not None and lead.state != to.value:
        if not can_transition(lead.state, to):
            current = lead.state.replace("_", " ")
            raise ValueError(f"{label.lower()} cannot be recorded while this lead is {current}")
        transition_lead(
            session,
            lead,
            to,
            actor_type="user",
            actor_id=user_id,
            reason=f"owner recorded: {label.lower()}",
            clock=clock,
        )
    record_event(
        session,
        entity_type="lead",
        entity_id=lead.id,
        type=event_type,
        actor_type="user",
        actor_id=user_id,
        campaign_id=lead.campaign_id,
        payload={"outcome": outcome, "note": note} if note else {"outcome": outcome},
        clock=clock,
    )
    session.flush()
    return label
