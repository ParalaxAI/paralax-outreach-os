"""Read-only: who got a first message and has not answered, and what is the sensible next step for each?

Today a lead that never replies simply stays "contacted" for ever: the Conversation Manager's nudges
only start after someone has replied. This lists the companies where we sent a first message at least N
working days ago and nobody at the company has written back, with a suggested next step. It changes
nothing and sends nothing.

The next step follows how the contact was made:
- a company-level contact (a general line or inbox): ask the company for the right person or number, in
  a short follow-up (which still needs your sample approval);
- a named person with another verified channel: try that channel;
- WhatsApp is already at the campaign's unanswered limit (two by default): no more there;
- otherwise: wait, then mark the lead cold.

Working days are the campaign's own days for the first message's channel when it sets them (campaign limits,
owner 12 Dec 2026), else Monday to Friday."""

from __future__ import annotations

from collections.abc import Collection
from datetime import date, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock, SystemClock
from paralax.db.models import Campaign, CampaignCompany, Company, ContactPoint, Lead, Message, Person

DUBAI = ZoneInfo("Asia/Dubai")
SENT = ("sent", "delivered")
DEFAULT_WORKING_DAYS = 5
WHATSAPP_UNANSWERED_CAP = 2  # the default; the campaign's ``whatsapp_max_unanswered`` decides
WORKING_DAYS = frozenset({0, 1, 2, 3, 4})
_NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}


def working_days_between(
    start: date,
    end: date,
    *,
    days: Collection[int] = WORKING_DAYS,
    holidays: Collection[tuple[int, int]] = (),
) -> int:
    """Working days (Monday-Friday unless ``days`` says otherwise) after ``start`` up to and including
    ``end``."""
    n, d = 0, start
    while d < end:
        d += timedelta(days=1)
        if d.weekday() in days and (d.month, d.day) not in holidays:
            n += 1
    return n


def silent_leads(
    session: Session,
    campaign_id: str,
    *,
    clock: Clock | None = None,
    working_days: int = DEFAULT_WORKING_DAYS,
) -> list[dict[str, Any]]:
    from paralax.services.campaign_limits import campaign_limits, hours_if_set

    today = (clock or SystemClock()).now().astimezone(DUBAI).date()
    campaign = session.get(Campaign, campaign_id)
    unanswered_cap = campaign_limits(campaign).whatsapp_max_unanswered
    leads = list(session.scalars(select(Lead).where(Lead.campaign_id == campaign_id)))
    by_company: dict[str, list[Lead]] = {}
    for lead in leads:
        by_company.setdefault(lead.campaign_company_id, []).append(lead)
    out: list[dict[str, Any]] = []
    for cc_id, group in by_company.items():
        ids = [x.id for x in group]
        msgs = list(session.scalars(select(Message).where(Message.lead_id.in_(ids))))
        if any(m.direction == "in" for m in msgs):
            continue  # someone at the company wrote back: that is the Conversation Manager's now
        sent = [m for m in msgs if m.direction == "out" and m.status in SENT and m.sent_at is not None]
        if not sent:
            continue
        first = min(sent, key=lambda m: m.sent_at)
        hours = hours_if_set(campaign, first.channel or "")
        silent_for = working_days_between(
            first.sent_at.astimezone(DUBAI).date(),
            today,
            days=hours.days if hours is not None else WORKING_DAYS,
            holidays=hours.holidays if hours is not None else (),
        )
        if silent_for < working_days:
            continue
        lead = next(x for x in group if x.id == first.lead_id)
        person = session.get(Person, lead.person_id)
        cc = session.get(CampaignCompany, cc_id)
        company = session.get(Company, cc.company_id) if cc is not None else None
        channel = first.channel
        unanswered = sum(1 for m in sent if m.channel == channel)
        others = sorted(
            {
                cp.channel
                for cp in session.scalars(
                    select(ContactPoint).where(
                        ContactPoint.person_id == lead.person_id,
                        ContactPoint.erased_at.is_(None),
                        ContactPoint.verification == "verified",
                    )
                )
                if cp.channel not in (channel, "phone")
            }
        )
        is_company = bool(person is not None and person.is_company_contact)
        if is_company:
            step = "Ask the company for the right person or number in a short follow-up (needs approval)."
        elif others:
            step = f"Try {others[0]}, which is verified for this person."
        elif channel == "whatsapp" and unanswered >= unanswered_cap:
            word = _NUMBER_WORDS.get(unanswered_cap, str(unanswered_cap))
            step = f"WhatsApp is at its {word}-unanswered limit. Wait, then mark the lead cold."
        else:
            step = "Wait a little longer, then mark the lead cold."
        out.append(
            {
                "company": company.name if company is not None else cc_id,
                "person": (person.full_name if person is not None and not is_company else "company contact"),
                "channel": channel,
                "first_message_sent": first.sent_at.astimezone(DUBAI).date().isoformat(),
                "working_days_silent": silent_for,
                "unanswered_messages": unanswered,
                "other_verified_channels": others,
                "suggested_next_step": step,
            }
        )
    out.sort(key=lambda r: -r["working_days_silent"])
    return out
