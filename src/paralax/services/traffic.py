"""Which messages count on a dashboard (28 Nov 2026).

Every dashboard that counts replies or sends uses these, so the numbers agree:
- an **auto-reply** (out of office, a delayed-delivery notice) is not a reply: marked at intake
  (``gate_results["inbound"]["auto_reply"]``) or by the Conversation Manager (label ``auto_reply``);
- **test traffic** is not outreach: messages the testing-mode sandbox redirected to the owner
  (``sandbox.redirected``) and the owner's answers to them (``matched_by: sandbox_owner_reply``);
- an **opt-out** is a reply that asked to stop (``detector_opt_out``) or a one-click unsubscribe
  (``lead.unsubscribed``).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import Event, Message

SANDBOX_EVENT = "sandbox.redirected"
OWNER_REPLY = "sandbox_owner_reply"


def is_auto_reply(gate_results: dict[str, Any] | None) -> bool:
    g = gate_results or {}
    return bool((g.get("inbound") or {}).get("auto_reply")) or (
        (g.get("conversation_manager") or {}).get("label") == "auto_reply"
    )


def is_opt_out(gate_results: dict[str, Any] | None) -> bool:
    return bool(((gate_results or {}).get("inbound") or {}).get("detector_opt_out"))


def test_message_ids(db: Session) -> set[str]:
    """Ids of messages that were testing-mode traffic (sent to, or answered by, the owner)."""
    ids = set(
        db.scalars(select(Event.entity_id).where(Event.type == SANDBOX_EVENT, Event.entity_type == "message"))
    )
    for (payload,) in db.execute(select(Event.payload).where(Event.type == "message.received")):
        p = payload or {}
        if p.get("matched_by") == OWNER_REPLY and p.get("message_id"):
            ids.add(str(p["message_id"]))
    return ids


def real_replies(db: Session, lead_ids: Iterable[str]) -> list[Message]:
    """Inbound messages from these leads that are real replies: no auto-replies, no test traffic."""
    ids = list(lead_ids)
    if not ids:
        return []
    test_ids = test_message_ids(db)
    return [
        m
        for m in db.scalars(select(Message).where(Message.direction == "in", Message.lead_id.in_(ids)))
        if m.id not in test_ids and not is_auto_reply(m.gate_results)
    ]


def opted_out_leads(db: Session, lead_ids: Iterable[str]) -> set[str]:
    """Leads who asked to stop in a reply or pressed unsubscribe."""
    ids = set(lead_ids)
    if not ids:
        return set()
    test_ids = test_message_ids(db)
    out = {
        m.lead_id
        for m in db.scalars(select(Message).where(Message.direction == "in", Message.lead_id.in_(list(ids))))
        if m.id not in test_ids and is_opt_out(m.gate_results)
    }
    out |= {
        lid
        for lid in db.scalars(
            select(Event.entity_id).where(Event.type == "lead.unsubscribed", Event.entity_type == "lead")
        )
        if lid in ids
    }
    return out
