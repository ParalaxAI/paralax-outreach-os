"""The one send path: gates → outbox → provider → lead state. Every outbound message goes through here.

Order matters:
1. All gates run and their result is committed (blocks are recorded as events).
2. If allowed, the outbox writes the intent, then calls the provider. Inside the provider call the
   do-not-contact and kill-switch checks run once more, immediately before the network call.
3. Only after a confirmed send does the lead move (New/Cold → Contacted).
A send that is blocked only by the country's allowed hours is rescheduled to the next allowed time.

Dispatch is by ``Message.channel``: email below; WhatsApp and LinkedIn in ``orchestrator.chat_sends`` (same
gates, same outbox, same lead movement).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from paralax.adapters.capabilities.email_sender import EmailSender, OutboundEmail
from paralax.core.clock import Clock
from paralax.db.events import record_event, transition_lead
from paralax.db.models import Campaign, CampaignCompany, Company, ContactPoint, Lead, Message, SendingAccount
from paralax.domain.lead_states import LeadState
from paralax.orchestrator import sandbox
from paralax.orchestrator.chat_sends import (
    CHAT_CHANNELS,
    after_confirmed_send,
    attach_thread,
    chat_sender_for,
)
from paralax.orchestrator.chat_sends import execute as execute_chat
from paralax.orchestrator.chat_sends import prepare as prepare_chat
from paralax.orchestrator.errors import ChannelProblem, Permanent
from paralax.orchestrator.handlers import JobContext, handler
from paralax.orchestrator.outbox import send_via_outbox
from paralax.orchestrator.queue import enqueue
from paralax.services.unsubscribe import unsubscribe_url

log = logging.getLogger(__name__)

HOURS_REASON_PREFIX = "compliance:outside_allowed_hours"
_SENDERS: dict[str, EmailSender] = {}


def register_sender(provider: str, sender: EmailSender) -> None:
    """Bind a provider name (SendingAccount.provider) to a sender implementation."""
    _SENDERS[provider] = sender


def _sender_for(account: SendingAccount) -> EmailSender:
    if account.provider in _SENDERS:
        return _SENDERS[account.provider]
    if account.provider == "fake":
        from paralax.adapters.impl.email_fake import FakeEmailSender

        return FakeEmailSender()
    raise Permanent(f"no sender registered for provider {account.provider!r}")


def _next_allowed(
    pack: Any, start: datetime, *, is_reply: bool = False, channel: str = "", hours: Any = None
) -> datetime | None:
    """The next time the gate's hours allow this send. ``hours``: the campaign's own days and hours for
    ``channel`` (``services.campaign_limits``, set by the owner), which replace the pack's, held inside the
    legal floor (08:00-21:00 Dubai) by the pack; None = the pack's own hours, as before."""
    t = start
    # the gate's own rule (with the Friday cut-off) when the pack has one
    check = getattr(pack, "send_allowed_now", None) or pack.allowed_now
    for _ in range(4 * 24 * 8):  # look ahead up to 8 days in 15-minute steps
        t = t + timedelta(minutes=15)
        try:
            if hours is not None:
                ok = check(t, is_reply=is_reply, channel=channel, hours=hours)
            else:
                ok = check(t, is_reply=is_reply)
        except TypeError:  # a pack without a reply window
            ok = check(t)
        if ok:
            return t
    return None


def _campaign_hours(campaign: Campaign | None, channel: str) -> Any:
    """The campaign's own days and hours for ``channel`` when it sets them (owner, 12 Dec 2026), so a message
    held for hours is retried when the gate will allow it; None = the pack's hours."""
    from paralax.services.campaign_limits import campaign_limits, campaign_sets

    if not campaign_sets(campaign, f"hours.{channel}"):
        return None
    return campaign_limits(campaign).hours.get(channel)


def run_gates_committed(
    factory: sessionmaker[Session], message_id: str, clock: Clock
) -> tuple[bool, list[dict[str, str]]]:
    from paralax.orchestrator.gates.runner import run_send_gates

    with factory() as s:
        msg = s.get_one(Message, message_id)
        report = run_send_gates(s, msg, clock=clock)
        blocks = [{"gate": b.gate, "reason": b.reason} for b in report.blocks]
        s.commit()
        return report.allowed, blocks


