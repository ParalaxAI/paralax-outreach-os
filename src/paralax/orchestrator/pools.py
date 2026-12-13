"""Account pools: pick the sending account for a message (decisions #13/#14, guardrail 6).

The healthiest account with spare capacity wins. Capacity today = min(the account's current adaptive
volume, its domain's current volume share, the platform-reported daily limit) minus what it already sent
today (in the account's time zone). Accounts that are resting, paused, suspended, banned or retired, in a
pool paused for review, or whose subscription isn't active are never chosen. A banned account's threads are
never moved (the health gate also blocks that); a lead already in a thread keeps its account if it's usable.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.db.models import AccountPool, Campaign, Message, SendingAccount, SendingDomain, Thread

if TYPE_CHECKING:
    from paralax.services.campaign_limits import AccountLimits

USABLE = ("active", "warming")
SENT = ("sent", "delivered")


@dataclass(frozen=True)
class Choice:
    account: SendingAccount
    headroom: int


def _day_window(now: datetime, tz: str) -> tuple[datetime, datetime]:
    try:
        zone = ZoneInfo(tz or "Asia/Dubai")
    except Exception:  # noqa: BLE001
        zone = ZoneInfo("Asia/Dubai")
    local = now.astimezone(zone)
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(now.tzinfo), (start + timedelta(days=1)).astimezone(now.tzinfo)


def sent_today(session: Session, account: SendingAccount, now: datetime) -> int:
    start, end = _day_window(now, account.timezone)
    return int(
        session.scalar(
            select(func.count(Message.id)).where(
                Message.sending_account_id == account.id,
                Message.status.in_(SENT),
                Message.sent_at >= start,
                Message.sent_at < end,
            )
        )
        or 0
    )


def _domain_sent_today(session: Session, domain_id: str, now: datetime, tz: str) -> int:
    start, end = _day_window(now, tz)
    return int(
        session.scalar(
            select(func.count(Message.id))
            .join(SendingAccount, SendingAccount.id == Message.sending_account_id)
            .where(
                SendingAccount.domain_id == domain_id,
                Message.status.in_(SENT),
                Message.sent_at >= start,
                Message.sent_at < end,
            )
        )
        or 0
    )


def headroom(
    session: Session,
    account: SendingAccount,
    now: datetime,
    *,
    new_chat: bool = False,
    limits: AccountLimits | None = None,
) -> int:
    """Sends this account may still make today. ``new_chat=True`` (a WhatsApp first touch) also applies the
    new-number warm-up cap (``orchestrator.warmup``, owner decision 10 Nov 2026). ``limits``: the account's
    limits already resolved for ``now`` (``services.campaign_limits.account_limits``; None = resolve here).
    The day's count is over every campaign on the account."""
    if account.status not in USABLE or (account.subscription_status or "") != "active":  # as the health gate
        return 0
    if account.rested_until is not None and account.rested_until > now:
        return 0
    pool = session.get(AccountPool, account.pool_id)
    if pool is None or pool.status != "active":
        return 0
    roles = (account.config or {}).get("roles")
    from paralax.domain.mystery_shop import is_mystery_shop_account
    from paralax.orchestrator import sandbox

    # testing mode with one number (owner, 10 Nov): the mystery-shop number may carry the sandbox's redirected
    # messages, which go only to the owner's own phone
    sandboxed = bool(
        account.channel == "whatsapp" and is_mystery_shop_account(account) and sandbox.active_number(session)
    )
    if isinstance(roles, list | tuple) and roles and "send" not in roles and not sandboxed:
        return 0  # a reader / number-checker account never sends
    if is_mystery_shop_account(account) and not sandboxed:
        return 0  # locked (M1): the mystery-shop number is never picked for outreach, whatever its roles
    from paralax.domain.never_send import is_never_send

    if is_never_send(account.address):
        return 0  # PARALAX_NEVER_SEND_FROM (e.g. the DubiCars number): never sends for Paralax
    from paralax.domain.never_send import is_test_sender_on_server

    if is_test_sender_on_server(account.provider):
        return 0  # a fake/seed account on the server reaches no one: never picked
    if limits is None:
        from paralax.services.campaign_limits import account_limits

        limits = account_limits(account, now)
    if account.channel == "email":
        from paralax.domain.never_send import is_never_send_email
        from paralax.services.email_inboxes import warming_until

        if is_never_send_email(account.address):
            return 0  # the main domain never sends (CO-020)
        if limits.mode == "warmup" and warming_until(account, now) is not None:
            return 0  # an inbox still warming up waits (CO-024), unless set to full sending (as the gate)
    used = sent_today(session, account, now)
    from paralax.orchestrator.linkedin_budget import daily_cap

    # the account's daily actions; a LinkedIn account in warm-up mode is held to its ramp
    room = max(0, daily_cap(account, now, limits=limits) - used)
    if account.channel == "linkedin":
        from paralax.orchestrator.linkedin_budget import actions_today

        room = max(0, room - actions_today(session, account, now))  # reads share the one budget
    daily_platform = (account.platform_limit or {}).get("daily")
    if account.channel == "email":
        from paralax.services.email_inboxes import platform_daily

        daily_platform = platform_daily(account)  # our own form's figure: gives way to the owner's (12 Dec)
    if isinstance(daily_platform, int | float):
        room = min(room, max(0, int(daily_platform) - used))
    if account.domain_id:
        dom = session.get(SendingDomain, account.domain_id)
        if dom is None or dom.status != "active":
            return 0
        from paralax.services.email_inboxes import domain_cap

        cap = domain_cap(session, dom, now)
        room = min(room, max(0, cap - _domain_sent_today(session, dom.id, now, account.timezone)))
    if new_chat and account.channel == "whatsapp" and room > 0:
        from paralax.orchestrator.warmup import new_chats_left

        room = min(room, new_chats_left(session, account, now, limits=limits))
    return room


