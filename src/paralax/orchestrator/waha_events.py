"""WAHA events: session status, the reach-out timelock and inbound messages, for webhooks and health checks.

Called by ``POST /webhooks/waha`` (``web/routes/webhooks.py``, HMAC-verified), by the "Connect a number" flow
(``web/routes/waha_connect.py``) and by ``account_health.check_provider``. Polling (``chat_poll``) stays as
the fallback for anything a webhook missed; both paths store through ``chat_poll.store_chat_messages`` and
deduplicate by the provider message id, so a message seen twice is stored once.

**Session status** (``session.status``):
- ``WORKING``: a number still being connected becomes ``active`` AFTER the first-connect foreign-chat snapshot
  (every chat already on the number is recorded as foreign and never adopted). A number we paused because of
  its session status is resumed. Nothing else is resumed automatically.
- ``SCAN_QR_CODE`` / ``FAILED`` / ``STOPPED`` / ``PASSKEY_*`` (logged out, needs the QR again, crashed): the
  account is ``paused`` + a critical alert (CO-058). While connecting, a QR status is expected: no alert.
- ``STARTING``: nothing.

**Reach-out timelock** (WAHA 2026.7, ``reachoutTimelock``): WhatsApp quietly stops this number from starting
NEW chats; the session stays WORKING and replies in existing chats still work. We record
``health["reachout_timelock_until"]``; the health gate then blocks new chats from the number
(``health:reachout_timelock``), the pool never picks it for a new lead, and a warning alert goes out. WAHA's
docs: never restart, log out or re-pair because of it.

**Inbound** (``message``): our own messages (``fromMe``) are skipped; group chats and every chat that isn't
ours (``filter_inbound``: DubiCars chats, chats that existed at first connect) store NOTHING. Ours are stored
and go through ``process_inbound`` (STOP -> suppressed everywhere; any reply -> Replied + company lock).
``message.ack`` marks our outbound message ``delivered`` once WhatsApp reports it reached the phone.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import Message, SendingAccount

log = logging.getLogger(__name__)

PROVIDER = "waha"
ACTOR = "waha"
TIMELOCK_KEY = "reachout_timelock_until"
TIMELOCK_GATE_REASON = "health:reachout_timelock"
TIMELOCK_DEFAULT_HOURS = 24  # when WhatsApp doesn't say when the timelock ends
PAUSED_BY_KEY = "paused_by_waha_status"
PAUSE_STATUSES = frozenset(
    {"SCAN_QR_CODE", "FAILED", "STOPPED", "PASSKEY_REQUIRED", "PASSKEY_CONFIRMATION_REQUIRED"}
)
ACK_DELIVERED = 2  # WAHA ack: -1 error, 0 pending, 1 server, 2 device, 3 read, 4 played


def _aware(dt: datetime, ref: datetime) -> datetime:
    return dt.replace(tzinfo=ref.tzinfo) if dt.tzinfo is None and ref.tzinfo is not None else dt


def timelock_active(account: SendingAccount, now: datetime) -> bool:
    raw = (account.health or {}).get(TIMELOCK_KEY)
    if not raw:
        return False
    try:
        until = datetime.fromisoformat(str(raw))
    except ValueError:
        return True  # unreadable: fail closed
    return _aware(until, now) > now


def _event(session: Any, account: SendingAccount, type_: str, payload: dict[str, Any], clock: Clock) -> None:
    record_event(
        session,
        entity_type="sending_account",
        entity_id=account.id,
        type=type_,
        actor_type="system",
        actor_id=ACTOR,
        payload=payload,
        clock=clock,
    )


def _label(account: SendingAccount) -> str:
    return f"WhatsApp number {account.display_name or account.address}"


def apply_timelock(
    session: Any,
    account: SendingAccount,
    *,
    active: bool,
    until: datetime | None,
    clock: Clock,
    notifier: Any = None,
) -> bool:
    """Record (or clear) the reach-out timelock. Returns True if anything changed."""

    now = clock.now()
    h = dict(account.health or {})
    key = f"account:{account.id}:timelock"
    if not active:
        if TIMELOCK_KEY not in h:
            return False
        h.pop(TIMELOCK_KEY, None)
        account.health = h
        _event(session, account, "account.reachout_timelock_cleared", {}, clock)
        from paralax.alerts.service import resolve_open

        resolve_open(session, key, clock=clock)
        return True
    end = until if until is not None and _aware(until, now) > now else None
    end = end or now + timedelta(hours=TIMELOCK_DEFAULT_HOURS)
    stamp = end.isoformat()
    if h.get(TIMELOCK_KEY) == stamp:
        return False
    h[TIMELOCK_KEY] = stamp
    account.health = h
    _event(session, account, "account.reachout_timelock", {"until": stamp}, clock)
    from paralax.alerts.service import raise_alert

    raise_alert(
        session,
        severity="warning",
        kind="account_timelock",
        dedupe_key=key,
        subject=f"{_label(account)}: WhatsApp is limiting new chats until {end:%Y-%m-%d %H:%M} UTC",
        message="No new chats are started from this number until then; replies in existing chats still go "
        "out. Do not restart, log out or re-link the number: that does not lift the limit.",
        clock=clock,
        notifier=notifier,
    )
    session.flush()
    return True


def find_account(session: Any, session_name: str) -> SendingAccount | None:
    if not session_name:
        return None
    return session.scalars(
        select(SendingAccount).where(
            SendingAccount.provider == PROVIDER,
            SendingAccount.channel == "whatsapp",
            SendingAccount.provider_account_ref == session_name,
        )
    ).first()


def apply_session_status(
    session: Any,
    account: SendingAccount,
    status: str,
    *,
    data: Any = None,
    clock: Clock,
    notifier: Any = None,
    inbox: Any = None,
) -> str:
    """Act on a WAHA session status. Returns what was done (for logs and tests)."""
    from paralax.orchestrator.account_health import pause_account

    status = (status or "").upper()
    now = clock.now()
    h = dict(account.health or {})
    h.update(waha_status=status, waha_status_at=now.isoformat(timespec="seconds"))
    account.health = h
    if account.status in ("banned", "retired"):
        return "ignored"

    if status == "WORKING":
        action = "working"
        if account.status == "connecting":
            if inbox is None:
                return "waiting_for_snapshot"  # never activate before the first-connect snapshot
            from paralax.orchestrator.chat_poll import ensure_foreign_snapshot

            ensure_foreign_snapshot(session, account, inbox, clock=clock, actor_id="waha_connect")
            account.status = "active"
            account.health = {**(account.health or {}), "connected_at": now.isoformat(timespec="seconds")}
            from paralax.orchestrator.warmup import record_connected

            # records "account.connected": starts the 24 h wait and the week-1 warm-up volume
            record_connected(session, account, clock=clock, actor_id=ACTOR)
            action = "connected"
        elif account.status == "paused" and (account.health or {}).get(PAUSED_BY_KEY):
            h = dict(account.health or {})
            was = h.pop(PAUSED_BY_KEY, None)
            account.health = h
            account.status = "active"
            _event(
                session, account, "account.resumed", {"reason": "WhatsApp session WORKING", "was": was}, clock
            )
            from paralax.alerts.service import resolve_open

            resolve_open(session, f"account:{account.id}:status", clock=clock)
            from paralax.orchestrator.warmup import record_connected

            record_connected(session, account, clock=clock, actor_id=ACTOR)  # a reconnect: 24 h wait again
            action = "resumed"
        if isinstance(data, dict):
            from paralax.adapters.impl.waha import timelock_until

            active, until = timelock_until(data)
            if active or "reachoutTimelock" in data or "isActive" in data:
                apply_timelock(session, account, active=active, until=until, clock=clock, notifier=notifier)
        session.flush()
        return action

    if status in PAUSE_STATUSES:
        if account.status == "connecting":
            return "awaiting_scan"  # the admin is looking at the QR code: expected, no alert
        was_paused = account.status == "paused"
        pause_account(session, account, reason=f"WhatsApp session {status}", clock=clock, notifier=notifier)
        if not was_paused or (account.health or {}).get(PAUSED_BY_KEY):
            account.health = {**(account.health or {}), PAUSED_BY_KEY: status}
        session.flush()
        return "paused"
    return "noted"


# ------------------------------------------------------------------------------------------ webhook events


def handle_message(
    session: Any, account: SendingAccount, payload: dict[str, Any], *, waha: Any, clock: Clock
) -> dict:
    from paralax.adapters.capabilities.chat import ChatSummary, filter_inbound
    from paralax.adapters.impl.waha import G_US, parse_message
    from paralax.orchestrator.chat_poll import store_chat_messages

    if payload.get("fromMe"):
        return {"ignored": "from_me"}
    if account.status in ("banned", "retired", "connecting"):
        return {"ignored": f"account_{account.status}"}
    if not (account.health or {}).get("foreign_snapshot_at"):
        return {
            "ignored": "not_snapshotted"
        }  # the first-connect snapshot must come first; polling catches up
    chat_id = str(payload.get("from") or "")
    if not chat_id or chat_id.endswith(G_US):
        return {"ignored": "group_or_empty"}
    ref = account.provider_account_ref
    chat = waha.summary_for_inbound(ref, chat_id) if waha is not None else None
    if chat is None:
        chat = ChatSummary(chat_id=chat_id, account_id=ref, channel="whatsapp", attendee_provider_id=chat_id)
    message = parse_message(payload, chat_id)
    if message is None:
        return {"ignored": "unreadable"}
    from paralax.domain.mystery_shop import is_mystery_shop_account

    if is_mystery_shop_account(account):
        # locked (M1): the mystery-shop number's chats go to the research method, never to process_inbound
        from paralax.agents.proxy_researcher.methods.whatsapp_enquiry import route_inbound
        from paralax.db.models import ForeignThread

        foreign = session.scalars(
            select(ForeignThread.id).where(
                ForeignThread.channel == "whatsapp", ForeignThread.provider_thread_id == chat.chat_id
            )
        ).first()
        if foreign is not None:
            return {"ignored": "not_ours"}
        sender = waha.bound(ref) if waha is not None and hasattr(waha, "bound") else None
        got = route_inbound(session, account, chat, [message], clock=clock, sender=sender)
        return {"research_stored": got["stored"]} if got["stored"] else {"ignored": "not_ours"}
    matches = filter_inbound(session, [chat])
    if not matches:
        return {"ignored": "not_ours"}  # DubiCars / pre-existing / unknown chat: nothing stored
    return store_chat_messages(session, account, matches[0], [message], clock=clock, actor_id="waha_webhook")


def handle_ack(session: Any, account: SendingAccount, payload: dict[str, Any]) -> dict:
    mid = payload.get("id")
    if isinstance(mid, dict):
        mid = mid.get("_serialized") or mid.get("id")
    try:
        ack = int(payload.get("ack"))
    except (TypeError, ValueError):
        return {"ignored": "no_ack"}
    if not mid or ack < ACK_DELIVERED:
        return {"ignored": "not_delivered"}
    msg = session.scalars(
        select(Message).where(
            Message.provider_message_id == str(mid),
            Message.sending_account_id == account.id,
            Message.direction == "out",
        )
    ).first()
    if msg is None or msg.status != "sent":
        return {"delivered": 0}
    msg.status = "delivered"
    session.flush()
    return {"delivered": 1}


def handle_event(
    session: Any, event: dict[str, Any], *, waha: Any, clock: Clock, notifier: Any = None
) -> dict[str, Any]:
    """One verified WAHA webhook delivery. Idempotent: replays change nothing."""
    name = str(event.get("session") or "")
    kind = str(event.get("event") or "")
    payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
    account = find_account(session, name)
    if account is None:
        return {"ignored": "unknown_session"}
    if kind == "session.status":
        inbox = waha.bound(name) if waha is not None else None
        action = apply_session_status(
            session,
            account,
            str(payload.get("status") or ""),
            data=payload.get("data"),
            clock=clock,
            notifier=notifier,
            inbox=inbox,
        )
        return {"session_status": action}
    if kind == "message":
        return handle_message(session, account, payload, waha=waha, clock=clock)
    if kind == "message.ack":
        return handle_ack(session, account, payload)
    return {"ignored": f"event {kind or 'missing'}"}
