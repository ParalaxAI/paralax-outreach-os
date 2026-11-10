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


def redirected_today(session: Session, now: datetime) -> int:
    from paralax.db.models import Event

    start = now.astimezone(DUBAI).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
    return int(
        session.scalar(select(func.count(Event.id)).where(Event.type == EVENT, Event.occurred_at >= start))
        or 0
    )


def prefix_for(session: Session, msg: Any) -> str:
    from paralax.db.models import CampaignCompany, Company, Lead

    lead = session.get(Lead, msg.lead_id) if msg.lead_id else None
    cc = session.get(CampaignCompany, lead.campaign_company_id) if lead is not None else None
    company = session.get(Company, cc.company_id) if cc is not None else None
    return f"[TEST, not sent to {company.name if company is not None else 'the company'}] "
