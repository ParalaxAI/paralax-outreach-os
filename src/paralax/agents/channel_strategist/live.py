"""Live inputs for one lead's channel plan, read from the database (the agent reads; it never writes here).

Evidence, ranked (CS-006): (1) our own results in this campaign: a channel whose Wilson 95% reply interval
lies wholly above every other channel's (each with >= the 200-send checkpoint); (2) proxy evidence about how
the company communicates (the Proxy Researcher's ``website_check`` finding of a WhatsApp click-to-chat link,
or a ``whatsapp_enquiry`` / ``email_enquiry`` it measured) and the person's own channel signal on their card;
(4) the SOP table. Capacity (CS-023, CS-024, CS-034): usable accounts per channel (status, subscription,
rest, pool not paused for review, no kill switch) and today's room (the account's daily volume minus what it
sent; WhatsApp also the warm-up new-chat cap; LinkedIn the CO-057 one budget). InMail (CO-056) through
``linkedin_budget.inmail_reasons``.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.agents.channel_strategist import engine as en
from paralax.db.models import (
    AccountPool,
    Brief,
    Campaign,
    CampaignCompany,
    Company,
    ContactPoint,
    Finding,
    KillSwitch,
    Lead,
    Message,
    Person,
    SendingAccount,
)

CP_CHANNEL = {"email": "email", "whatsapp": "whatsapp", "linkedin": "linkedin", "phone": "call"}
USABLE = frozenset({"active", "warming"})
BLOCKED_STATES = frozenset({"do_not_contact", "lost", "meeting_booked", "won"})


def brief_channels(session: Session, campaign: Campaign | None) -> list[str]:
    """The approved brief's ticked channels (empty = none ticked or no approved brief)."""
    if campaign is None or not campaign.approved_brief_id:
        return []
    brief = session.get(Brief, campaign.approved_brief_id)
    return [str(c) for c in ((brief.limits or {}).get("channels_allowed") or [])] if brief else []


def _calling_pack(session: Session, campaign: Campaign | None) -> dict[str, Any] | None:
    if campaign is None or not campaign.approved_brief_id:
        return None
    brief = session.get(Brief, campaign.approved_brief_id)
    pack = (brief.limits or {}).get("calling_pack") if brief else None
    return dict(pack) if isinstance(pack, Mapping) else None


def person_facts(session: Session, lead: Lead, person: Person, company: Company | None) -> en.PersonFacts:
    from paralax.domain.contacts import is_role_address
    from paralax.domain.suppression import is_suppressed

    card = dict(person.card or {})
    preferred = [str(card["primary_channel"])] if card.get("primary_channel") else []
    preferred += [str(c) for c in card.get("channel_plan") or [] if str(c) not in preferred]
    pf = en.PersonFacts(
        id=person.id,
        wave=int(lead.wave or 1),
        title=person.title or "",
        role=lead.buying_role or "",
        is_company_contact=bool(person.is_company_contact),
        company_id=person.company_id,
        preferred=[c for c in preferred if c in en.SOP_ORDER],
        connection_request_suitable=bool(card.get("connection_request_suitable", True)),
    )
    hits = is_suppressed(session, person_id=person.id, company_id=company.id if company else None)
    if hits or lead.state in BLOCKED_STATES or person.erased_at is not None:
        pf.dnc = True
        pf.dnc_reasons = hits or [f"lead_state:{lead.state}" if person.erased_at is None else "erased"]
    rows = session.scalars(
        select(ContactPoint).where(ContactPoint.person_id == person.id, ContactPoint.erased_at.is_(None))
    ).all()
    for cp in rows:
        ch = CP_CHANNEL.get(cp.channel)
        if ch is None or cp.verification == "failed":
            continue
        det = en.Detail(
            channel=ch,
            state="verified" if cp.verification == "verified" else "unverified",
            value=cp.value_normalized,
            contact_point_id=cp.id,
            source=cp.source or "",
            publicly_listed=bool(cp.publicly_listed),
            role_address=ch == "email" and is_role_address(cp.value_normalized),
            status_text=str((cp.details or {}).get("reason") or cp.verification),
            provider_ref=cp.provider_ref or "",
            key=en.needs_detail(ch, {"whatsapp_cold_first_touch": True}),
        )
        if ch == "linkedin" and det.verified and not det.provider_ref:
            det.state = "unverified"  # sends are addressed to the provider id (Contact Finder acceptance)
            det.status_text = "no_provider_id"
        det.suppressed = bool(is_suppressed(session, contact_values=[(cp.channel, cp.value_normalized)]))
        pf.details.append(det)
    return pf