def _last_second_recheck(factory: sessionmaker[Session], message_id: str, clock: Clock) -> None:
    """Re-run the gates immediately before the provider call (suppression / kill switch may have changed)."""
    allowed, blocks = run_gates_committed(factory, message_id, clock)
    if not allowed:
        raise Permanent(f"blocked at last-second recheck: {blocks}")


NO_CAPACITY_RETRY = timedelta(minutes=30)


def _pacing_hold(
    factory: sessionmaker[Session], message_id: str, payload: dict[str, Any], clock: Clock
) -> Any:
    from paralax.orchestrator.send_planner import before_send

    with factory() as s:
        msg = s.get_one(Message, message_id)
        hold = before_send(s, msg, payload, clock.now())
        s.commit()
        return hold


def _note_chat_failure(
    factory: sessionmaker[Session], message_id: str, exc: BaseException, clock: Clock
) -> None:
    """A WhatsApp provider failure that means blocked / restricted / undeliverable feeds account health
    (``account_health.record_account_signal``). Never masks the original error."""
    from paralax.orchestrator.send_planner import record_send_failure

    try:
        with factory() as s:
            msg = s.get_one(Message, message_id)
            if msg.sending_account_id:
                account = s.get_one(SendingAccount, msg.sending_account_id)
                record_send_failure(s, account, msg, exc, clock=clock)
                s.commit()
    except Exception:  # noqa: BLE001 - recording the signal must not change the send outcome
        log.exception("could not record the send failure signal for message %s", message_id)


def _stop_send_only(
    factory: sessionmaker[Session], message_id: str, exc: BaseException, clock: Clock
) -> None:
    """A LinkedIn warning on a send-only campaign's request stops the campaign too (owner, 10 Dec 2026)."""
    from paralax.db.models import Campaign
    from paralax.domain.send_only import is_send_only
    from paralax.orchestrator.send_only import stop_for_channel_problem

    try:
        with factory() as s:
            msg = s.get(Message, message_id)
            lead = s.get(Lead, msg.lead_id) if msg is not None else None
            campaign = s.get(Campaign, lead.campaign_id) if lead is not None else None
            if msg is None or msg.channel != "linkedin" or not is_send_only(campaign):
                return
    except Exception:  # noqa: BLE001 - never masks the original error
        log.exception("could not check the campaign of message %s", message_id)
        return
    stop_for_channel_problem(factory, message_id, exc, clock, during="connection request")


def _attach_chat_thread(s: Session, msg: Message) -> bool:
    """Chat channels: link our existing thread with this lead (before the gates, so gate 5 checks it)."""
    if msg.channel not in CHAT_CHANNELS:
        return False
    before = msg.thread_id
    attach_thread(s, msg)
    return msg.thread_id != before


def _unusable_reason(account: SendingAccount | None, now: datetime | None = None) -> str:
    """Why an account can't send right now ("" = it can). Same conditions as the pool and the health gate."""
    from paralax.orchestrator.pools import USABLE

    if account is None:
        return "missing"
    if account.status not in USABLE:
        return f"status_{account.status}"
    if now is not None and account.rested_until is not None and account.rested_until > now:
        return "resting"
    if (account.subscription_status or "") != "active":
        return f"subscription_{account.subscription_status or 'unknown'}"
    return ""


def _first_touch_on_unusable_account(msg: Message, account: SendingAccount | None, now: datetime) -> bool:
    """A first message that has not started a chat yet, pinned to an account that can't send."""
    return (
        bool(msg.is_first_touch)
        and not msg.thread_id
        and msg.status not in ("sent", "delivered", "sending")
        and bool(_unusable_reason(account, now))
    )


