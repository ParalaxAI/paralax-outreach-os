"""Inbound messages on OUR threads. The immediate safety actions happen here, in code, before any model runs;
then every new inbound message gets one Conversation Manager job (``agent.conversation_manager``).

At intake (nothing here waits on the LLM):
- opt-out detector fires → the person is suppressed on every channel, the lead goes to Do-not-contact, the
  person's pending jobs are cancelled (CM-004, CM-011). It is a human reply, so the company is locked too;
- an automatic message (email ``Auto-Submitted``/autoresponder headers, or on chat channels the two signals of
  CM-009: within seconds of our message AND generic boilerplate) is NOT a reply: no company lock, no Replied
  (CM-007, CM-008). The Conversation Manager schedules the resume;
- any other reply → the company is locked (everyone else there paused, CM-014) and the lead moves to Replied.

The verdicts are stored on the message (``gate_results["inbound"]``) so the Conversation Manager reads the
same facts (the detector floor, CM-004: the classifier can add an opt-out, never clear this one). The job is
idempotent per message (``agent.conversation_manager:<message id>``).

Only messages already matched to one of our own leads reach this module (channel adapters filter by our
threads and contact points first; chats on a shared provider account are never adopted).
"""

from __future__ import annotations

import logging
import re
from datetime import UTC
from typing import Any

from sqlalchemy import select

from paralax.core.clock import Clock
from paralax.db.events import record_event, transition_lead
from paralax.db.models import CampaignCompany, Company, Lead, Message
from paralax.domain.lead_states import LeadState, can_transition
from paralax.orchestrator.handlers import JobContext, handler
from paralax.orchestrator.queue import cancel_jobs, enqueue

log = logging.getLogger(__name__)

CM_AGENT = "conversation_manager"
CHAT_CHANNELS = ("whatsapp", "linkedin")
AUTO_REPLY_MAX_SECONDS = (
    10  # CM-009 (conversation_manager defaults: auto_reply.whatsapp_max_seconds_after_our_message)
)


def _detect_opt_out(text: str, country: str | None) -> bool:
    from paralax.compliance.base import get_pack

    pack = get_pack(country or "") if country else None
    if pack is not None:
        return bool(pack.detect_opt_out(text))
    from paralax.compliance.uae import UAEPack  # conservative default detector (English + Arabic)

    return bool(UAEPack().detect_opt_out(text))


_REPLY_PREFIX = re.compile(r"^\s*(?:re|fw|fwd|aw|sv|antw|tr)\s*:", re.IGNORECASE)


def _subject_opt_out(message: Message, country: str | None) -> bool:
    """An email whose SUBJECT is the opt-out: the List-Unsubscribe mailto sends subject "unsubscribe" with an
    empty or automatic body (Gmail: "This message was automatically generated"). Only a subject that is not
    a reply ("Re: ...") is read, so a reply to our own subject line is never mistaken for one."""
    if message.channel != "email":
        return False
    subject = (message.subject or "").strip()
    if not subject or _REPLY_PREFIX.match(subject):
        return False
    return _detect_opt_out(subject, country)


def _aware(dt: Any) -> Any:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=UTC)


def _seconds_after_our_last(session: Any, lead: Lead, message: Message) -> float | None:
    arrived = _aware(message.received_at or message.created_at)
    if arrived is None:
        return None
    last = session.scalars(
        select(Message)
        .where(
            Message.lead_id == lead.id,
            Message.direction == "out",
            Message.channel == message.channel,
            Message.sent_at.is_not(None),
        )
        .order_by(Message.sent_at.desc())
    ).first()
    if last is None:
        return None
    return (arrived - _aware(last.sent_at)).total_seconds()


def detect_auto_reply(
    session: Any, lead: Lead, message: Message, *, auto_submitted: bool = False
) -> tuple[bool, list[str]]:
    """Deterministic auto-reply verdict at intake (the classifier may still find one later; see CM-009)."""
    from paralax.agents.conversation_manager import signals

    if auto_submitted:
        return True, ["auto-submitted (headers)"]
    intake = (message.gate_results or {}).get("inbound") or {}
    if message.channel == "email":
        return signals.email_auto_reply(intake.get("headers") or {}, message.body or "")
    if message.channel in CHAT_CHANNELS:
        return signals.whatsapp_auto_reply(
            message.body or "",
            _seconds_after_our_last(session, lead, message),
            max_seconds=AUTO_REPLY_MAX_SECONDS,
        )
    return False, []


