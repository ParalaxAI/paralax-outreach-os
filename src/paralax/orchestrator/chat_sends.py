"""WhatsApp and LinkedIn legs of the one send path (``orchestrator.sends``, handler ``message.send``).

The send path stays the same for every channel: account → gates → outbox intent → last-second gate recheck →
provider call → result → lead moves. This module only knows how to turn a gated chat message into ONE provider
call, and what to record after a confirmed send.

**WhatsApp.** No thread with a chat id for this lead on this account → ``start_chat(account, phone, text)``,
and the returned chat id becomes our ``threads`` row (after the outbox confirmed the send). A thread with a
chat id → ``send_in_chat`` into it. The thread is attached to the message BEFORE the gates run, so the target
gate (gate 5) checks it is ours, this lead's, on this account and not in ``foreign_threads``; the outbox's
last-second recheck runs the same gates again immediately before the call. Nothing here sends into a chat id
that did not come from our own ``threads`` table.

**LinkedIn** (``Message.linkedin_kind``, stored by the Copywriter so the gates see the same kind):
- ``connection_note``: ``send_invitation`` with the note (compliance gate: no link, no pitch, length).
- ``message``: only once the person accepted our connection request from this account
  (``ContactPoint.linkedin_connected_at`` + ``linkedin_connected_account_id``, set by
  ``mark_linkedin_connected``); then start a chat / send in our thread, like WhatsApp.
- ``inmail``: Sales Navigator InMail (health gate: Priority 1 only, connection request marked not suitable via
  ``Message.gate_results["connection_request_suitable"] = False``, adapter-reported credits left). After a
  confirmed InMail the stored balance is decremented; the adapter reports the real value on the next refresh
  (``apply_account_limits``).
LinkedIn recipients are addressed by the platform's id (``ContactPoint.provider_ref``), never the profile URL.

Every LinkedIn send already counts in the account's one daily budget (``linkedin_budget`` + the health gate).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import ContactPoint, ForeignThread, Message, SendingAccount, Thread
from paralax.orchestrator.errors import Permanent

log = logging.getLogger(__name__)

CHAT_CHANNELS = frozenset({"whatsapp", "linkedin"})
LINKEDIN_KINDS = frozenset({"connection_note", "message", "inmail"})

_CHAT_SENDERS: dict[tuple[str, str], Any] = {}
_DEFAULT_FAKES: dict[str, Any] = {}


def register_chat_sender(provider: str, channel: str, sender: Any) -> None:
    """Bind (SendingAccount.provider, channel) to a WhatsAppSender / LinkedInSender implementation."""
    _CHAT_SENDERS[(provider, channel)] = sender


def chat_sender_for(account: SendingAccount) -> Any:
    key = (account.provider, account.channel)
    if key in _CHAT_SENDERS:
        return _CHAT_SENDERS[key]
    if account.provider == "fake":
        # one in-memory provider per channel for the process, so chat ids survive between sends
        from paralax.adapters.impl.chat_fake import FakeChatProvider

        return _DEFAULT_FAKES.setdefault(account.channel, FakeChatProvider(channel=account.channel))
    if account.channel not in CHAT_CHANNELS:
        raise Permanent(f"no chat sender for channel {account.channel!r}")
    from paralax.adapters.impl._common import AdapterNotConfigured
    from paralax.adapters.registry import get_adapter

    try:
        sender = get_adapter(f"{account.channel}_sender", account.provider)
    except AdapterNotConfigured as exc:
        raise Permanent(f"no {account.channel} sender for provider {account.provider!r}: {exc}") from exc
    _CHAT_SENDERS[key] = sender
    return sender


# ------------------------------------------------------------------------------- before the gates


def attach_thread(session: Session, msg: Message) -> None:
    """Link a chat message to this lead's existing thread on its sending account (if any), so the target gate
    verifies the chat id before anything is sent. Invitations and InMails never go into an existing chat."""
    if msg.channel not in CHAT_CHANNELS or msg.thread_id or not msg.sending_account_id:
        return
    if msg.channel == "linkedin":
        from paralax.orchestrator.gates.runner import stored_linkedin_kind

        if stored_linkedin_kind(msg) != "message":
            return
    th = session.scalars(
        select(Thread)
        .where(
            Thread.lead_id == msg.lead_id,
            Thread.channel == msg.channel,
            Thread.sending_account_id == msg.sending_account_id,
            Thread.provider_thread_id != "",
        )
        .order_by(Thread.created_at, Thread.id)
    ).first()
    if th is not None:
        msg.thread_id = th.id


# ------------------------------------------------------------------------------- the provider call


@dataclass(frozen=True)
class ChatCall:
    """One provider call, prepared from the DB (plain values: no ORM objects cross the session boundary)."""

    action: str  # start_chat | send_in_chat | send_invitation | send_inmail
    channel: str
    kind: str  # whatsapp | connection_note | message | inmail
    account_ref: str
    target: str  # phone / provider id / chat id
    text: str
    subject: str = ""
    video: bytes | None = None  # a personalised MP4, sent as a video (the text becomes its caption)


def prepare(session: Session, msg: Message) -> ChatCall:
    """Decide the one provider call for a gated chat message. Raises Permanent if it cannot be addressed."""
    account = session.get_one(SendingAccount, msg.sending_account_id)
    from paralax.domain.mystery_shop import is_mystery_shop_account

    if is_mystery_shop_account(account):
        from paralax.orchestrator import sandbox as _sandbox

        # locked (M1): outreach never goes out from the mystery-shop number (the gates block it too), except
        # in testing mode, where the sandbox delivers only to the owner's own phone
        if not (msg.channel == "whatsapp" and _sandbox.active_number(session)):
            raise Permanent(
                f"sending account {account.id} is the mystery-shop number; it never sends outreach"
            )
    cp = session.get_one(ContactPoint, msg.contact_point_id)
    ref = account.provider_account_ref or ""
    if not ref and account.provider != "fake":
        raise Permanent(f"sending account {account.id} has no provider account ref")
    thread = session.get(Thread, msg.thread_id) if msg.thread_id else None
    chat_id = thread.provider_thread_id if thread is not None else ""

    video = _video_for(msg)
    if msg.channel == "whatsapp":
        from paralax.orchestrator import sandbox

        test_to = sandbox.active_number(session)
        if (
            test_to
        ):  # testing mode: every gate ran on the real recipient; the message itself goes to the owner
            return ChatCall(
                "start_chat",
                "whatsapp",
                sandbox.KIND,
                ref,
                test_to,
                sandbox.prefix_for(session, msg) + msg.body,
                video=video,
            )
        if chat_id:
            return ChatCall("send_in_chat", "whatsapp", "whatsapp", ref, chat_id, msg.body, video=video)
        return ChatCall(
            "start_chat", "whatsapp", "whatsapp", ref, cp.value_normalized, msg.body, video=video
        )

    if msg.channel != "linkedin":
        raise Permanent(f"not a chat channel: {msg.channel!r}")
    from paralax.orchestrator.gates.runner import stored_linkedin_kind

    kind = stored_linkedin_kind(msg)
    if kind not in LINKEDIN_KINDS:
        raise Permanent(f"unknown LinkedIn kind {kind!r}")
    provider_id = (cp.provider_ref or "").strip()
    if kind == "message" and chat_id:
        return ChatCall("send_in_chat", "linkedin", kind, ref, chat_id, msg.body)
    if not provider_id:
        raise Permanent("LinkedIn contact has no provider id (ContactPoint.provider_ref); resolve it first")
    if kind == "connection_note":
        return ChatCall("send_invitation", "linkedin", kind, ref, provider_id, msg.body)
    if kind == "inmail":
        return ChatCall("send_inmail", "linkedin", kind, ref, provider_id, msg.body, msg.subject or "")
    return ChatCall("start_chat", "linkedin", kind, ref, provider_id, msg.body)


def _video_for(msg: Message) -> bytes | None:
    """The ticked, rendered MP4 for this message, or None.

    Owner decision (21 Nov 2026): a ticked video that was never made does not hold the message; the text
    goes out on its own (``after_confirmed_send`` records ``message.sent_without_video``). A video that WAS
    made but cannot be read stops the send (Permanent): a stored file that is missing or altered is a fault
    to look at, not a reason to quietly drop it."""
    if not msg.video_enabled or not msg.video_file:
        return None
    from paralax.core.config import get_settings
    from paralax.services.message_video import VideoError, video_bytes
    from paralax.storage.blobs import BlobStore

    try:
        return video_bytes(msg, BlobStore(get_settings().blob_dir))
    except VideoError as exc:
        raise Permanent(f"video not sent: {exc}") from exc


def execute(sender: Any, call: ChatCall) -> dict[str, Any]:
    """Make the provider call. Adapter errors (ChannelProblem / Permanent / Retryable / OutcomeUnknown)
    propagate to the outbox unchanged."""
    if call.video is not None:
        if call.action == "send_in_chat" and hasattr(sender, "send_video_in_chat"):
            sent = sender.send_video_in_chat(
                call.target, call.video, call.text, account_id=call.account_ref or None
            )
        elif call.action == "start_chat" and hasattr(sender, "start_chat_video"):
            sent = sender.start_chat_video(call.account_ref, call.target, call.video, call.text)
        else:
            raise Permanent("this provider cannot send a video")
        return {
            "provider_message_id": sent.message_id or "",
            "chat_id": sent.chat_id,
            "kind": call.kind,
            "action": call.action,
            "video_bytes": len(call.video),
        }
    if call.action == "send_invitation":
        inv = sender.send_invitation(call.account_ref, call.target, call.text)
        return {
            "provider_message_id": inv.invitation_id,
            "invitation_id": inv.invitation_id,
            "usage_percent": inv.usage_percent,
            "kind": call.kind,
        }
    if call.action == "send_in_chat":
        sent = sender.send_in_chat(call.target, call.text, account_id=call.account_ref or None)
    elif call.action == "send_inmail":
        sent = sender.send_inmail(call.account_ref, call.target, call.text, subject=call.subject)
    elif call.action == "start_chat":
        sent = sender.start_chat(call.account_ref, call.target, call.text)
    else:  # pragma: no cover - prepare() only builds the actions above
        raise Permanent(f"unknown chat action {call.action!r}")
    return {
        "provider_message_id": sent.message_id or "",
        "chat_id": sent.chat_id,
        "kind": call.kind,
        "action": call.action,
    }


# ------------------------------------------------------------------------------- after a confirmed send


def after_confirmed_send(
    session: Session, msg: Message, response: dict[str, Any], *, clock: Clock, job_id: str | None = None
) -> None:
    """Record what a confirmed chat send created: our thread for a new chat, InMail credit spent."""
    chat_id = str(response.get("chat_id") or "")
    if msg.channel == "whatsapp" and msg.video_enabled and not response.get("video_bytes"):
        record_event(
            session,
            entity_type="message",
            entity_id=msg.id,
            type="message.sent_without_video",
            actor_type="system",
            actor_id="channel_operator",
            payload={"lead_id": msg.lead_id, "template": msg.video_template, "reason": "video not made"},
            clock=clock,
        )
    if response.get("kind") == "whatsapp_sandbox":
        # the owner's own chat, not the company's: no thread, no lead reply path; counted for the daily cap
        from paralax.orchestrator import sandbox

        record_event(
            session,
            entity_type="message",
            entity_id=msg.id,
            type=sandbox.EVENT,
            actor_type="system",
            actor_id="sandbox",
            campaign_id=msg.campaign_id if hasattr(msg, "campaign_id") else None,
            payload={"lead_id": msg.lead_id},
            clock=clock,
        )
        session.flush()
        return
    if chat_id:
        _record_thread(session, msg, chat_id, clock=clock, job_id=job_id)
    if msg.channel == "linkedin" and response.get("kind") == "inmail":
        account = session.get_one(SendingAccount, msg.sending_account_id)
        spend_inmail_credit(account, clock=clock)
    session.flush()


def _record_thread(session: Session, msg: Message, chat_id: str, *, clock: Clock, job_id: str | None) -> None:
    foreign = session.scalar(
        select(ForeignThread.id).where(
            ForeignThread.channel == msg.channel, ForeignThread.provider_thread_id == chat_id
        )
    )
    existing = session.scalars(
        select(Thread).where(Thread.channel == msg.channel, Thread.provider_thread_id == chat_id)
    ).first()
    if foreign is not None or (existing is not None and existing.lead_id != msg.lead_id):
        # The provider put our message into a chat that isn't this lead's (e.g. the number already had a
        # DubiCars chat on the shared account). Never adopt it; a human must look.
        from paralax.alerts.service import raise_alert

        why = "foreign_thread" if foreign is not None else "other_leads_thread"
        record_event(
            session,
            entity_type="message",
            entity_id=msg.id,
            type="message.sent_into_unowned_chat",
            actor_type="agent",
            actor_id="channel_operator",
            payload={"chat_id": chat_id, "why": why, "channel": msg.channel},
            job_id=job_id,
            clock=clock,
        )
        raise_alert(
            session,
            severity="critical",
            kind="chat_not_ours",
            dedupe_key=f"chat_not_ours:{msg.channel}:{chat_id}",
            subject=f"A {msg.channel} message landed in a chat that is not this lead's",
            message=(
                f"Message {msg.id} was delivered into chat {chat_id} ({why}). It was not adopted as our "
                "thread. Check the conversation on the account by hand."
            ),
            clock=clock,
        )
        return
    if existing is not None:
        msg.thread_id = existing.id
        return
    current = session.get(Thread, msg.thread_id) if msg.thread_id else None
    if (
        current is not None
        and not current.provider_thread_id
        and current.lead_id == msg.lead_id
        and current.channel == msg.channel
    ):
        current.provider_thread_id = chat_id
        current.sending_account_id = current.sending_account_id or msg.sending_account_id
        return
    th = Thread(
        lead_id=msg.lead_id,
        channel=msg.channel,
        sending_account_id=msg.sending_account_id,
        provider_thread_id=chat_id,
    )
    session.add(th)
    session.flush()
    msg.thread_id = th.id


def spend_inmail_credit(account: SendingAccount, *, clock: Clock) -> int | None:
    """Decrement the stored InMail balance after a confirmed InMail. Returns the new balance (None if unknown;
    then the health gate already blocks further InMails)."""
    limits = dict(account.platform_limit or {})
    rec = limits.get("inmail_credits")
    if not isinstance(rec, dict) or not isinstance(rec.get("balance"), int):
        return None
    new = max(0, rec["balance"] - 1)
    limits["inmail_credits"] = {**rec, "balance": new, "spent_at": clock.now().isoformat(timespec="seconds")}
    account.platform_limit = limits  # reassign: JSON column change tracking
    return new


def apply_account_limits(account: SendingAccount, limits: dict[str, Any], *, clock: Clock) -> None:
    """Store what the adapter's ``account_limits`` reported. An unreadable balance clears the stored one
    (unknown = no InMail)."""
    pl = dict(account.platform_limit or {})
    if limits.get("sales_navigator") is not None:
        pl["sales_navigator"] = bool(limits["sales_navigator"])
    credits = limits.get("inmail_credits")
    if isinstance(credits, dict) and isinstance(credits.get("balance"), int):
        pl["inmail_credits"] = {
            **(pl.get("inmail_credits") or {}),
            **credits,
            "reported_at": credits.get("reported_at") or clock.now().isoformat(timespec="seconds"),
        }
    else:
        pl.pop("inmail_credits", None)
    account.platform_limit = pl


def mark_linkedin_connected(
    session: Session,
    contact_point: ContactPoint,
    account: SendingAccount,
    *,
    clock: Clock,
    queue_followup: bool = True,
) -> None:
    """The person accepted our connection request from ``account`` (e.g. Unipile ``new_relation`` webhook or
    the relations poll): plain LinkedIn messages from that account are now allowed by the gates, and the
    planned LinkedIn message is queued for drafting (``queue_post_accept_messages``). ``queue_followup=False``
    lets the chat poll queue it after it stored the chat's new messages (a reply there holds it)."""
    if contact_point.channel != "linkedin" or account.channel != "linkedin":
        raise ValueError("mark_linkedin_connected needs a LinkedIn contact point and account")
    contact_point.linkedin_connected_at = contact_point.linkedin_connected_at or clock.now()
    contact_point.linkedin_connected_account_id = account.id
    record_event(
        session,
        entity_type="contact_point",
        entity_id=contact_point.id,
        type="linkedin.connection_accepted",
        actor_type="system",
        actor_id="channel_operator",
        payload={"sending_account_id": account.id},
        clock=clock,
    )
    session.flush()
    if queue_followup:
        queue_post_accept_messages(session, contact_point, clock=clock)


