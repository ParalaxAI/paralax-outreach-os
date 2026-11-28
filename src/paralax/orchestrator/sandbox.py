"""Testing-mode WhatsApp sandbox (owner, 10 Nov 2026): "start a campaign, the agents run everything,
and the messages land on my own phone".

While the go-live hold is on AND ``OWNER_TEST_WHATSAPP`` is set, a gated WhatsApp message is not blocked:
every gate runs on the REAL recipient exactly as in production (opt-out, evidence, target, compliance,
warm-up caps), and then the provider call is redirected to the owner's test number with a visible
"[TEST ...]" prefix saying which company it would have gone to. Nothing is ever sent to the company. Locked:
- the only possible destination is ``OWNER_TEST_WHATSAPP``;
- at most ``MAX_PER_DAY`` redirected messages per day (the gate blocks the rest: health:sandbox_daily_cap);
- mystery-shop enquiries are not redirected: they stay held (they ARE the contact with a company);
- our chat with the owner is not recorded as the company's thread, and replies in it are not leads.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.domain.normalize import normalize_phone

MAX_PER_DAY = 10
EVENT = "sandbox.redirected"
KIND = "whatsapp_sandbox"
DUBAI = ZoneInfo("Asia/Dubai")
# DEMO_ANYTIME: only ``paralax demo-whatsapp run`` sets this, in its own process, and only on a database in
# testing mode (it refuses otherwise): sending hours, weekends and Friday cut-offs are relaxed so the demo
# works at any time, because every message goes to the owner's own phone. Never read from .env or the
# environment.
DEMO_ANYTIME = False
_TEST_NUMBER: dict[str, str | None] = {
    "value": None
}  # tests set this; .env is never read under PARALAX_ENV=test


def set_test_number(number: str | None) -> None:
    _TEST_NUMBER["value"] = number


def owner_number() -> str | None:
    """The owner's test number (E.164) or None."""
    if os.environ.get("PARALAX_ENV", "") == "test":
        raw = _TEST_NUMBER["value"]
    else:
        from paralax.core.config import get_settings

        raw = getattr(get_settings(), "owner_test_whatsapp", "") or None
    return normalize_phone(raw) if raw else None


def active_number(session: Session) -> str | None:
    """The number messages are redirected to right now, or None (not in testing mode, or no test number)."""
    from paralax.services.ops import is_held

    return owner_number() if is_held(session) else None


def redirected_today(session: Session, now: datetime, *, actor_id: str = "sandbox") -> int:
    """Redirected messages today (Dubai day), per channel: WhatsApp redirects are recorded by "sandbox",
    email redirects by ``EMAIL_ACTOR``; each channel has its own ``MAX_PER_DAY``."""
    from paralax.db.models import Event

    start = now.astimezone(DUBAI).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
    return int(
        session.scalar(
            select(func.count(Event.id)).where(
                Event.type == EVENT, Event.actor_id == actor_id, Event.occurred_at >= start
            )
        )
        or 0
    )


# ------------------------------------------------------------------------------------------- email
# Same rules for email (owner, 28 Nov 2026): while the go-live hold is on AND ``OWNER_TEST_EMAIL`` is set, a
# gated email goes ONLY to that address, its subject starting "[TEST, not sent to <company>]". Every gate ran
# on the real recipient. No one-click unsubscribe link is sent (pressing it would suppress the real person).
# The redirect is recorded as ``EVENT`` by ``EMAIL_ACTOR``, so KPIs skip it like a WhatsApp test send; the
# owner's reply to a test email takes the normal reply path and is marked ``sandbox_owner_reply``.

EMAIL_ACTOR = "sandbox_email"
# tests set this; .env is never read under PARALAX_ENV=test
_TEST_EMAIL: dict[str, str | None] = {"value": None}


def set_test_email(address: str | None) -> None:
    _TEST_EMAIL["value"] = address


def owner_email() -> str | None:
    """The owner's test email address (lower case) or None."""
    if os.environ.get("PARALAX_ENV", "") == "test":
        raw = _TEST_EMAIL["value"]
    else:
        from paralax.core.config import get_settings

        raw = getattr(get_settings(), "owner_test_email", "") or None
    addr = (raw or "").strip().lower()
    return addr if addr.count("@") == 1 and "." in addr.split("@")[1] else None