def _lock_company(
    session: Any,
    cc: CampaignCompany,
    company: Company,
    lead: Lead,
    message: Message,
    clock: Clock,
    job_id: str | None,
) -> None:
    # Any reply on any channel pauses everyone at this company until the Conversation Manager replans.
    # Shared identity: a reply in one campaign also suppresses prospecting in the others.
    changed = False
    for related in session.scalars(
        select(CampaignCompany).where(
            CampaignCompany.company_id == company.id,
        )
    ):
        if related.company_lock_at is None:
            related.company_lock_at = clock.now()
            changed = True
    if not changed:
        return
    record_event(
        session,
        entity_type="campaign_company",
        entity_id=cc.id,
        type="company.locked_by_reply",
        actor_type="system",
        actor_id="inbound",
        campaign_id=lead.campaign_id,
        payload={"lead_id": lead.id, "message_id": message.id},
        job_id=job_id,
        clock=clock,
    )
    cancel_jobs(session, company_id=company.id, kinds=["message.send", "sequence.next"])


def _enqueue_conversation_manager(
    session: Any, lead: Lead, company: Company, message: Message, clock: Clock, job_id: str | None
) -> Any:
    return enqueue(
        session,
        kind=f"agent.{CM_AGENT}",
        payload={"input": {"message_id": message.id}},
        idempotency_key=f"agent.{CM_AGENT}:{message.id}",
        campaign_id=lead.campaign_id,
        lead_id=lead.id,
        company_id=company.id,
        parent_job_id=job_id,
        priority=50,  # replies first (CM-033: as fast as possible)
        clock=clock,
    )


def process_inbound(
    session,
    *,
    lead: Lead,
    message: Message,
    clock: Clock,
    job_id: str | None = None,
    auto_submitted: bool = False,
) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    cc = session.get_one(CampaignCompany, lead.campaign_company_id)
    company = session.get_one(Company, cc.company_id)
    intake = dict((message.gate_results or {}).get("inbound") or {})

    opt_out = _detect_opt_out(message.body, company.country) or _subject_opt_out(message, company.country)
    auto, auto_why = (
        (False, []) if opt_out else detect_auto_reply(session, lead, message, auto_submitted=auto_submitted)
    )
    intake.update({"detector_opt_out": opt_out, "auto_reply": auto, "auto_reply_reasons": auto_why})
    message.gate_results = {**(message.gate_results or {}), "inbound": intake}

    if opt_out:
        from paralax.domain.suppression import suppress_person_everywhere

        suppress_person_everywhere(
            session,
            lead.person_id,
            reason="opt_out",
            source=f"inbound:{message.id}",
            created_by="system",
            clock=clock,
        )
        if can_transition(lead.state, LeadState.DO_NOT_CONTACT):
            transition_lead(
                session,
                lead,
                LeadState.DO_NOT_CONTACT,
                actor_type="system",
                actor_id="inbound",
                reason="asked to stop",
                job_id=job_id,
                clock=clock,
            )
        cancel_jobs(session, lead_id=lead.id)
        _lock_company(session, cc, company, lead, message, clock, job_id)  # a human reply (CM-014)
        _enqueue_conversation_manager(session, lead, company, message, clock, job_id)
        return {"opt_out": True}

    if auto:
        # Not a person: no company lock, no Replied, not a reply for the KPI (CM-007, CM-008).
        record_event(
            session,
            entity_type="lead",
            entity_id=lead.id,
            type="message.auto_reply",
            actor_type="system",
            actor_id="inbound",
            campaign_id=lead.campaign_id,
            payload={"message_id": message.id, "reasons": auto_why},
            job_id=job_id,
            clock=clock,
        )
        _enqueue_conversation_manager(session, lead, company, message, clock, job_id)
        return {"opt_out": False, "replied": False, "auto_reply": True}

    _lock_company(session, cc, company, lead, message, clock, job_id)
    if can_transition(lead.state, LeadState.REPLIED):
        transition_lead(
            session,
            lead,
            LeadState.REPLIED,
            actor_type="system",
            actor_id="inbound",
            reason="inbound reply",
            job_id=job_id,
            clock=clock,
        )
    _enqueue_conversation_manager(session, lead, company, message, clock, job_id)
    return {"opt_out": False, "replied": True}


@handler("inbound.process")
def handle_inbound(ctx: JobContext, job) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    msg = ctx.session.get_one(Message, job.payload["message_id"])
    lead = ctx.session.get_one(Lead, msg.lead_id)
    return process_inbound(
        ctx.session,
        lead=lead,
        message=msg,
        clock=ctx.clock,
        job_id=job.id,
        auto_submitted=bool((job.payload or {}).get("auto_submitted")),
    )


def latest_inbound(session, lead_id: str) -> Message | None:  # type: ignore[no-untyped-def]
    return session.scalars(
        select(Message)
        .where(Message.lead_id == lead_id, Message.direction == "in")
        .order_by(Message.received_at.desc())
    ).first()


def _register_conversation_manager() -> None:
    """The worker loads this module; registering the agent here gives ``agent.conversation_manager`` jobs a
    handler (and its after-run hook) wherever inbound messages are processed."""
    try:
        import paralax.agents.conversation_manager.agent  # noqa: F401
    except Exception:  # noqa: BLE001 - a broken agent module must not stop intake (the safety actions above)
        log.exception("could not register the conversation manager agent")


_register_conversation_manager()