# ------------------------------------------------------------------ LinkedIn: the message after the invite


POST_ACCEPT_STEP, POST_ACCEPT_CHANNEL = "jab1", "linkedin_message"
_OPEN_JOBS = ("queued", "running", "waiting")


def post_accept_job_key(lead_id: str) -> str:
    """The Copywriter job's idempotency key (the same shape as ``pipeline.draft_first_touches``)."""
    return f"agent.copywriter:{lead_id}:{POST_ACCEPT_STEP}:{POST_ACCEPT_CHANNEL}"


def _planned_message_touch(session: Session, lead_id: str) -> tuple[bool, dict[str, Any], str | None]:
    """(a LinkedIn message is planned, that touch, the plan's sequence id). With no channel plan at all (the
    Channel Strategist not qualified: the brief's channels decided) the owner's rule applies: the connection
    request first, then the message."""
    from paralax.agents.channel_strategist.persist import current_plan_row

    row = current_plan_row(session, lead_id)
    if row is None:
        return True, {}, None
    for touch in (row.plan or {}).get("sequence") or []:
        if touch.get("channel") == "linkedin" and touch.get("linkedin_kind") == "message":
            return True, dict(touch), row.id
    return False, {}, row.id


def _not_before(touch: dict[str, Any], clock: Clock) -> str | None:
    """The planned touch's earliest day (09:00 Dubai), when it is later than today."""
    from datetime import date, datetime, time
    from zoneinfo import ZoneInfo

    raw = touch.get("not_before_date")
    if not raw:
        return None
    try:
        day = date.fromisoformat(str(raw))
    except ValueError:
        return None
    at = datetime.combine(day, time(9, 0), tzinfo=ZoneInfo("Asia/Dubai"))
    return at.isoformat() if at > clock.now() else None