def _campaign_email_cap(factory: sessionmaker[Session], message_id: str, clock: Clock) -> datetime | None:
    """When the message's campaign has sent today's emails ("Emails a week" / 7), the time to try again
    (tomorrow 09:00 in the campaign's time zone); None = it may go now. Only first messages and follow-ups
    count against it: a lead who wrote to us gets the reply without waiting."""
    from zoneinfo import ZoneInfo

    from paralax.db.models import Campaign
    from paralax.orchestrator.pools import campaign_email_room, campaign_share_reached

    with factory() as s:
        msg = s.get(Message, message_id)
        if msg is None or msg.channel != "email" or msg.status in ("sent", "delivered", "sending"):
            return None
        wrote_to_us = s.scalars(
            select(Message.id).where(Message.lead_id == msg.lead_id, Message.direction == "in").limit(1)
        ).first()
        if wrote_to_us is not None:
            return None
        now = clock.now()
        room = campaign_email_room(s, msg.lead_id, now)
        lead = s.get(Lead, msg.lead_id)
        campaign = s.get(Campaign, lead.campaign_id) if lead is not None else None
        # the campaign's own first emails a day (its share; final review, 13 Dec 2026) also wait, not block
        share_used = bool(msg.is_first_touch) and campaign_share_reached(
            s, campaign, "email", now, exclude_message_id=msg.id
        )
        if (room is None or room > 0) and not share_used:
            return None
        try:
            tz = ZoneInfo((campaign.timezone if campaign is not None else "") or "Asia/Dubai")
        except Exception:  # noqa: BLE001 - a bad zone falls back to Dubai
            tz = ZoneInfo("Asia/Dubai")
        local = now.astimezone(tz)
        nxt = (local + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
        return nxt.astimezone(now.tzinfo)


def _assign_account(factory: sessionmaker[Session], message_id: str, clock: Clock) -> bool:
    """Give the message a sending account from the pool (if it has none). False = no capacity right now."""
    from paralax.orchestrator.pools import choose_account

    with factory() as s:
        msg = s.get_one(Message, message_id)
        if not msg.contact_point_id:
            # The recipient: this lead's verified contact point on the message's channel (the Copywriter
            # drafts for the lead, not for an address). None verified -> left empty; the target gate blocks.
            lead = s.get_one(Lead, msg.lead_id)
            cp = s.scalars(
                select(ContactPoint)
                .where(
                    ContactPoint.person_id == lead.person_id,
                    ContactPoint.channel == msg.channel,
                    ContactPoint.verification == "verified",
                    ContactPoint.erased_at.is_(None),
                )
                .order_by(ContactPoint.created_at, ContactPoint.id)
            ).first()
            if cp is not None:
                msg.contact_point_id = cp.id
                s.commit()
        if msg.sending_account_id:
            pinned = s.get(SendingAccount, msg.sending_account_id)
            if _first_touch_on_unusable_account(msg, pinned, clock.now()):
                # CO-017: a rested/paused/banned account's unsent FIRST touches move to healthy accounts
                # (the send planner pins an account early). Messages in an existing chat never hop (CO-014).
                record_event(
                    s,
                    entity_type="message",
                    entity_id=msg.id,
                    type="message.account_released",
                    actor_type="agent",
                    actor_id="channel_operator",
                    payload={
                        "from_account_id": msg.sending_account_id,
                        "reason": _unusable_reason(pinned, clock.now()),
                    },
                    clock=clock,
                )
                msg.sending_account_id = None
                s.flush()
            else:
                if _attach_chat_thread(s, msg):
                    s.commit()
                return True
        choice = choose_account(
            s,
            channel=msg.channel,
            lead_id=msg.lead_id,
            now=clock.now(),
            new_chat=msg.channel == "whatsapp" and bool(msg.is_first_touch),  # warm-up cap (new chats)
        )
        if choice is None:
            from paralax.alerts.service import raise_alert

            raise_alert(
                s,
                severity="warning",
                kind="no_sending_capacity",
                dedupe_key=f"no_sending_capacity:{msg.channel}",
                subject=f"No {msg.channel} sending capacity right now",
                message="Messages are waiting for an account with headroom (add accounts or wait).",
                clock=clock,
            )
            s.commit()
            return False
        msg.sending_account_id = choice.account.id
        _attach_chat_thread(s, msg)
        record_event(
            s,
            entity_type="message",
            entity_id=msg.id,
            type="message.account_assigned",
            actor_type="agent",
            actor_id="channel_operator",
            payload={"sending_account_id": choice.account.id, "headroom": choice.headroom},
            clock=clock,
        )
        s.commit()
        return True


@handler("message.send")
def handle_message_send(ctx: JobContext, job) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    factory = ctx.factory
    if factory is None:
        raise Permanent("message.send needs a session factory (outbox commits on its own)")
    message_id = job.payload["message_id"]

    # The campaign's "Emails a week" (owner, 29 Nov 2026): once today's share is sent, the rest wait for
    # tomorrow 09:00 (nothing is dropped). Replies to someone who wrote to us never wait.
    capped_until = _campaign_email_cap(factory, message_id, ctx.clock)
    if capped_until is not None:
        enqueue(
            ctx.session,
            kind="message.send",
            payload={"message_id": message_id},
            idempotency_key=f"message.send:{message_id}:campaign_cap:{capped_until.isoformat()}",
            run_after=capped_until,
            lead_id=job.lead_id,
            campaign_id=job.campaign_id,
            company_id=job.company_id,
            clock=ctx.clock,
        )
        return {"campaign_email_cap": True, "retry_at": capped_until.isoformat()}

    # Send-only LinkedIn campaigns (owner, 10 Dec 2026): the campaign's own pace, company hold and the
    # profile check (connected already? a request already waiting?) before the request. The nine gates and
    # the outbox below still decide; this only ever holds a request back.
    from paralax.orchestrator import send_only

    step = send_only.before_send(factory, message_id, ctx.clock)
    if step is not None:
        if step.action == "wait" and step.until is not None:
            enqueue(
                ctx.session,
                kind="message.send",
                payload={"message_id": message_id, "paced": True},
                idempotency_key=f"message.send:{message_id}:send_only:{step.until.isoformat()}",
                run_after=step.until,
                lead_id=job.lead_id,
                campaign_id=job.campaign_id,
                company_id=job.company_id,
                clock=ctx.clock,
            )
        return step.result

    # Channel Operator step: pick the sending account from the pool if the message has none yet.
    if not _assign_account(factory, message_id, ctx.clock):
        retry_at = ctx.clock.now() + NO_CAPACITY_RETRY
        enqueue(
            ctx.session,
            kind="message.send",
            payload={"message_id": message_id},
            idempotency_key=f"message.send:{message_id}:{retry_at.isoformat()}",
            run_after=retry_at,
            lead_id=job.lead_id,
            campaign_id=job.campaign_id,
            company_id=job.company_id,
            clock=ctx.clock,
        )
        return {"waiting_for_capacity": True, "retry_at": retry_at.isoformat()}

    # Pacing (send_planner): a planned slot missed after downtime goes back to the planner (no catch-up
    # burst); a send too close to this number's previous message waits for the minimum gap.
    paced = _pacing_hold(factory, message_id, dict(job.payload or {}), ctx.clock)
    if paced is not None:
        if paced.action == "wait" and paced.until is not None:
            enqueue(
                ctx.session,
                kind="message.send",
                payload={"message_id": message_id, "paced": True},
                idempotency_key=f"message.send:{message_id}:paced:{paced.until.isoformat()}",
                run_after=paced.until,
                lead_id=job.lead_id,
                campaign_id=job.campaign_id,
                company_id=job.company_id,
                clock=ctx.clock,
            )
            return {"paced_until": paced.until.isoformat(), "reason": paced.reason}
        return {"missed_slot": True, "reason": paced.reason}

    allowed, blocks = run_gates_committed(factory, message_id, ctx.clock)
    if not allowed:
        only_hours = blocks and all(b["reason"].startswith(HOURS_REASON_PREFIX) for b in blocks)
        if only_hours:
            from paralax.compliance.base import get_pack, resolve_country

            with factory() as s:
                msg = s.get_one(Message, message_id)
                lead = s.get_one(Lead, msg.lead_id)
                cc = s.get_one(CampaignCompany, lead.campaign_company_id)
                company = s.get_one(Company, cc.company_id)
                cp = s.get(ContactPoint, msg.contact_point_id) if msg.contact_point_id else None
                pack = get_pack(resolve_country(company, cp) or "")
                is_reply = bool((msg.gate_results or {}).get("is_reply"))
                channel = msg.channel or ""
                hours = _campaign_hours(s.get(Campaign, lead.campaign_id), channel)
                msg.status = "scheduled"
                s.commit()
            nxt = (
                _next_allowed(pack, ctx.clock.now(), is_reply=is_reply, channel=channel, hours=hours)
                if pack
                else None
            )
            if nxt is not None:
                enqueue(
                    ctx.session,
                    kind="message.send",
                    payload={"message_id": message_id},
                    idempotency_key=f"message.send:{message_id}:{nxt.isoformat()}",
                    run_after=nxt,
                    lead_id=job.lead_id,
                    campaign_id=job.campaign_id,
                    company_id=job.company_id,
                    clock=ctx.clock,
                )
                return {"rescheduled_to": nxt.isoformat(), "reason": "outside allowed hours"}
        return {"blocked": blocks}

    redirected: dict[str, str | None] = {"to": None}

    def send_fn(mid: str, key: str) -> dict[str, Any]:
        _last_second_recheck(factory, mid, ctx.clock)
        with factory() as s:
            msg = s.get_one(Message, mid)
            account = s.get_one(SendingAccount, msg.sending_account_id)
            if msg.channel in CHAT_CHANNELS:
                call = prepare_chat(s, msg)
                chat_sender = chat_sender_for(account)
            else:
                call = None
        if call is not None:
            try:
                return execute_chat(chat_sender, call)
            except (ChannelProblem, Permanent) as exc:
                _note_chat_failure(factory, mid, exc, ctx.clock)  # WhatsApp block/undeliverable -> health
                if isinstance(exc, ChannelProblem):
                    _stop_send_only(factory, mid, exc, ctx.clock)
                raise
        with factory() as s:
            msg = s.get_one(Message, mid)
            account = s.get_one(SendingAccount, msg.sending_account_id)
            cp = s.get_one(ContactPoint, msg.contact_point_id)
            # Follow-ups thread under our earlier emails to this lead (RFC 5322 References, oldest first).
            earlier = [
                m.provider_message_id
                for m in s.scalars(
                    select(Message)
                    .where(
                        Message.lead_id == msg.lead_id,
                        Message.channel == "email",
                        Message.direction == "out",
                        Message.status.in_(("sent", "delivered")),
                        Message.provider_message_id != "",
                        Message.id != mid,
                    )
                    .order_by(Message.sent_at)
                )
            ]
            # Testing mode: every gate ran on the real recipient; the email itself goes to the owner only.
            test_to = sandbox.active_email(s)
            redirected["to"] = test_to
            email = OutboundEmail(
                message_id=mid,
                idempotency_key=key,
                from_address=account.address,
                from_name=account.display_name,
                to_address=test_to or cp.value_normalized,
                subject=(sandbox.prefix_for(s, msg) + (msg.subject or "")) if test_to else msg.subject,
                body_text=msg.body,
                in_reply_to=earlier[-1] if earlier else None,
                references=tuple(earlier),
                sending_account_id=account.id,
                unsubscribe_url=None if test_to else unsubscribe_url(ctx.settings, mid),
            )
            sender = _sender_for(account)
        return sender.send(email)

    attempt = send_via_outbox(factory, message_id, send_fn, clock=ctx.clock)
    if attempt.status != "sent":
        return {"attempt": attempt.status}

    # Confirmed sent: advance the lead (first touch, or a recycled Cold lead).
    msg = ctx.session.get_one(Message, message_id)
    ctx.session.refresh(msg)  # the outbox committed on its own session
    if msg.channel in CHAT_CHANNELS:
        after_confirmed_send(
            ctx.session, msg, dict(attempt.provider_response or {}), clock=ctx.clock, job_id=job.id
        )
    elif redirected["to"]:
        # the owner's test inbox, not the company's: counted for the daily cap and skipped by every KPI
        record_event(
            ctx.session,
            entity_type="message",
            entity_id=msg.id,
            type=sandbox.EVENT,
            actor_type="system",
            actor_id=sandbox.EMAIL_ACTOR,
            payload={"lead_id": msg.lead_id, "channel": "email"},
            job_id=job.id,
            clock=ctx.clock,
        )
    lead = ctx.session.get_one(Lead, msg.lead_id)
    if lead.state in (LeadState.NEW.value, LeadState.COLD.value):
        was_cold = lead.state == LeadState.COLD.value
        transition_lead(
            ctx.session,
            lead,
            LeadState.CONTACTED,
            actor_type="agent",
            actor_id="channel_operator",
            reason="re-engaged after fresh research" if was_cold else "first message delivered",
            job_id=job.id,
            clock=ctx.clock,
        )
        if was_cold:
            lead.recycle_count += 1
    record_event(
        ctx.session,
        entity_type="lead",
        entity_id=lead.id,
        type="message.sent",
        actor_type="agent",
        actor_id="channel_operator",
        campaign_id=lead.campaign_id,
        payload={"message_id": message_id, "channel": msg.channel},
        job_id=job.id,
        clock=ctx.clock,
    )
    return {"sent": True, "attempt": attempt.status}
