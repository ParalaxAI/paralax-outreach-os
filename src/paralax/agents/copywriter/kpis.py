"""Copywriter KPIs (SOP §9): first-message reply rate per variant (measured per person, target 15%) and the
approval rate of its Gate 4 proposals."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import Decision, Lead, Message

SENT_STATUSES = ("sent", "delivered")
TARGET_FIRST_MESSAGE_REPLY_RATE = 0.15


def first_message_reply_rate(
    session: Session, *, campaign_id: str | None = None, since: datetime | None = None
) -> dict[str, dict[str, Any]]:
    """``variant_id -> {sent, replied, rate, meets_target}`` over each person's FIRST sent first-touch
    message. A reply is any inbound message from that lead after the first message was sent."""
    q = (
        select(Message, Lead.campaign_id)
        .join(Lead, Lead.id == Message.lead_id)
        .where(
            Message.direction == "out", Message.is_first_touch.is_(True), Message.status.in_(SENT_STATUSES)
        )
    )
    if campaign_id:
        q = q.where(Lead.campaign_id == campaign_id)
    first_by_lead: dict[str, Message] = {}
    for m, _cid in session.execute(q).all():
        if m.sent_at is None or (since is not None and m.sent_at < since):
            continue
        cur = first_by_lead.get(m.lead_id)
        if cur is None or m.sent_at < cur.sent_at:
            first_by_lead[m.lead_id] = m
    if not first_by_lead:
        return {}
    inbound: dict[str, list[datetime]] = defaultdict(list)
    for lead_id, at, created in session.execute(
        select(Message.lead_id, Message.received_at, Message.created_at).where(
            Message.direction == "in", Message.lead_id.in_(list(first_by_lead))
        )
    ).all():
        stamp = at or created
        if stamp is not None:
            inbound[lead_id].append(stamp)

    def _naive(d: datetime) -> datetime:
        return d.replace(tzinfo=None)

    stats: dict[str, dict[str, Any]] = {}
    for lead_id, m in first_by_lead.items():
        v = m.variant_id or "default"
        s = stats.setdefault(v, {"sent": 0, "replied": 0})
        s["sent"] += 1
        if any(_naive(t) >= _naive(m.sent_at) for t in inbound.get(lead_id, [])):
            s["replied"] += 1
    for s in stats.values():
        s["rate"] = s["replied"] / s["sent"] if s["sent"] else None
        s["meets_target"] = s["rate"] is not None and s["rate"] >= TARGET_FIRST_MESSAGE_REPLY_RATE
    return stats


def proposal_approval_rate(session: Session, *, campaign_id: str | None = None) -> dict[str, Any]:
    """Share of the Copywriter's decided proposals that a human approved (auto-rejected locked-key
    proposals count as rejected: they should never have been made)."""
    q = select(Decision.status).where(Decision.agent == "copywriter")
    if campaign_id:
        q = q.where(Decision.campaign_id == campaign_id)
    counts = {"pending": 0, "approved": 0, "rejected": 0}
    for (status,) in session.execute(q).all():
        counts[status] = counts.get(status, 0) + 1
    decided = counts["approved"] + counts["rejected"]
    return {
        "proposed": sum(counts.values()),
        **counts,
        "rate": counts["approved"] / decided if decided else None,
    }