def _kill_switched(session: Session, channel: str, campaign_id: str, account: SendingAccount) -> bool:
    for ks in session.scalars(select(KillSwitch).where(KillSwitch.engaged.is_(True))):
        scope, ref = (ks.scope or "").lower(), ks.scope_ref or ""
        if (
            scope == "global"
            or (scope == "channel" and ref == channel)
            or (scope == "campaign" and ref == campaign_id)
            or (scope == "pool" and ref == account.pool_id)
            or (scope == "account" and ref == account.id)
        ):
            return True
    return False


def capacity(session: Session, campaign_id: str, now: datetime) -> dict[str, en.Capacity]:
    """Per channel: usable healthy accounts and today's room (CS-023); a pool paused for review holds the
    channel (CS-024, CS-034)."""
    from paralax.orchestrator.gates.health import day_window_utc, sent_count

    out: dict[str, en.Capacity] = {}
    for ch in ("email", "whatsapp", "linkedin"):
        accounts = session.scalars(select(SendingAccount).where(SendingAccount.channel == ch)).all()
        cap = en.Capacity()
        paused = 0
        switched = 0
        for acc in accounts:
            pool = session.get(AccountPool, acc.pool_id)
            if pool is not None and pool.campaign_id not in (None, campaign_id):
                continue
            if pool is None or pool.status != "active":
                paused += 1
                continue
            if acc.status not in USABLE or (acc.subscription_status or "active") != "active":
                continue
            if acc.rested_until is not None and _aware(acc.rested_until) > now:
                continue
            if _kill_switched(session, ch, campaign_id, acc):
                switched += 1
                continue
            cap.usable_accounts += 1
            start, end = day_window_utc(now, acc.timezone or "Asia/Dubai")
            room = max(
                0,
                int(acc.current_daily_volume or 0)
                - sent_count(session, start=start, end=end, account_id=acc.id),
            )
            if ch == "whatsapp":
                from paralax.orchestrator.warmup import new_chats_left

                room = min(room, new_chats_left(session, acc, now))
            if ch == "linkedin":
                from paralax.orchestrator.linkedin_budget import account_room

                room = min(room, account_room(session, acc, now).budget_left)
            cap.room_today += room
        if not cap.usable_accounts and paused:
            cap.held_reason = "pool_paused_for_review"
        elif not cap.usable_accounts and switched:
            cap.held_reason = "kill_switch"
        if cap.usable_accounts and cap.room_today <= 0:
            cap.notes.append("no room today: the send planner rolls first touches to the next allowed day")
        out[ch] = cap
    return out


def _aware(dt: datetime) -> datetime:
    from datetime import UTC

    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def own_data(session: Session, campaign_id: str, d: Any) -> tuple[list[str], str]:
    """Level 1 (CS-006, CS-032): a channel whose reply interval lies wholly above every other channel's,
    each past the checkpoint. Replies = distinct leads that wrote back on the channel."""
    every = int(d.get("replan.checkpoint_sends_per_channel") or 200)
    stats: dict[str, tuple[int, int]] = {}
    for ch in en.SOP_ORDER:
        sends = int(
            session.scalar(
                select(func.count(Message.id))
                .join(Lead, Lead.id == Message.lead_id)
                .where(
                    Lead.campaign_id == campaign_id,
                    Message.channel == ch,
                    Message.direction == "out",
                    Message.status.in_(("sent", "delivered")),
                )
            )
            or 0
        )
        if sends < every:
            continue
        replies = int(
            session.scalar(
                select(func.count(func.distinct(Message.lead_id)))
                .join(Lead, Lead.id == Message.lead_id)
                .where(Lead.campaign_id == campaign_id, Message.channel == ch, Message.direction == "in")
            )
            or 0
        )
        stats[ch] = (min(replies, sends), sends)
    if len(stats) < 2:
        return [], ""
    iv = {ch: en.wilson(k, n) for ch, (k, n) in stats.items()}
    for ch, (lo, _hi) in iv.items():
        if all(lo > other[1] for o, other in iv.items() if o != ch):
            k, n = stats[ch]
            return [ch], f"our own results: {ch} {k}/{n} replies, interval above every other channel"
    return [], ""


