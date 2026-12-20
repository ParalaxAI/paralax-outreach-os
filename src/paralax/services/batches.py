"""Gate 3 (human): approve a sample of messages from each batch before the batch is released.

A batch is one channel + one send day for a campaign. The sample is 10% of the batch (at least 5, at most
25; the whole batch if smaller), spread across waves and variants. The approval snapshot hashes the
sampled messages' subject and body; editing any of them after the request makes the approval stale.
Approved → batch `released` (Gate 1 checks it at send time) and jobs waiting for this approval resume. On a
paced channel (WhatsApp, ``send_planner.PLANNED_CHANNELS``) the batch's send jobs are NOT released at once:
they are handed to the send planner, which queues them across the day (headroom, warm-up cap, allowed hours,
random gaps). Every message still goes through ``message.send`` and all the gates.
Rejected / changes requested → batch `returned` to the Copywriter.
"""

from __future__ import annotations

import math
import random
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.core.ids import new_id
from paralax.db.events import record_event
from paralax.db.models import Approval, Lead, Message, MessageBatch, User
from paralax.services.campaigns import (
    canonical_json,
    register_approval_effect,
    register_subject_hasher,
    sha256_hex,
)

SAMPLE_SHARE = 0.10  # default (Gate 4 may change it)
SAMPLE_MIN = 5
SAMPLE_MAX = 25


def sample_size(n: int, share: float = SAMPLE_SHARE, lo: int = SAMPLE_MIN, hi: int = SAMPLE_MAX) -> int:
    if n <= lo:
        return n
    return max(lo, min(hi, math.ceil(n * share), n))


def choose_sample(session: Session, messages: list[Message], k: int, seed: str) -> list[Message]:
    """Stratified by wave and variant: round-robin across strata, random within each (seeded, repeatable)."""
    rng = random.Random(seed)  # noqa: S311  (sampling, not security)
    strata: dict[tuple[int, str], list[Message]] = {}
    for m in messages:
        lead = session.get_one(Lead, m.lead_id)
        strata.setdefault((lead.wave, m.variant_id), []).append(m)
    for group in strata.values():
        rng.shuffle(group)
    picked: list[Message] = []
    keys = sorted(strata)
    while len(picked) < k and any(strata[key] for key in keys):
        for key in keys:
            if strata[key] and len(picked) < k:
                picked.append(strata[key].pop())
    return picked


def _snapshot(session: Session, message_ids: list[str]) -> dict[str, Any]:
    rows = []
    for m in session.scalars(select(Message).where(Message.id.in_(message_ids)).order_by(Message.id)):
        rows.append(
            {
                "message_id": m.id,
                "lead_id": m.lead_id,
                "channel": m.channel,
                "subject": m.subject,
                "body": m.body,
            }
        )
    return {"messages": rows}


def _subject_hash(session: Session, approval_id: str) -> str | None:
    approval = session.get(Approval, approval_id)
    if approval is None:
        return None
    ids = [r["message_id"] for r in (approval.snapshot or {}).get("messages", [])]
    return sha256_hex(canonical_json(_snapshot(session, ids)))


register_subject_hasher("message_sample", _subject_hash)


def request_sample_approval(
    session: Session,
    batch: MessageBatch,
    *,
    requested_by: str,
    clock: Clock,
    required_message_ids: list[str] | None = None,
) -> Approval:
    messages = list(session.scalars(select(Message).where(Message.batch_id == batch.id).order_by(Message.id)))
    if not messages:
        raise ValueError("batch has no messages")
    sample = choose_sample(session, messages, sample_size(len(messages)), seed=batch.id)
    required = set(required_message_ids or [])
    if not required <= {m.id for m in messages}:
        raise ValueError("Required review message is outside this batch")
    sample = list({m.id: m for m in [*sample, *(m for m in messages if m.id in required)]}.values())
    snap = _snapshot(session, [m.id for m in sample])
    snap["batch_size"] = len(messages)
    hashed = {"messages": snap["messages"]}
    approval_id = new_id()
    approval = Approval(
        id=approval_id,
        kind="message_sample",
        campaign_id=batch.campaign_id,
        subject_type="message_sample",
        subject_id=approval_id,
        snapshot=snap,
        snapshot_hash=sha256_hex(canonical_json(hashed)),
        requested_by=requested_by,
    )
    session.add(approval)
    for m in sample:
        m.status = "in_sample"
    batch.status = "sample_pending"
    batch.sample_approval_id = approval.id
    session.flush()
    record_event(
        session,
        entity_type="message_batch",
        entity_id=batch.id,
        type="approval.requested",
        actor_type="agent",
        actor_id=requested_by,
        campaign_id=batch.campaign_id,
        payload={"kind": "message_sample", "batch_size": len(messages), "sample": len(sample)},
        clock=clock,
    )
    return approval


def _on_decided(session: Session, approval: Approval, decision: str, user: User, clock: Clock) -> None:
    batch = session.scalars(
        select(MessageBatch).where(MessageBatch.sample_approval_id == approval.id).with_for_update()
    ).first()
    if batch is None:
        return
    messages = session.scalars(select(Message).where(Message.batch_id == batch.id))
    to_planner = 0
    if decision == "approved":
        batch.status = "released"
        for m in messages:
            if m.status in ("draft", "checked", "in_sample"):
                m.status = "approved"
        from paralax.orchestrator.queue import resume_waiting
        from paralax.orchestrator.send_planner import PLANNED_CHANNELS, park_for_planner

        to_planner = park_for_planner(session, approval.id, batch) if batch.channel in PLANNED_CHANNELS else 0
        resumed = resume_waiting(session, f"approval:{approval.id}", clock)
        kind = "batch.released"
    else:
        batch.status = "returned"
        for m in messages:
            if m.status in ("draft", "checked", "in_sample"):
                m.status = "draft"
        resumed = 0
        kind = "batch.returned"
    record_event(
        session,
        entity_type="message_batch",
        entity_id=batch.id,
        type=kind,
        actor_type="user",
        actor_id=user.id,
        campaign_id=batch.campaign_id,
        payload={
            "approval_id": approval.id,
            "jobs_resumed": resumed,
            "notes": approval.notes,
            **({"handed_to_send_planner": to_planner} if to_planner else {}),
        },
        clock=clock,
    )


register_approval_effect("message_sample", _on_decided)
