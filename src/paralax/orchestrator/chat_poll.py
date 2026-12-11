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
# nothing to read from a banned or retired account; a number still being connected (WAHA "Connect a number")
# is snapshotted only when its session first reaches WORKING, never earlier
SKIP_STATUSES = ("banned", "retired", "connecting")
MAX_CHAT_PAGES = 40  # 40 x 50 chats per poll; Unipile lists the most recently active first
# Owner, 2 Dec 2026 (LOCKED: the LinkedIn account is permanent): LinkedIn's inbox is checked like a person
# would: every 15 minutes, Monday-Friday 08:00-20:00 Dubai, the most recent 2 pages (100 chats) only.
LINKEDIN_POLL_MINUTES = 15
LINKEDIN_POLL_DAYS = frozenset({0, 1, 2, 3, 4})
LINKEDIN_POLL_HOURS = (8, 20)
LINKEDIN_MAX_CHAT_PAGES = 2
LAST_POLL_KEY = "chat_last_polled_at"
CURSOR_KEY = "chat_last_seen"  # account.config[CURSOR_KEY][chat_id] = ISO time of the last message seen

InboxFor = Callable[[SendingAccount], Any]


def default_inbox_for(session: Any, clock: Any) -> InboxFor:
    """The configured ``chat_inbox`` adapter (Unipile in production, ``fake`` under PARALAX_ENV=test)."""
    from paralax.adapters.registry import get_adapter

    cache: dict[str, Any] = {}

    def _get(account: SendingAccount) -> Any:
        if account.provider == "waha":
            # WAHA accounts are read through WAHA, whatever the default inbox is (bound to their session)
            if "waha" not in cache:
                cache["waha"] = get_adapter("chat_inbox", "waha", session=session, clock=clock)
            return cache["waha"].bound(account.provider_account_ref)
        if account.provider == "cloud":
            # Meta Cloud API numbers have no chat list: inbound arrives by webhook only (an empty inbox here)
            if "cloud" not in cache:
                cache["cloud"] = get_adapter("chat_inbox", "cloud", session=session, clock=clock)
            return cache["cloud"].bound(account.provider_account_ref)
        if "inbox" not in cache:
            cache["inbox"] = get_adapter("chat_inbox", session=session, clock=clock)
        return cache["inbox"]

    return _get


def _list_messages(inbox: Any, chat_id: str, since: datetime | None, account_ref: str) -> list[Any]:
    """A chat's messages, on the account the chat came from (WAHA and Unipile v2 need it)."""
    return inbox.list_messages(chat_id, since=since, account_id=account_ref)


def linkedin_poll_due(account: SendingAccount, now: datetime) -> bool:
    """A LinkedIn inbox is checked at most every 15 minutes, on weekdays 08:00-20:00 Dubai (2 Dec 2026)."""
    from zoneinfo import ZoneInfo

    local = now.astimezone(ZoneInfo("Asia/Dubai"))
    if local.weekday() not in LINKEDIN_POLL_DAYS or not (
        LINKEDIN_POLL_HOURS[0] <= local.hour < LINKEDIN_POLL_HOURS[1]
    ):
        return False
    last = _parse((account.health or {}).get(LAST_POLL_KEY))
    return last is None or (now - last).total_seconds() >= LINKEDIN_POLL_MINUTES * 60


def _list_all_chats(inbox: Any, account_ref: str, *, max_pages: int = MAX_CHAT_PAGES) -> list[Any]:
    chats: list[Any] = []
    cursor: str | None = None
    for _ in range(max_pages):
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