def proxy_evidence(session: Session, campaign_id: str, company_id: str) -> tuple[list[str], list[str], str]:
    """Level 2 (CS-006, CS-008): how this company communicates, from the Proxy Researcher's findings."""
    rows = session.scalars(
        select(Finding).where(Finding.company_id == company_id).order_by(Finding.observed_at.desc())
    ).all()
    order: list[str] = []
    ids: list[str] = []
    texts: list[str] = []
    for f in rows:
        if f.campaign_id not in (None, campaign_id):
            continue
        ch = None
        if (
            f.method == "website_check"
            and f.metric_key == "whatsapp_click_to_chat"
            and (f.value_num or 0) >= 1
        ):
            ch = "whatsapp"
        elif f.method == "whatsapp_enquiry":
            ch = "whatsapp"
        elif f.method == "email_enquiry":
            ch = "email"
        if ch:
            ids.append(f.id)
            texts.append(f"{f.method}/{f.metric_key or 'enquiry'}")
            if ch not in order:
                order.append(ch)
    return order, ids, ", ".join(texts[:3])


def plan_inputs(
    session: Session, lead: Lead, now: datetime, d: Any
) -> tuple[en.PersonFacts, en.PlanInputs, dict[str, Any]]:
    from paralax.compliance.base import get_pack
    from paralax.services.campaign_options import campaign_options

    campaign = session.get(Campaign, lead.campaign_id)
    cc = session.get(CampaignCompany, lead.campaign_company_id)
    company = session.get(Company, cc.company_id) if cc is not None else None
    person = session.get_one(Person, lead.person_id)
    switches = campaign_options(campaign)
    allowed = brief_channels(session, campaign)
    pf = person_facts(session, lead, person, company)
    level, ids, text = 4, [], ""
    order, own_text = own_data(session, lead.campaign_id, d)
    if order:
        level, text = 1, own_text
    elif company is not None:
        order, ids, text = proxy_evidence(session, lead.campaign_id, company.id)
        if order:
            level = 2
    if company is not None and not order and int((company.size_signals or {}).get("branches") or 0) >= 5:
        order, text = ["email"], "a multi-branch group: corporate inboxes (CS-010, SOP table)"
    pi = en.PlanInputs(
        switches=switches,
        brief_channels=allowed,
        company_priority=cc.priority if cc is not None else None,
        calling_pack=_calling_pack(session, campaign),
        preferred_order=order,
        evidence_level=level,
        evidence_ids=ids,
        evidence_text=text,
        capacity=capacity(session, lead.campaign_id, now),
    )
    if "linkedin" in allowed and not pf.connection_request_suitable:
        from paralax.orchestrator.linkedin_budget import inmail_reasons

        acc = session.scalars(
            select(SendingAccount).where(
                SendingAccount.channel == "linkedin", SendingAccount.status.in_(USABLE)
            )
        ).first()
        pi.inmail_blocks = (
            inmail_reasons(priority=pi.company_priority, account=acc, connection_request_suitable=False)
            if acc is not None
            else None
        )
    country = (company.country if company is not None else "") or "AE"
    pack = get_pack(country)
    tz = str(
        ((getattr(pack, "rules", None) or {}).get("timezone"))
        or (campaign.timezone if campaign else "")
        or "Asia/Dubai"
    )
    meta = {
        "campaign": campaign,
        "campaign_company": cc,
        "company": company,
        "person": person,
        "timezone": tz,
        "owner_user_id": (cc.owner_user_id if cc is not None else None)
        or (campaign.owner_user_id if campaign else None),
        "company_paused": cc is not None and cc.company_lock_at is not None,
    }
    return pf, pi, meta
