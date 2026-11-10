"""Real WhatsApp test messages to the OWNER'S OWN PHONE only (owner, 10 Nov 2026: "only to my own phone").

`paralax whatsapp-test send --kind outreach|mystery-shop` sends one fixed test message from a connected,
dedicated Paralax number to ``OWNER_TEST_WHATSAPP`` (set in .env by the owner) and to nobody else; there is no
recipient argument. `paralax whatsapp-test replies` reads back what the owner answered in those chats.

Locked:
- the recipient is only ever OWNER_TEST_WHATSAPP; empty or invalid -> refused;
- outreach tests go from an ordinary sending number, mystery-shop tests only from the dedicated mystery-shop
  number (never the other way round), never from a never-send-from number or the recipient's own number;
- the owner's number must not be on the do-not-contact list (a STOP from it is honoured);
- nothing on Saturday or Sunday (decision L3); at most ``MAX_PER_DAY`` tests per number per day;
- the test chat is not a lead: inbound processing ignores it (no Conversation Manager, no enquiry), and the
  replies are only read back by this module.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.db.events import record_event
from paralax.domain.mystery_shop import account_roles, is_dedicated_mystery_shop, is_mystery_shop_account
from paralax.domain.normalize import normalize_phone

DUBAI = ZoneInfo("Asia/Dubai")
MAX_PER_DAY = 3
EVENT = "owner_test.sent"
KINDS = ("outreach", "mystery_shop")
TEXT = {
    "outreach": (
        "Paralax test from the outreach number. It went only to the owner's test number. "
        "Reply anything to check replies come back. Reply STOP to opt out."
    ),
    "mystery_shop": (
        "Paralax practice enquiry from the mystery-shop number (test, owner only): "
        "Hi, is the 2021 Toyota Land Cruiser GXR still available? What's the price?"
    ),
}


class OwnerTestRefused(Exception):
    """Why the test was not sent, in plain words."""


def owner_number(settings: Any) -> str:
    raw = str(getattr(settings, "owner_test_whatsapp", "") or "").strip()
    if not raw:
        raise OwnerTestRefused(
            "OWNER_TEST_WHATSAPP is not set in .env: add your own phone number there first"
        )
    e164 = normalize_phone(raw)
    if not e164:
        raise OwnerTestRefused("OWNER_TEST_WHATSAPP in .env is not a valid phone number")
    return e164


def _masked(e164: str) -> str:
    return f"…{e164[-4:]}"


def _usable(account: Any, kind: str) -> bool:
    if account.status not in ("active", "warming") or not account.provider_account_ref:
        return False
    if kind == "mystery_shop":
        return is_dedicated_mystery_shop(account)
    return not is_mystery_shop_account(account) and "send" in account_roles(account)


def choose_account(session: Session, kind: str) -> Any:
    from paralax.db.models import SendingAccount
    from paralax.domain.never_send import is_never_send

    rows = session.scalars(
        select(SendingAccount).where(SendingAccount.channel == "whatsapp").order_by(SendingAccount.created_at)
    ).all()
    for a in rows:
        if _usable(a, kind) and not is_never_send(a.address):
            return a
    what = "dedicated mystery-shop" if kind == "mystery_shop" else "outreach (sending)"
    raise OwnerTestRefused(
        f"no connected {what} WhatsApp number: connect one on Accounts, Connect a WhatsApp number"
    )


def _sent_today(session: Session, account_id: str, now: datetime) -> int:
    from paralax.db.models import Event

    start = now.astimezone(DUBAI).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
    return int(
        session.scalar(
            select(func.count(Event.id)).where(
                Event.type == EVENT,
                Event.entity_type == "sending_account",
                Event.entity_id == account_id,
                Event.occurred_at >= start,
            )
        )
        or 0
    )


def send(session: Session, *, kind: str, settings: Any, clock: Any, sender: Any = None) -> dict[str, Any]:
    """Send one fixed test message to the owner's own number. Raises OwnerTestRefused with the reason."""
    from paralax.domain.suppression import is_suppressed
    from paralax.orchestrator.chat_sends import chat_sender_for

    if kind not in KINDS:
        raise OwnerTestRefused(f"unknown test kind {kind!r}: use outreach or mystery_shop")
    to = owner_number(settings)
    now = clock.now()
    if now.astimezone(DUBAI).weekday() >= 5:
        raise OwnerTestRefused("weekend: nothing is sent on Saturday or Sunday (decision L3)")
    account = choose_account(session, kind)
    if normalize_phone(account.address) == to:
        raise OwnerTestRefused("the test number is the sending number itself")
    if is_suppressed(session, contact_values=[("whatsapp", to)]):
        raise OwnerTestRefused("your test number is on the do-not-contact list (it sent STOP)")
    if _sent_today(session, account.id, now) >= MAX_PER_DAY:
        raise OwnerTestRefused(f"already {MAX_PER_DAY} tests from this number today (protects a new number)")
    out = (sender or chat_sender_for(account)).start_chat(account.provider_account_ref, to, TEXT[kind])
    record_event(
        session,
        entity_type="sending_account",
        entity_id=account.id,
        type=EVENT,
        actor_type="user",
        actor_id="cli",
        payload={"kind": kind, "chat_id": out.chat_id, "message_id": out.message_id, "to": _masked(to)},
        clock=clock,
    )
    session.flush()
    return {
        "kind": kind,
        "account_id": account.id,
        "to": _masked(to),
        "chat_id": out.chat_id,
        "text": TEXT[kind],
    }


def replies(session: Session, *, clock: Any, sender: Any = None, days: int = 7) -> list[dict[str, Any]]:
    """The owner's answers in the test chats of the last ``days`` days (text only, oldest first)."""
    from paralax.db.models import Event, SendingAccount
    from paralax.orchestrator.chat_sends import chat_sender_for

    since = clock.now() - timedelta(days=days)
    out: list[dict[str, Any]] = []
    for ev in session.scalars(
        select(Event).where(Event.type == EVENT, Event.occurred_at >= since).order_by(Event.occurred_at)
    ):
        account = session.get(SendingAccount, ev.entity_id)
        chat_id = (ev.payload or {}).get("chat_id")
        if account is None or not chat_id:
            continue
        sent_at = ev.occurred_at if ev.occurred_at.tzinfo else ev.occurred_at.replace(tzinfo=UTC)
        reader = sender or chat_sender_for(account)
        try:
            msgs = reader.list_messages(chat_id, since=sent_at, account_id=account.provider_account_ref)
        except TypeError:  # a provider whose reader takes no account id (one session per process)
            msgs = reader.list_messages(chat_id, since=sent_at)
        for m in msgs:
            if getattr(m, "is_from_us", False):
                continue
            out.append(
                {
                    "kind": (ev.payload or {}).get("kind"),
                    "at": m.sent_at.astimezone(DUBAI).strftime("%a %d %b %H:%M"),
                    "text": m.text or "(voice note, photo or file: not opened)",
                }
            )
    return out