def campaign_email_daily_target(session: Session, campaign_id: str) -> int | None:
    """The campaign's emails a day from its approved brief's "Emails a week" (owner, 29 Nov 2026): weekly / 7,
    rounded up (email also goes out at the weekend). None when the brief sets no number."""
    from paralax.db.models import Brief, Campaign

    campaign = session.get(Campaign, campaign_id)
    if campaign is None or not campaign.approved_brief_id:
        return None
    brief = session.get(Brief, campaign.approved_brief_id)
    try:
        weekly = int((brief.limits or {}).get("emails_per_week") or 0) if brief is not None else 0
    except (TypeError, ValueError):
        weekly = 0
    return -(-weekly // 7) if weekly > 0 else None


def campaign_emails_today(session: Session, campaign_id: str, now: datetime, tz: str) -> int:
    from paralax.db.models import Lead

    start, end = _day_window(now, tz)
    return int(
        session.scalar(
            select(func.count(Message.id))
            .join(Lead, Lead.id == Message.lead_id)
            .where(
                Lead.campaign_id == campaign_id,
                Message.channel == "email",
                Message.direction == "out",
                Message.status.in_(SENT),
                Message.sent_at >= start,
                Message.sent_at < end,
            )
        )
        or 0
    )


def campaign_email_room(session: Session, lead_id: str, now: datetime) -> int | None:
    """Emails the lead's campaign may still send today under its "Emails a week" number; None = no number."""
    from paralax.db.models import Campaign, Lead

    lead = session.get(Lead, lead_id)
    if lead is None:
        return None
    target = campaign_email_daily_target(session, lead.campaign_id)
    if target is None:
        return None
    campaign = session.get(Campaign, lead.campaign_id)
    tz = (campaign.timezone if campaign is not None else "") or "Asia/Dubai"
    return max(0, target - campaign_emails_today(session, lead.campaign_id, now, tz))


# a first message that used a slot: on its way or out (the health gate's counted statuses)
FIRST_COUNTED = ("sending", "sent", "delivered", "bounced")


def campaign_day_window(campaign: Campaign, now: datetime) -> tuple[datetime, datetime]:
    """Today in the campaign's time zone (Dubai when unset): the day its per-day share counts."""
    return _day_window(now, campaign.timezone or "Asia/Dubai")


def campaign_first_messages_today(
    session: Session,
    campaign: Campaign,
    channel: str,
    now: datetime,
    *,
    exclude_message_id: str | None = None,
) -> int:
    """First messages the campaign sent today on ``channel``, from any account: what its own per-day share
    (``campaign_limits.per_day``) counts. Only this campaign's sends count."""
    from paralax.db.models import Lead

    start, end = campaign_day_window(campaign, now)
    q = (
        select(func.count(Message.id))
        .join(Lead, Lead.id == Message.lead_id)
        .where(
            Lead.campaign_id == campaign.id,
            Message.channel == channel,
            Message.direction == "out",
            Message.is_first_touch.is_(True),
            Message.status.in_(FIRST_COUNTED),
            Message.sent_at >= start,
            Message.sent_at < end,
        )
    )
    if exclude_message_id is not None:
        q = q.where(Message.id != exclude_message_id)
    return int(session.scalar(q) or 0)


def campaign_share_reached(
    session: Session,
    campaign: Campaign | None,
    channel: str,
    now: datetime,
    *,
    exclude_message_id: str | None = None,
) -> bool:
    """Has the campaign sent its own first messages for today on ``channel``? False when it sets no share."""
    from paralax.services.campaign_limits import campaign_limits

    if campaign is None:
        return False
    share = campaign_limits(campaign).per_day.get(channel)
    if share is None:
        return False
    sent = campaign_first_messages_today(
        session, campaign, channel, now, exclude_message_id=exclude_message_id
    )
    return sent >= share


def choose_account(
    session: Session, *, channel: str, lead_id: str, now: datetime, new_chat: bool = False
) -> Choice | None:
    """The account for a lead's next send on ``channel``: its thread's account, else the one with the most
    room today. Each account's room uses its own limits (``services.campaign_limits``), shared by every
    campaign on it."""
    from paralax.orchestrator.waha_events import timelock_active
    from paralax.services.campaign_limits import account_limits

    # Continuity: a lead already in a thread stays on that thread's account while it is usable.
    thread = session.scalars(
        select(Thread)
        .where(Thread.lead_id == lead_id, Thread.channel == channel)
        .order_by(Thread.created_at.desc())
    ).first()
    if thread is not None and thread.sending_account_id:
        acc = session.get(SendingAccount, thread.sending_account_id)
        if acc is not None:
            room = headroom(session, acc, now, new_chat=new_chat, limits=account_limits(acc, now))
            if room > 0:
                return Choice(acc, room)
            # CO-014: a resting, paused or busy account's thread WAITS for it (no hop: it looks like rotation
            # spam and splits the conversation); a banned account's thread is never continued elsewhere.
            return None
    best: Choice | None = None
    for acc in session.scalars(select(SendingAccount).where(SendingAccount.channel == channel)):
        if timelock_active(acc, now):
            continue  # WhatsApp reach-out timelock: this number can't start NEW chats right now
        room = headroom(session, acc, now, new_chat=new_chat, limits=account_limits(acc, now))
        if room <= 0:
            continue
        if best is None or (room, -acc.risk_score) > (best.headroom, -best.account.risk_score):
            best = Choice(acc, room)
    return best