def ensure_foreign_snapshot(
    session: Any,
    account: SendingAccount,
    inbox: Any,
    *,
    clock: Any,
    job_id: str | None = None,
    actor_id: str = "chat_poll",
) -> int | None:
    """First connect: record every chat already on the account as foreign (once). Returns how many were
    recorded, or None if the account was already snapshotted. Used by the poller, the WAHA webhook and the
    "Connect a number" flow (when the session first reaches WORKING)."""
    from paralax.adapters.capabilities.chat import snapshot_foreign_threads

    if (account.health or {}).get("foreign_snapshot_at"):
        return None
    foreign = snapshot_foreign_threads(session, account, inbox, clock=clock)
    if not (account.health or {}).get("foreign_snapshot_at"):
        # snapshot_foreign_threads returns early on an empty account without marking it; mark it here so
        # chats that appear later are judged by filter_inbound, not swept up as foreign.
        account.health = {
            **(account.health or {}),
            "foreign_snapshot_at": clock.now().isoformat(timespec="seconds"),
            "foreign_snapshot_count": 0,
        }
    record_event(
        session,
        entity_type="sending_account",
        entity_id=account.id,
        type="account.foreign_threads_snapshot",
        actor_type="system",
        actor_id=actor_id,
        payload={"count": len(foreign), "channel": account.channel},
        job_id=job_id,
        clock=clock,
    )
    return len(foreign)


SENT_BY_KEY = "sent_by"  # Message.gate_results: "person" = typed on LinkedIn itself, not sent by Paralax


def _send_only_lead(session: Any, lead: Lead) -> bool:
    from paralax.db.models import Campaign
    from paralax.domain.send_only import is_send_only

    camp = session.get(Campaign, lead.campaign_id)
    return camp is not None and is_send_only(camp)


def _record_person_outbound(
    session: Any,
    account: SendingAccount,
    lead: Lead,
    thread_id: str | None,
    m: Any,
    *,
    clock: Any,
    job_id: str | None,
) -> bool:
    """Send-only campaigns (owner, 12 Dec 2026): who writes after an accept isn't decided yet (a person on
    LinkedIn, or Paralax later), so an outbound chat message Paralax didn't send is recorded for the lead,
    marked as sent by a person. Read-only: nothing is sent. Returns False for our own echoes (a message we
    recorded when sending, or the connection note LinkedIn shows at the top of the new chat)."""
    known = session.scalars(
        select(Message.id).where(
            Message.channel == account.channel,
            Message.direction == "out",
            Message.provider_message_id == m.message_id,
        )
    ).first()
    if known is not None:
        return False
    text = (m.text or "").strip()
    for prior in session.scalars(
        select(Message).where(
            Message.lead_id == lead.id,
            Message.channel == account.channel,
            Message.direction == "out",
            Message.status.in_(("sent", "delivered")),
        )
    ):
        if (prior.body or "").strip() == text and text:
            if not prior.provider_message_id and prior.linkedin_kind != "connection_note":
                prior.provider_message_id = m.message_id  # our send, its id learnt from the chat
            return False
    msg = Message(
        lead_id=lead.id,
        channel=account.channel,
        direction="out",
        sending_account_id=account.id,
        thread_id=thread_id,
        body=m.text,
        linkedin_kind="message",
        is_first_touch=False,
        provider_message_id=m.message_id,
        status="sent",
        sent_at=m.sent_at,
        gate_results={SENT_BY_KEY: "person", "seen_in": "linkedin_chat"},
    )
    session.add(msg)
    session.flush()
    record_event(
        session,
        entity_type="lead",
        entity_id=lead.id,
        type="message.sent_by_person",
        actor_type="system",
        actor_id="chat_poll",
        campaign_id=lead.campaign_id,
        payload={"message_id": msg.id, "channel": account.channel},
        job_id=job_id,
        clock=clock,
    )
    return True


