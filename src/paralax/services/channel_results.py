"""Read-only: what the campaign's real sends have produced so far, per channel, set against the forecast.

The Channel Strategist's forecast and checkpoint were written for the test set; nothing in the live system
ever fed them real numbers. This counts, per channel, the people actually contacted, the people who replied
and the meetings booked, then reads them against the forecast's reply-rate range (``engine.early_read``), with
an honest label while the sample is small.

Test-mode sends are NOT counted: while the go-live hold is on, every WhatsApp message is redirected to the
owner's own phone (``orchestrator.sandbox``), and a reply from the owner is not a prospect replying."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.channel_strategist.engine import early_read
from paralax.agents.channel_strategist.kpis import meetings_by_channel
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.db.models import Event, Lead, Message

SENT = ("sent", "delivered")
CHANNELS = ("whatsapp", "email", "linkedin")


def channel_results(session: Session, campaign_id: str) -> dict[str, Any]:
    kb = KnowledgeBase.load("channel_strategist")
    d = EffectiveDefaults(agent="channel_strategist", base=dict(kb.defaults))
    lead_ids = list(session.scalars(select(Lead.id).where(Lead.campaign_id == campaign_id)))
    out_msgs = (
        list(
            session.scalars(
                select(Message).where(
                    Message.lead_id.in_(lead_ids), Message.direction == "out", Message.status.in_(SENT)
                )
            )
        )
        if lead_ids
        else []
    )
    test_ids = set(
        session.scalars(
            select(Event.entity_id).where(Event.type == "sandbox.redirected", Event.entity_type == "message")
        )
    )
    contacted: dict[str, set[str]] = {}
    test_sends: dict[str, int] = {}
    for m in out_msgs:
        if m.id in test_ids:
            test_sends[m.channel] = test_sends.get(m.channel, 0) + 1
            continue
        contacted.setdefault(m.channel, set()).add(m.lead_id)
    replied: dict[str, set[str]] = {}
    if lead_ids:
        from paralax.services.traffic import real_replies

        for m in real_replies(session, lead_ids):  # no auto-replies, no owner answers to test messages
            if m.lead_id in contacted.get(m.channel, set()):
                replied.setdefault(m.channel, set()).add(m.lead_id)
    meetings = meetings_by_channel(session, campaign_id)
    channels: dict[str, Any] = {}
    for ch in CHANNELS:
        people, answered = len(contacted.get(ch, ())), len(replied.get(ch, ()))
        rng = d.get(f"forecast.priors.{ch}.reply_rate")
        read = early_read(ch, people, answered, rng, d=d) if isinstance(rng, dict) else None
        if not people and not test_sends.get(ch) and not meetings.get(ch):
            continue
        channels[ch] = {
            "people_contacted": people,
            "replied": answered,
            "meetings": int(meetings.get(ch, 0)),
            "test_sends_not_counted": test_sends.get(ch, 0),
            "read": read,
        }
    return {"campaign_id": campaign_id, "channels": channels}
