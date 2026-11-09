"""Gate 5, target verification: the recipient is this lead's VERIFIED contact for this person and company,
on this channel, and any thread / platform chat reference is ours and this lead's. Fails closed."""

from __future__ import annotations

from sqlalchemy import select

from paralax.db.models import ForeignThread, Thread
from paralax.orchestrator.gates.base import GateBlock, SendContext, blocks

NAME = "target"

PLATFORM_CHANNELS = frozenset({"whatsapp", "linkedin"})


def _is_foreign(ctx: SendContext, channel: str, provider_thread_id: str) -> bool:
    if ctx.session is None:
        return True
    return (
        ctx.session.scalar(
            select(ForeignThread.id).where(
                ForeignThread.channel == channel, ForeignThread.provider_thread_id == provider_thread_id
            )
        )
        is not None
    )


def check(ctx: SendContext) -> list[GateBlock]:
    r: list[str] = []
    msg, lead, person, co, cp = ctx.message, ctx.lead, ctx.person, ctx.company, ctx.contact_point
    if (msg.direction or "out") != "out":
        r.append("target:not_outbound")
    if lead is None or person is None or co is None:
        return blocks(NAME, [*r, "target:lead_person_or_company_missing"])
    if lead.person_id != person.id:
        r.append("target:lead_person_mismatch")
    if person.company_id is not None and person.company_id != co.id:
        r.append("target:person_other_company")

    if cp is None:
        r.append("target:contact_point_missing")
    else:
        if cp.person_id is not None:
            if cp.person_id != person.id:
                r.append("target:contact_point_other_person")
        elif not (person.is_company_contact and cp.company_id == co.id):
            r.append("target:contact_point_not_owned")
        if cp.company_id is not None and cp.company_id != co.id:
            r.append("target:contact_point_other_company")
        if cp.verification != "verified":
            r.append(f"target:contact_point_{cp.verification or 'unverified'}")
        if cp.erased_at is not None:
            r.append("target:contact_point_erased")
        # Decision D3: every contact records where it came from and when; unknown provenance is never used.
        if not (cp.source or "").strip() or getattr(cp, "collected_at", None) is None:
            r.append("target:contact_point_no_source")
        if not (cp.value_normalized or "").strip():
            r.append("target:contact_point_empty")
        if cp.channel != msg.channel:
            r.append("target:contact_point_channel_mismatch")

    # thread references
    if msg.thread_id:
        th = ctx.thread
        if th is None:
            r.append("target:thread_missing")
        else:
            if th.lead_id != lead.id:
                r.append("target:thread_other_lead")
            if th.channel != msg.channel:
                r.append("target:thread_channel_mismatch")
            if (
                th.sending_account_id
                and msg.sending_account_id
                and th.sending_account_id != msg.sending_account_id
            ):
                r.append("target:thread_account_mismatch")
            if (
                msg.channel in PLATFORM_CHANNELS
                and th.provider_thread_id
                and _is_foreign(ctx, msg.channel, th.provider_thread_id)
            ):
                r.append("target:foreign_thread")
            if ctx.provider_thread_id and ctx.provider_thread_id != th.provider_thread_id:
                r.append("target:provider_thread_mismatch")
    elif msg.channel in PLATFORM_CHANNELS and cp is not None:
        # starting a NEW chat: if the recipient already has a pre-existing (e.g. DubiCars) chat on this
        # provider account, the platform would put our message inside it. Fail closed.
        if ctx.session is None:
            r.append("target:foreign_chat_unchecked")
        else:
            vals = [v for v in (cp.value_normalized, getattr(cp, "provider_ref", "") or "") if v]
            q = select(ForeignThread.id).where(
                ForeignThread.channel == msg.channel, ForeignThread.attendee_value.in_(vals)
            )
            ref = getattr(ctx.sending_account, "provider_account_ref", "") or ""
            if ref:
                q = q.where(ForeignThread.provider_account_ref.in_((ref, "")))
            if vals and ctx.session.scalar(q.limit(1)) is not None:
                r.append("target:recipient_has_foreign_chat")
    if not msg.thread_id and ctx.provider_thread_id:
        # sending into an existing platform chat that is not linked to this message: it must be OURS
        if ctx.session is None:
            r.append("target:provider_thread_not_ours")
        else:
            th = ctx.session.scalar(
                select(Thread).where(
                    Thread.channel == msg.channel, Thread.provider_thread_id == ctx.provider_thread_id
                )
            )
            if th is None or th.lead_id != lead.id:
                r.append("target:provider_thread_not_ours")
            if _is_foreign(ctx, msg.channel, ctx.provider_thread_id):
                r.append("target:foreign_thread")
    return blocks(NAME, r)