def store_chat_messages(
    session: Any,
    account: SendingAccount,
    match: Any,
    messages: list[Any],
    *,
    clock: Any,
    job_id: str | None = None,
    actor_id: str = "chat_poll",
) -> dict[str, int]:
    """Store the inbound messages of ONE of our chats (``match`` from ``filter_inbound``) and process each.

    Shared by the poller and the WAHA webhook (``orchestrator/waha_events.py``): our own outbound echoes are
    skipped, provider message ids are deduplicated (a webhook and a poll may both see a message), each new
    inbound ``Message`` goes through ``process_inbound`` (STOP -> suppressed everywhere; reply -> Replied +
    company lock)."""
    from paralax.domain.mystery_shop import is_mystery_shop_account
    from paralax.orchestrator.inbound import process_inbound

    counts = {"stored": 0, "duplicates": 0, "echoes": 0, "replies": 0}
    if is_mystery_shop_account(account):
        return counts  # locked (M1): never store a mystery-shop chat as a lead reply (belt and braces)
    lead = session.get(Lead, match.lead_id)
    if lead is None or not messages:
        return counts
    thread_id = _thread_for(session, account, match)
    record_manual = account.channel == "linkedin" and _send_only_lead(session, lead)
    for m in messages:
        if m.is_from_us:
            if record_manual and _record_person_outbound(
                session, account, lead, thread_id, m, clock=clock, job_id=job_id
            ):
                counts["by_person"] = counts.get("by_person", 0) + 1
                continue
            counts["echoes"] += 1  # our own outbound, already recorded by the send path
            continue
        if _already_stored(session, account.channel, m.message_id):
            counts["duplicates"] += 1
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
        counts["stored"] += 1
        t = session.get(Thread, thread_id) if thread_id else None
        if t is not None and (t.last_inbound_at is None or m.sent_at > t.last_inbound_at):
            t.last_inbound_at = m.sent_at
        record_event(
            session,
            entity_type="lead",
            entity_id=lead.id,
            type="message.received",
            actor_type="system",
            actor_id=actor_id,
            campaign_id=lead.campaign_id,
            payload={"message_id": msg.id, "channel": account.channel, "matched_by": match.matched_by},
            job_id=job_id,
            clock=clock,
        )
        process_inbound(session, lead=lead, message=msg, clock=clock, job_id=job_id)
        counts["replies"] += 1
    return counts


def detect_linkedin_connections(
    session: Any,
    account: SendingAccount,
    chats: list[Any],
    *,
    clock: Any,
    connected: list[Any] | None = None,
) -> int:
    """A new 1:1 LinkedIn chat with a lead we invited (connection note sent from THIS account) means the
    invitation was accepted → ``chat_sends.mark_linkedin_connected``. Foreign chats never count.

    With ``connected`` (a list) the newly connected contact points are appended to it and the planned
    LinkedIn message is NOT queued here: the caller queues it once the chats' new messages are stored, so a
    reply that came with the acceptance holds it (company lock)."""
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
                select(Message).where(
                    Message.contact_point_id == cp.id,
                    Message.sending_account_id == account.id,
                    Message.channel == "linkedin",
                    Message.direction == "out",
                    Message.linkedin_kind == "connection_note",
                    Message.status.in_(("sent", "delivered")),
                )
            ).first()
            if invited is not None:
                mark_linkedin_connected(session, cp, account, clock=clock, queue_followup=connected is None)
                if connected is not None:
                    connected.append(cp)
                marked += 1
                lead = session.get(Lead, invited.lead_id)
                if lead is not None and _send_only_lead(session, lead):
                    # send-only (owner, 12 Dec 2026): the rest of the company is held at once
                    from paralax.orchestrator.send_only import hold_company_now

                    hold_company_now(session, lead, clock)
    return marked


