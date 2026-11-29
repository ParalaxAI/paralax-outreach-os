"""Store a drafted message: ``persist(session, result, *, campaign_id, clock) -> dict``.

Creates the ``Message`` (status ``draft``, ``variant_id``, ``playbook_version_id``, ``batch_id`` if given,
``is_first_touch`` for jab 1, ``sending_account_id=None``: the Channel Operator assigns the account) and its
``MessageClaim`` rows (a finding id, or an allow-list id for offer numbers). Idempotent per (lead, step,
channel): a second call updates the same draft in place (claims replaced, never duplicated); a message that
already left ``draft`` is never touched. Adds and flushes only; the caller commits.

A WhatsApp first message gets its personalised video ticked here (owner decision, 21 Nov 2026:
``services.message_video.auto_tick``); when the batch's last draft is in and videos are still to make, the
Copywriter's chat says how many.

``gate_results`` carries ``is_reply`` (read by the send gates for messages written after the person replied)
and a ``copywriter`` block (step, channel, LinkedIn kind, sender name) for the Channel Operator.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.base import AgentResult
from paralax.agents.copywriter.information import GATE_CHANNEL, STEPS
from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import Finding, Lead, Message, MessageClaim, NumberAllowlist


def _find_existing(session: Session, lead_id: str, step: str, channel: str) -> Message | None:
    rows = session.scalars(
        select(Message).where(
            Message.lead_id == lead_id,
            Message.direction == "out",
            Message.channel == GATE_CHANNEL.get(channel, channel),
        )
    ).all()
    for m in rows:
        meta = (m.gate_results or {}).get("copywriter") or {}
        if meta.get("step") == step and meta.get("channel") == channel:
            return m
    return None


def _last_draft_of_batch(session: Session, batch_id: str) -> bool:
    """No other Copywriter job for this batch is still open (the one being persisted is still running)."""
    from paralax.db.models import Job

    open_jobs = session.scalars(
        select(Job).where(Job.kind == "agent.copywriter", Job.status.in_(("queued", "running", "waiting")))
    )
    mine = [j for j in open_jobs if ((j.payload or {}).get("input") or {}).get("batch_id") == batch_id]
    return len(mine) <= 1


def _claim_rows(session: Session, message_id: str, claims: list[dict[str, Any]]) -> list[MessageClaim]:
    rows = []
    for c in claims:
        fid = c.get("finding_id")
        if fid and session.get(Finding, fid) is None:
            raise ValueError(f"claim cites unknown finding {fid}")
        aid = c.get("allowlist_id")
        if aid and session.get(NumberAllowlist, aid) is None:
            aid = None
        rows.append(
            MessageClaim(
                message_id=message_id,
                claim_text=str(c.get("claim_text") or ""),
                about=str(c.get("about") or "prospect"),
                finding_id=fid or None,
                allowlist_id=aid,
            )
        )
    return rows


def persist(
    session: Session, result: AgentResult | dict[str, Any], *, campaign_id: str, clock: Clock
) -> dict[str, Any]:
    output = result.output if isinstance(result, AgentResult) else dict(result)
    msg = output.get("message")
    decision = output.get("decision")
    if decision == "escalate" or not isinstance(msg, dict):
        return {
            "created": False,
            "updated": False,
            "message_id": None,
            "decision": decision,
            "reason": output.get("reason"),
        }
    lead_id = output.get("lead_id")
    step = str(output.get("step") or msg.get("step") or "")
    channel = str(output.get("channel") or msg.get("channel") or "")
    if not lead_id:
        raise ValueError("persist: the result has no lead_id (an eval or inline result cannot be stored)")
    lead = session.get(Lead, lead_id)
    if lead is None:
        raise ValueError(f"persist: unknown lead {lead_id}")
    if lead.campaign_id != campaign_id:
        raise ValueError(f"persist: lead {lead_id} is not in campaign {campaign_id}")
    if step not in STEPS or channel not in GATE_CHANNEL:
        raise ValueError(f"persist: bad step/channel {step!r}/{channel!r}")

    meta = {
        "step": step,
        "channel": channel,
        "linkedin_kind": "connection_note"
        if channel == "linkedin_note"
        else ("message" if channel == "linkedin_message" else None),
        "sender_name": msg.get("sender_name") or "",
        "decision": decision,
        "rule_ids": msg.get("rule_ids") or [],
        "hook_used": msg.get("hook_used"),
        "self_check": output.get("self_check") or {},
        # CW-061..CW-063: the wave, the role angle and why the message is (not) personal (sample details)
        "wave": msg.get("wave"),
        "angle_key": msg.get("angle_key"),
        "structure": msg.get("structure") or "sop",  # CW-066
        "lens": msg.get("lens"),  # CW-067
        "personalisation": msg.get("personalisation") or {},
        "quality": msg.get("quality") or {},
    }
    fields = {
        "sequence_step": STEPS.index(step),
        "subject": str(msg.get("subject") or "")[:300],
        "body": str(msg.get("body") or ""),
        "language": str(msg.get("language") or "en")[:8],
        "variant_id": str(msg.get("variant_id") or "")[:64],
        "playbook_version_id": output.get("playbook_version_id"),
        "batch_id": output.get("batch_id") or None,
        "is_first_touch": step == "jab1",
        # stored on the row so the send gates check the same kind at send time
        "linkedin_kind": meta["linkedin_kind"] or "",
        "applied_decision_ids": list(output.get("applied_decision_ids") or []),
    }

    existing = _find_existing(session, lead_id, step, channel)
    created = updated = False
    if existing is not None and existing.status != "draft":
        message = existing
    else:
        if existing is None:
            message = Message(
                lead_id=lead_id,
                channel=GATE_CHANNEL[channel],
                direction="out",
                sending_account_id=None,
                status="draft",
                **fields,
            )
            session.add(message)
            created = True
        else:
            message = existing
            for k, v in fields.items():
                setattr(message, k, v)
            for old in session.scalars(select(MessageClaim).where(MessageClaim.message_id == message.id)):
                session.delete(old)
            updated = True
        message.gate_results = {
            **(message.gate_results or {}),
            "is_reply": bool(output.get("is_reply_context")),
            "copywriter": meta,
        }
        session.flush()
        # the system chooses which personalised video fits the company's category; a WhatsApp first message
        # always carries it (owner, 21 Nov 2026: ticked here, made in the approval's "Make all videos")
        from paralax.services import message_video

        if not message_video.auto_tick(session, message, clock=clock):
            message_video.suggest(session, message)
        for row in _claim_rows(session, message.id, list(msg.get("claims") or [])):
            session.add(row)
        session.flush()
        record_event(
            session,
            entity_type="message",
            entity_id=message.id,
            type="copywriter.message_drafted" if created else "copywriter.message_redrafted",
            actor_type="agent",
            actor_id="copywriter",
            campaign_id=campaign_id,
            payload={"lead_id": lead_id, "step": step, "channel": channel, "decision": decision},
            clock=clock,
        )
        personal = meta["personalisation"]
        if personal.get("level") == "company" and personal.get("reason_code") not in (None, "company_inbox"):
            # CW-063: the event log records why this message is not personal
            record_event(
                session,
                entity_type="message",
                entity_id=message.id,
                type="copywriter.personal_line_fallback",
                actor_type="agent",
                actor_id="copywriter",
                campaign_id=campaign_id,
                payload={
                    "lead_id": lead_id,
                    "wave": meta["wave"],
                    "angle_key": meta["angle_key"],
                    "reason_code": personal.get("reason_code"),
                    "reason": personal.get("reason"),
                },
                clock=clock,
            )
        if message.video_enabled and message.batch_id and _last_draft_of_batch(session, message.batch_id):
            # the batch's drafts are all in: tell the owner how many videos are still to make
            message_video.nudge_missing(session, message.batch_id, campaign_id=campaign_id, clock=clock)
    claim_ids = list(
        session.scalars(select(MessageClaim.id).where(MessageClaim.message_id == message.id)).all()
    )
    return {
        "created": created,
        "updated": updated,
        "message_id": message.id,
        "status": message.status,
        "lead_id": lead_id,
        "step": step,
        "channel": channel,
        "linkedin_kind": meta["linkedin_kind"],
        "claim_ids": claim_ids,
        "decision": decision,
    }
