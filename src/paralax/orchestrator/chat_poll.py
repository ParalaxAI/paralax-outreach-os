"""Poll our WhatsApp and LinkedIn accounts for replies. Only chats that are OURS are stored.

For each chat account (WhatsApp, LinkedIn) with a provider account ref:
1. First connect: if the account was never snapshotted (``health["foreign_snapshot_at"]`` missing), every
   chat already on it is recorded as foreign (``snapshot_foreign_threads``) BEFORE anything is read. Those
   chats are never adopted, even if their attendee later becomes a lead (shared-account rule: the Unipile
   account and WhatsApp number also carry the DubiCars dealer chats).
2. List the account's chats and keep only ours with ``filter_inbound`` (our thread id, or a lead's contact
   point we wrote to first from this account). Everything else is dropped: not stored, not classified, never
   answered.
3. For each of our chats, fetch messages since the last one seen, skip our own outbound echoes
   (``is_from_us``), dedupe by provider message id, store the inbound ``Message`` (direction "in"), then
   ``process_inbound`` (STOP → suppressed on every channel + Do-not-contact; any other reply → Replied +
   company lock).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

from sqlalchemy import select

from paralax.db.events import record_event
from paralax.db.models import Lead, Message, SendingAccount, Thread
from paralax.orchestrator.handlers import JobContext, handler

log = logging.getLogger(__name__)

CHAT_CHANNELS = ("whatsapp", "linkedin")
SKIP_STATUSES = ("banned", "retired")  # nothing to read from a banned or retired account
MAX_CHAT_PAGES = 40  # 40 x 50 chats per poll; Unipile lists the most recently active first
CURSOR_KEY = "chat_last_seen"  # account.config[CURSOR_KEY][chat_id] = ISO time of the last message seen

InboxFor = Callable[[SendingAccount], Any]


def default_inbox_for(session: Any, clock: Any) -> InboxFor:
    """The configured ``chat_inbox`` adapter (Unipile in production, ``fake`` under PARALAX_ENV=test)."""
    from paralax.adapters.registry import get_adapter

    cache: dict[str, Any] = {}

    def _get(account: SendingAccount) -> Any:
        if "inbox" not in cache:
            cache["inbox"] = get_adapter("chat_inbox", session=session, clock=clock)
        return cache["inbox"]

    return _get


def _list_all_chats(inbox: Any, account_ref: str) -> list[Any]:
    chats: list[Any] = []
    cursor: str | None = None
    for _ in range(MAX_CHAT_PAGES):
        page = inbox.list_chats(account_ref, limit=50, cursor=cursor)
        chats.extend(page.items)
        if not page.cursor:
            break
        cursor = page.cursor
    return chats


def _already_stored(session: Any, channel: str, provider_message_id: str) -> bool:
    return (
        session.scalars(
            select(Message.id).where(
                Message.channel == channel,
                Message.direction == "in",
                Message.provider_message_id == provider_message_id,
            )
        ).first()
        is not None
    )


def _thread_for(session: Any, account: SendingAccount, match: Any) -> str | None:
    """The thread row for a matched chat; a chat matched by contact point gets its chat id recorded."""
    chat_id = match.chat.chat_id
    if match.thread_id:
        t = session.get(Thread, match.thread_id)
        if t is not None and not t.provider_thread_id:
            t.provider_thread_id = chat_id
        return match.thread_id
    t = Thread(
        lead_id=match.lead_id,
        channel=account.channel,
        sending_account_id=account.id,
        provider_thread_id=chat_id,
    )
    session.add(t)
    session.flush()
    return t.id


def _parse(ts: Any) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts))
    except ValueError:
        return None


def detect_linkedin_connections(
    session: Any, account: SendingAccount, chats: list[Any], *, clock: Any
) -> int:
    """A new 1:1 LinkedIn chat with a lead we invited (connection note sent from THIS account) means the
    invitation was accepted → ``chat_sends.mark_linkedin_connected``. Foreign chats never count."""
    from paralax.db.models import ContactPoint, ForeignThread
    from paralax.domain.normalize import normalize_linkedin
    from paralax.orchestrator.chat_sends import mark_linkedin_connected

    marked = 0
    for chat in chats:
        if chat.is_group or not chat.attendee_provider_id:
            continue
        foreign = session.scalars(
            select(ForeignThread.id).where(
                ForeignThread.channel == "linkedin", ForeignThread.provider_thread_id == chat.chat_id
            )
        ).first()
        if foreign is not None:
            continue
        values = [chat.attendee_provider_id]
        if chat.attendee_handle and normalize_linkedin(chat.attendee_handle):
            values.append(normalize_linkedin(chat.attendee_handle))
        cps = session.scalars(
            select(ContactPoint).where(
                ContactPoint.channel == "linkedin",
                ContactPoint.erased_at.is_(None),
                ContactPoint.linkedin_connected_at.is_(None),
                (ContactPoint.provider_ref.in_(values)) | (ContactPoint.value_normalized.in_(values)),
            )
        )
        for cp in list(cps):
            invited = session.scalars(
                select(Message.id).where(
                    Message.contact_point_id == cp.id,
                    Message.sending_account_id == account.id,
                    Message.channel == "linkedin",
                    Message.direction == "out",
                    Message.linkedin_kind == "connection_note",
                    Message.status.in_(("sent", "delivered")),
                )
            ).first()
            if invited is not None:
                mark_linkedin_connected(session, cp, account, clock=clock)
                marked += 1
    return marked


def poll_account(
    session: Any, account: SendingAccount, inbox: Any, *, clock: Any, job_id: str | None = None
) -> dict[str, int]:
    """Poll one chat account. Returns counts. Writes only through ``session``."""
    from paralax.adapters.capabilities.chat import filter_inbound, snapshot_foreign_threads
    from paralax.orchestrator.inbound import process_inbound

    totals = {"chats": 0, "ours": 0, "ignored": 0, "stored": 0, "duplicates": 0, "echoes": 0, "replies": 0}
    ref = account.provider_account_ref
    if not ref:
        return totals

    # (1) first connect: everything already on the account is foreign, before ANY inbound processing
    if not (account.health or {}).get("foreign_snapshot_at"):
        foreign = snapshot_foreign_threads(session, account, inbox, clock=clock)
        if not (account.health or {}).get("foreign_snapshot_at"):
            # snapshot_foreign_threads returns early on an empty account without marking it; mark it here so
            # chats that appear later are judged by filter_inbound, not swept up as foreign.
            account.health = {
                **(account.health or {}),
                "foreign_snapshot_at": clock.now().isoformat(timespec="seconds"),
                "foreign_snapshot_count": 0,
            }
        totals["snapshotted"] = len(foreign)
        record_event(
            session,
            entity_type="sending_account",
            entity_id=account.id,
            type="account.foreign_threads_snapshot",
            actor_type="system",
            actor_id="chat_poll",
            payload={"count": len(foreign), "channel": account.channel},
            job_id=job_id,
            clock=clock,
        )

    # (2) only our chats
    chats = [c for c in _list_all_chats(inbox, ref) if c.channel == account.channel]
    totals["chats"] = len(chats)
    for c in chats:
        if not c.account_id:
            c.account_id = ref  # the chat came from this account; filter_inbound uses it
    if account.channel == "linkedin":
        totals["connections"] = detect_linkedin_connections(session, account, chats, clock=clock)
    matches = filter_inbound(session, chats)
    totals["ours"] = len(matches)
    totals["ignored"] = len(chats) - len(matches)

    cfg = dict(account.config or {})
    cursors: dict[str, str] = dict(cfg.get(CURSOR_KEY) or {})

    # (3) new messages on our chats
    for match in matches:
        chat_id = match.chat.chat_id
        since = _parse(cursors.get(chat_id))
        messages = inbox.list_messages(chat_id, since=since)
        if not messages:
            continue
        lead = session.get(Lead, match.lead_id)
        if lead is None:
            continue
        thread_id = _thread_for(session, account, match)
        latest = since
        for m in messages:
            latest = m.sent_at if latest is None or m.sent_at > latest else latest
            if m.is_from_us:
                totals["echoes"] += 1  # our own outbound, already recorded by the send path
                continue
            if _already_stored(session, account.channel, m.message_id):
                totals["duplicates"] += 1
                continue
            msg = Message(
                lead_id=lead.id,
                channel=account.channel,
                direction="in",
                sending_account_id=account.id,
                thread_id=thread_id,
                body=m.text,
                provider_message_id=m.message_id,
                status="delivered",
                received_at=m.sent_at,
            )
            session.add(msg)
            session.flush()
            totals["stored"] += 1
            t = session.get(Thread, thread_id) if thread_id else None
            if t is not None and (t.last_inbound_at is None or m.sent_at > t.last_inbound_at):
                t.last_inbound_at = m.sent_at
            record_event(
                session,
                entity_type="lead",
                entity_id=lead.id,
                type="message.received",
                actor_type="system",
                actor_id="chat_poll",
                campaign_id=lead.campaign_id,
                payload={"message_id": msg.id, "channel": account.channel, "matched_by": match.matched_by},
                job_id=job_id,
                clock=clock,
            )
            process_inbound(session, lead=lead, message=msg, clock=clock, job_id=job_id)
            totals["replies"] += 1
        if latest is not None:
            cursors[chat_id] = latest.isoformat()

    cfg[CURSOR_KEY] = cursors
    account.config = cfg
    session.flush()
    return totals


def poll_chats(
    session: Any, clock: Any, *, inbox_for: InboxFor | None = None, job_id: str | None = None
) -> dict[str, int]:
    """Poll every WhatsApp and LinkedIn account. One failing account never stops the others."""
    inbox_for = inbox_for or default_inbox_for(session, clock)
    totals: dict[str, int] = {"accounts": 0, "failed": 0}
    accounts = session.scalars(
        select(SendingAccount).where(
            SendingAccount.channel.in_(CHAT_CHANNELS), SendingAccount.status.not_in(SKIP_STATUSES)
        )
    )
    for account in list(accounts):
        if not account.provider_account_ref:
            continue
        try:
            with session.begin_nested():
                counts = poll_account(session, account, inbox_for(account), clock=clock, job_id=job_id)
        except Exception as exc:  # noqa: BLE001 - one bad account must not stop the others
            log.warning("chat poll failed for %s (%s): %s", account.id, account.channel, type(exc).__name__)
            totals["failed"] += 1
            continue
        totals["accounts"] += 1
        for k, v in counts.items():
            totals[k] = totals.get(k, 0) + v
    return totals


@handler("chat.poll")
def handle_chat_poll(ctx: JobContext, job: Any) -> dict[str, Any]:
    return poll_chats(ctx.session, ctx.clock, job_id=job.id)