def poll_account(
    session: Any, account: SendingAccount, inbox: Any, *, clock: Any, job_id: str | None = None
) -> dict[str, int]:
    """Poll one chat account. Returns counts. Writes only through ``session``."""
    from paralax.adapters.capabilities.chat import filter_inbound
    from paralax.domain.mystery_shop import is_mystery_shop_account

    if is_mystery_shop_account(account):
        # locked (M1): the mystery-shop number's chats are research enquiries, never leads. They go to the
        # Proxy Researcher's whatsapp_enquiry method; nothing reaches process_inbound or the CM.
        from paralax.agents.proxy_researcher.methods.whatsapp_enquiry import poll_account as research_poll

        return research_poll(session, account, inbox, clock=clock, job_id=job_id)

    totals = {"chats": 0, "ours": 0, "ignored": 0, "stored": 0, "duplicates": 0, "echoes": 0, "replies": 0}
    ref = account.provider_account_ref
    if not ref:
        return totals

    # (1) first connect: everything already on the account is foreign, before ANY inbound processing
    snap = ensure_foreign_snapshot(session, account, inbox, clock=clock, job_id=job_id)
    if snap is not None:
        totals["snapshotted"] = snap

    # (2) only our chats
    pages = LINKEDIN_MAX_CHAT_PAGES if account.channel == "linkedin" else MAX_CHAT_PAGES
    chats = [c for c in _list_all_chats(inbox, ref, max_pages=pages) if c.channel == account.channel]
    totals["chats"] = len(chats)
    for c in chats:
        if not c.account_id:
            c.account_id = ref  # the chat came from this account; filter_inbound uses it
    connected: list[Any] = []
    if account.channel == "linkedin":
        totals["connections"] = detect_linkedin_connections(
            session, account, chats, clock=clock, connected=connected
        )
    matches = filter_inbound(session, chats)
    totals["ours"] = len(matches)
    totals["ignored"] = len(chats) - len(matches)

    cfg = dict(account.config or {})
    cursors: dict[str, str] = dict(cfg.get(CURSOR_KEY) or {})

    # (3) new messages on our chats
    for match in matches:
        chat_id = match.chat.chat_id
        since = _parse(cursors.get(chat_id))
        messages = _list_messages(inbox, chat_id, since, ref)
        if not messages:
            continue
        counts = store_chat_messages(
            session, account, match, messages, clock=clock, job_id=job_id, actor_id="chat_poll"
        )
        for k in ("stored", "duplicates", "echoes", "replies"):
            totals[k] += counts[k]
        if counts.get("by_person"):
            totals["by_person"] = totals.get("by_person", 0) + counts["by_person"]
        latest = max([m.sent_at for m in messages] + ([since] if since is not None else []))
        cursors[chat_id] = latest.isoformat()

    cfg[CURSOR_KEY] = cursors
    account.config = cfg
    session.flush()

    # (3b) LinkedIn: an accepted invite queues the planned LinkedIn message, now that a reply that came
    # with the acceptance is stored (a reply anywhere at the company holds it)
    if connected:
        from paralax.orchestrator.chat_sends import queue_post_accept_messages

        totals["post_accept_drafts"] = sum(
            len(queue_post_accept_messages(session, cp, clock=clock)) for cp in connected
        )

    # (4) testing mode: what the owner types in the test chat is a reply from the company last "messaged"
    if account.channel == "whatsapp":
        from paralax.orchestrator import sandbox

        for k, v in sandbox.process_owner_replies(
            session, account, inbox, chats, clock=clock, job_id=job_id
        ).items():
            totals[k] = v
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
    from paralax.services.account_controls import owner_paused

    for account in list(accounts):
        if not account.provider_account_ref:
            continue
        if owner_paused(account):
            continue  # the owner paused it: no inbox checks at all (owner, 2 Dec 2026)
        if account.channel == "linkedin" and not linkedin_poll_due(account, clock.now()):
            continue
        try:
            with session.begin_nested():
                counts = poll_account(session, account, inbox_for(account), clock=clock, job_id=job_id)
            if account.channel == "linkedin" and "snapshotted" not in counts:
                # the one-time first-connect snapshot doesn't start the 15-minute clock
                stamp = clock.now().isoformat(timespec="seconds")
                account.health = {**(account.health or {}), LAST_POLL_KEY: stamp}
        except Exception as exc:  # noqa: BLE001 - one bad account must not stop the others
            log.warning(
                "chat poll failed for %s (%s): %s: %s",
                account.id,
                account.channel,
                type(exc).__name__,
                str(exc)[:200],
            )
            totals["failed"] += 1
            continue
        totals["accounts"] += 1
        for k, v in counts.items():
            totals[k] = totals.get(k, 0) + v
    return totals


@handler("chat.poll")
def handle_chat_poll(ctx: JobContext, job: Any) -> dict[str, Any]:
    return poll_chats(ctx.session, ctx.clock, job_id=job.id)
