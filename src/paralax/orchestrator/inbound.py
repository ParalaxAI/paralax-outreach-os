"""Inbound messages on OUR threads. Opt-outs suppress the person everywhere; any reply locks the company.

Only messages already matched to one of our own leads reach this module (channel adapters filter by our
threads and contact points first; chats on a shared provider account are never adopted).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from paralax.core.clock import Clock
from paralax.db.events import record_event, transition_lead
from paralax.db.models import CampaignCompany, Company, Lead, Message
from paralax.domain.lead_states import LeadState, can_transition
from paralax.orchestrator.handlers import JobContext, handler
from paralax.orchestrator.queue import cancel_jobs


def _detect_opt_out(text: str, country: str | None) -> bool:
    from paralax.compliance.base import get_pack

    pack = get_pack(country or "") if country else None
    if pack is not None:
        return bool(pack.detect_opt_out(text))
    from paralax.compliance.uae import UAEPack  # conservative default detector (English + Arabic)

    return bool(UAEPack().detect_opt_out(text))


def process_inbound(
    session, *, lead: Lead, message: Message, clock: Clock, job_id: str | None = None
) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    cc = session.get_one(CampaignCompany, lead.campaign_company_id)
    company = session.get_one(Company, cc.company_id)

    if _detect_opt_out(message.body, company.country):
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
        return {"opt_out": True}

    # Any reply on any channel pauses everyone at this company until the Conversation Manager replans.
    if cc.company_lock_at is None:
        cc.company_lock_at = clock.now()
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
    return {"opt_out": False, "replied": True}


@handler("inbound.process")
def handle_inbound(ctx: JobContext, job) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    msg = ctx.session.get_one(Message, job.payload["message_id"])
    lead = ctx.session.get_one(Lead, msg.lead_id)
    return process_inbound(ctx.session, lead=lead, message=msg, clock=ctx.clock, job_id=job.id)


def latest_inbound(session, lead_id: str) -> Message | None:  # type: ignore[no-untyped-def]
    return session.scalars(
        select(Message)
        .where(Message.lead_id == lead_id, Message.direction == "in")
        .order_by(Message.received_at.desc())
    ).first()