def active_email(session: Session) -> str | None:
    """The address emails are redirected to right now, or None (not in testing mode, or no test address)."""
    from paralax.services.ops import is_held

    return owner_email() if is_held(session) else None


def prefix_for(session: Session, msg: Any) -> str:
    from paralax.db.models import CampaignCompany, Company, Lead

    lead = session.get(Lead, msg.lead_id) if msg.lead_id else None
    cc = session.get(CampaignCompany, lead.campaign_company_id) if lead is not None else None
    company = session.get(Company, cc.company_id) if cc is not None else None
    return f"[TEST, not sent to {company.name if company is not None else 'the company'}] "


# ------------------------------------------------------------------------------------------- replies


def process_owner_replies(
    session: Session, account: Any, inbox: Any, chats: list[Any], *, clock: Any, job_id: str | None = None
) -> dict[str, int]:
    """Testing mode: what the owner types in the test chat is treated as a reply from the company whose
    "[TEST, not sent to X]" message arrived last. It then takes the normal reply path (STOP, classification,
    drafts, tasks), and any answer is redirected back to the owner like every other message.

    The owner's chat is recorded as a foreign chat (it existed before the number was connected), so it never
    matches a lead the normal way; this is the one deliberate exception, and only while testing mode is on."""
    from paralax.db.events import record_event
    from paralax.db.models import Event, Lead, Message
    from paralax.orchestrator.inbound import process_inbound

    counts = {"owner_replies": 0, "sandbox_duplicates": 0, "sandbox_unattributed": 0}
    to = active_number(session)
    if not to or account.channel != "whatsapp":
        return counts
    chat = next((c for c in chats if not c.is_group and c.attendee_phone == to), None)
    if chat is None:
        return counts
    redirects = list(
        session.scalars(
            select(Event).where(Event.type == EVENT, Event.actor_id == "sandbox").order_by(Event.occurred_at)
        )
    )
    redirects = [e for e in redirects if (e.payload or {}).get("lead_id")]
    if not redirects:
        return counts
    cfg = dict(account.config or {})
    key = f"sandbox_cursor:{chat.chat_id}"
    first = redirects[0].occurred_at
    first = first if first.tzinfo else first.replace(tzinfo=UTC)
    since_raw = cfg.get(key)
    since = datetime.fromisoformat(since_raw) if since_raw else first
    try:
        messages = inbox.list_messages(chat.chat_id, since=since, account_id=account.provider_account_ref)
    except TypeError:  # a reader that takes no account id (one session per process)
        messages = inbox.list_messages(chat.chat_id, since=since)
    latest = since
    for m in sorted(messages, key=lambda x: x.sent_at):
        latest = max(latest, m.sent_at)
        if m.is_from_us or not (m.text or "").strip():
            continue
        already = session.scalars(
            select(Message.id).where(
                Message.channel == "whatsapp",
                Message.direction == "in",
                Message.provider_message_id == m.message_id,
            )
        ).first()
        if already is not None:
            counts["sandbox_duplicates"] += 1
            continue
        before = [
            e
            for e in redirects
            if (e.occurred_at if e.occurred_at.tzinfo else e.occurred_at.replace(tzinfo=UTC)) <= m.sent_at
        ]
        lead = session.get(Lead, (before[-1].payload or {}).get("lead_id")) if before else None
        if lead is None:
            counts["sandbox_unattributed"] += 1
            continue
        msg = Message(
            lead_id=lead.id,
            channel="whatsapp",
            direction="in",
            sending_account_id=account.id,
            body=m.text,
            provider_message_id=m.message_id,
            status="delivered",
            received_at=m.sent_at,
        )
        session.add(msg)
        session.flush()
        record_event(
            session,
            entity_type="lead",
            entity_id=lead.id,
            type="message.received",
            actor_type="system",
            actor_id="sandbox",
            campaign_id=lead.campaign_id,
            payload={"message_id": msg.id, "channel": "whatsapp", "matched_by": "sandbox_owner_reply"},
            job_id=job_id,
            clock=clock,
        )
        process_inbound(session, lead=lead, message=msg, clock=clock, job_id=job_id)
        counts["owner_replies"] += 1
    cfg[key] = latest.isoformat()
    account.config = cfg
    session.flush()
    return counts
