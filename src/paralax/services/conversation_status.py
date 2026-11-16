"""Read-only: how the Conversation Manager is doing on a campaign.

Counts replies by label, how fast they were answered (median working minutes, target under 15), why replies
were handed to a person and how many handovers are still open, how many people have asked not to be contacted,
and the numbers a reply gave us that were kept for the Contact Finder. It changes nothing."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.agents.conversation_manager.kpis import live_kpis
from paralax.db.models import Event, HumanTask, Lead


def conversation_status(session: Session, campaign_id: str) -> dict[str, Any]:
    events = list(
        session.scalars(
            select(Event).where(Event.campaign_id == campaign_id, Event.type == "conversation.classified")
        )
    )
    kpis = live_kpis(events)
    open_tasks = int(
        session.scalar(
            select(func.count(HumanTask.id)).where(
                HumanTask.campaign_id == campaign_id,
                HumanTask.status == "open",
                HumanTask.kind == "escalation_reply",
            )
        )
        or 0
    )
    do_not_contact = int(
        session.scalar(
            select(func.count(Lead.id)).where(Lead.campaign_id == campaign_id, Lead.state == "do_not_contact")
        )
        or 0
    )
    numbers = int(
        session.scalar(
            select(func.count(Event.id)).where(
                Event.campaign_id == campaign_id, Event.type == "conversation.reply_number_captured"
            )
        )
        or 0
    )
    median = kpis["median_response_working_minutes"]
    return {
        **kpis,
        "handovers_open": open_tasks,
        "asked_not_to_be_contacted": do_not_contact,
        "reply_numbers_kept": numbers,
        "response_target_met": None if median is None else median < 15,
    }