def _post_accept_batch(session: Session, campaign_id: str, clock: Clock) -> Any:
    """A small LinkedIn batch for post-accept messages: one still drafting for this campaign is reused (so
    acceptances found in one poll share one sample approval), else a new one. Its sample goes to the owner
    (Gate 3) like any batch; nothing is sent before that approval."""
    from paralax.db.models import Job, MessageBatch

    for j in session.scalars(
        select(Job).where(
            Job.kind == "agent.copywriter", Job.campaign_id == campaign_id, Job.status.in_(_OPEN_JOBS)
        )
    ):
        inp = dict((j.payload or {}).get("input") or {})
        if inp.get("post_accept") and inp.get("batch_id"):
            batch = session.get(MessageBatch, inp["batch_id"])
            if batch is not None and batch.status == "drafting":
                return batch
    today = clock.now().date().isoformat()
    batch = MessageBatch(campaign_id=campaign_id, channel="linkedin", planned_for=today)
    session.add(batch)
    session.flush()
    return batch


def queue_post_accept_messages(session: Session, contact_point: ContactPoint, *, clock: Clock) -> list[str]:
    """The person accepted our connection request: queue the Copywriter for the planned LinkedIn message
    (``linkedin_message``, jab 1 after the note, CW-055) for each of their leads whose note went out, whose
    plan has a LinkedIn message step and where nobody at the company has replied yet. Idempotent per lead.

    The draft lands in a small batch with its own sample approval (``pipeline.request_sample``), so it goes
    through the owner's approval and every send gate like any first message. The Channel Operator's chat says
    the invite was accepted and the follow-up is being drafted. Returns the queued jobs' lead ids."""
    from paralax.agents.copywriter.waves import company_replied
    from paralax.db.models import CampaignCompany, Company, Job, Lead, Person
    from paralax.orchestrator import pipeline
    from paralax.orchestrator.queue import enqueue

    if contact_point.person_id is None:
        return []
    queued: list[str] = []
    leads = session.scalars(
        select(Lead).where(Lead.person_id == contact_point.person_id, Lead.state.in_(("new", "contacted")))
    )
    from paralax.db.models import Campaign
    from paralax.domain.send_only import is_send_only

    for lead in list(leads):
        if is_send_only(session.get(Campaign, lead.campaign_id)):
            continue  # owner, 10 Dec 2026: a send-only campaign only sends connection requests
        invited = session.scalars(
            select(Message.id).where(
                Message.lead_id == lead.id,
                Message.channel == "linkedin",
                Message.direction == "out",
                Message.linkedin_kind == "connection_note",
                Message.status.in_(("sent", "delivered")),
            )
        ).first()
        if invited is None:
            continue
        drafted = session.scalars(
            select(Message.id).where(
                Message.lead_id == lead.id,
                Message.channel == "linkedin",
                Message.direction == "out",
                Message.linkedin_kind == "message",
            )
        ).first()
        key = post_accept_job_key(lead.id)
        if drafted is not None or session.scalars(select(Job.id).where(Job.idempotency_key == key)).first():
            continue
        planned, touch, sequence_id = _planned_message_touch(session, lead.id)
        cc = session.get(CampaignCompany, lead.campaign_company_id)
        if not planned or cc is None or company_replied(session, cc):
            continue
        batch = _post_accept_batch(session, lead.campaign_id, clock)
        inp: dict[str, Any] = {
            "lead_id": lead.id,
            "step": POST_ACCEPT_STEP,
            "channel": POST_ACCEPT_CHANNEL,
            "batch_id": batch.id,
            "linkedin_kind": "message",
            "linkedin_connected": True,
            "post_accept": True,
            "contact_point_id": contact_point.id,
        }
        if sequence_id:
            inp["sequence_id"] = sequence_id
        if nb := _not_before(touch, clock):
            inp["not_before"] = nb
        pipeline._agent_job(
            session,
            "copywriter",
            inp,
            key=key.removeprefix("agent.copywriter:"),
            clock=clock,
            campaign_id=lead.campaign_id,
            lead_id=lead.id,
            company_id=cc.company_id,
        )
        enqueue(
            session,
            kind="pipeline.request_sample",
            payload={"campaign_id": lead.campaign_id, "batch_id": batch.id},
            idempotency_key=f"pipeline.request_sample:{batch.id}",
            run_after=clock.now() + pipeline.CHECK_DELAY,
            campaign_id=lead.campaign_id,
            clock=clock,
        )
        record_event(
            session,
            entity_type="lead",
            entity_id=lead.id,
            type="linkedin.post_accept_message_queued",
            actor_type="system",
            actor_id="channel_operator",
            campaign_id=lead.campaign_id,
            payload={"contact_point_id": contact_point.id, "batch_id": batch.id},
            clock=clock,
        )
        person = session.get(Person, lead.person_id)
        company = session.get(Company, cc.company_id)
        who = (person.full_name if person is not None else "") or "A contact"
        at = f" at {company.name}" if company is not None and company.name else ""
        from paralax.services.agent_chat import post_update

        post_update(
            session,
            agent="channel_operator",
            campaign_id=lead.campaign_id,
            body=(
                f"{who}{at} accepted our LinkedIn connection request. The Copywriter is drafting the "
                "LinkedIn message that follows it; it comes to you for approval before anything is sent."
            ),
            clock=clock,
        )
        queued.append(lead.id)
    session.flush()
    return queued
