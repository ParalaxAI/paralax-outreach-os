"""Gate 4, channel health: an active, non-resting account in an active pool, kill switches off, under its
adaptive daily volume and (hard) under the platform-reported limit; a banned account's threads are never
continued from another account. On LinkedIn the daily volume is the account's ONE activity budget: profile
reads and Sales Navigator searches (``account_actions``) count against it too (owner decision 2026-11-09)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select

from paralax.db.models import Message, SendingAccount, SendingDomain, Thread
from paralax.orchestrator.gates.base import GateBlock, SendContext, blocks

NAME = "health"

SENDABLE_ACCOUNT_STATUSES = frozenset({"active", "warming"})
# statuses that consumed a send slot today
COUNTED_STATUSES = ("sending", "sent", "delivered", "bounced")
# go_live_hold (owner, 10 Nov 2026): campaigns run (research, drafts, approvals) but no gated message
# reaches a real company until the owner releases it on Home; unlike "global" it never stops planning.
KNOWN_KILL_SCOPES = frozenset({"global", "channel", "account", "campaign", "pool", "go_live_hold"})


def day_window_utc(now: datetime, tz_name: str) -> tuple[datetime, datetime]:
    """[start, end) of the calendar day containing `now` in `tz_name`, as UTC datetimes."""
    tz = ZoneInfo(tz_name)
    local = now.astimezone(tz)
    start = datetime(local.year, local.month, local.day, tzinfo=tz)
    end = datetime.combine(start.date() + timedelta(days=1), start.time(), tzinfo=tz)
    return start.astimezone(UTC), end.astimezone(UTC)


def sent_count(
    session,
    *,
    start: datetime,
    end: datetime,
    account_id: str | None = None,
    domain_id: str | None = None,
    exclude_message_id: str | None = None,
) -> int:
    q = select(func.count(Message.id)).where(
        Message.direction == "out",
        Message.status.in_(COUNTED_STATUSES),
        Message.sent_at >= start,
        Message.sent_at < end,
    )
    if account_id is not None:
        q = q.where(Message.sending_account_id == account_id)
    if domain_id is not None:
        q = q.join(SendingAccount, SendingAccount.id == Message.sending_account_id).where(
            SendingAccount.domain_id == domain_id
        )
    if exclude_message_id is not None:
        q = q.where(Message.id != exclude_message_id)
    return int(session.scalar(q) or 0)


def _hold_reason(ctx: SendContext) -> str:
    """The go-live hold blocks a message, except a WhatsApp or email one that the testing-mode sandbox
    redirects to the owner's own number or address (``orchestrator.sandbox``); that one passes, up to the
    daily cap per channel."""
    from paralax.orchestrator import sandbox

    if ctx.message.channel == "whatsapp" and ctx.session is not None and sandbox.active_number(ctx.session):
        if sandbox.redirected_today(ctx.session, ctx.now) >= sandbox.MAX_PER_DAY:
            return "health:sandbox_daily_cap"
        return ""
    if ctx.message.channel == "email" and ctx.session is not None and sandbox.active_email(ctx.session):
        today = sandbox.redirected_today(ctx.session, ctx.now, actor_id=sandbox.EMAIL_ACTOR)
        if today >= sandbox.MAX_PER_DAY:
            return "health:sandbox_daily_cap"
        return ""
    return "health:go_live_hold"


def _kill_switch_hits(ctx: SendContext) -> list[str]:
    msg, sa, camp, pool = ctx.message, ctx.sending_account, ctx.campaign, ctx.pool
    out: list[str] = []
    for ks in ctx.kill_switches:
        if not ks.engaged:
            continue
        scope, ref = (ks.scope or "").lower(), ks.scope_ref or ""
        if scope not in KNOWN_KILL_SCOPES:
            out.append(f"health:kill_switch:{scope or 'unknown'}")
        elif scope == "go_live_hold":
            reason = _hold_reason(ctx)
            if reason:
                out.append(reason)
        elif (
            scope == "global"
            or (scope == "channel" and ref == msg.channel)
            or (scope == "account" and sa is not None and ref == sa.id)
            or (scope == "campaign" and camp is not None and ref == camp.id)
            or (scope == "pool" and pool is not None and ref == pool.id)
        ):
            out.append(f"health:kill_switch:{scope}")
    return out


def _email_auth_reasons(s, sa: SendingAccount, channel: str) -> list[str]:  # type: ignore[no-untyped-def]
    """CO-022: a real SMTP send needs its domain to publish SPF, DKIM and DMARC (``services.email_auth``
    checks them daily). Without them Gmail, Yahoo and Outlook put the mail in spam or refuse it. Fake and seed
    senders (tests, demos) reach no real mailbox and are not checked."""
    from paralax.adapters.impl.email_smtp import SMTP_PROVIDERS
    from paralax.domain.normalize import email_domain

    if channel != "email" or (sa.provider or "") not in SMTP_PROVIDERS:
        return []
    dom = s.get(SendingDomain, sa.domain_id) if sa.domain_id else None
    if dom is None:
        name = email_domain(sa.address or "")
        dom = s.scalars(select(SendingDomain).where(SendingDomain.domain == name)).first() if name else None
    if dom is None:
        return ["health:email_domain_not_set_up"]
    return [
        f"health:email_auth:{k}"
        for k, ok in (("spf", dom.spf_ok), ("dkim", dom.dkim_ok), ("dmarc", dom.dmarc_ok))
        if not ok
    ]


def check(ctx: SendContext) -> list[GateBlock]:
    r: list[str] = []
    msg, sa, pool = ctx.message, ctx.sending_account, ctx.pool
    r += _kill_switch_hits(ctx)
    if sa is None:
        return blocks(NAME, [*r, "health:no_sending_account"])
    if ctx.session is None:
        return blocks(NAME, [*r, "health:no_session"])
    s = ctx.session
    if sa.channel != msg.channel:
        r.append("health:account_channel_mismatch")
    roles = (sa.config or {}).get("roles")
    from paralax.domain.mystery_shop import GATE_REASON as MYSTERY_SHOP_REASON
    from paralax.domain.mystery_shop import is_mystery_shop_account
    from paralax.orchestrator import sandbox

    # testing mode (owner, 10 Nov): with one number only, the mystery-shop number may deliver the sandbox's
    # redirected messages, which go to the owner's own phone and never to a company
    sandboxed = bool(is_mystery_shop_account(sa) and msg.channel == "whatsapp" and sandbox.active_number(s))
    if isinstance(roles, list | tuple) and roles and "send" not in roles and not sandboxed:
        r.append("health:account_not_for_sending")  # a read-only (reader) account never sends
    if is_mystery_shop_account(sa) and not sandboxed:
        r.append(MYSTERY_SHOP_REASON)  # locked (M1): the mystery-shop number never carries outreach
    from paralax.domain.never_send import GATE_REASON, is_never_send

    if is_never_send(sa.address):
        r.append(GATE_REASON)  # PARALAX_NEVER_SEND_FROM, e.g. the DubiCars number (locked rule)
    from paralax.domain.never_send import TEST_SENDER_REASON, is_test_sender_on_server

    if is_test_sender_on_server(sa.provider):
        r.append(TEST_SENDER_REASON)  # a fake/seed account on the server: the lead would look contacted
    # the account's owner-set limits (12 Dec 2026); unset = today's values
    from paralax.services.campaign_limits import account_limits

    limits = ctx.account_limits if ctx.account_limits is not None else account_limits(sa, ctx.now)
    if sa.channel == "email":
        from paralax.domain.never_send import EMAIL_GATE_REASON, is_never_send_email
        from paralax.services.email_inboxes import warming_until

        if is_never_send_email(sa.address):
            r.append(EMAIL_GATE_REASON)  # CO-020: never cold email from the company's main domain
        # CO-024: no cold email before the inbox's warm-up date, unless the owner set it to full sending
        until = warming_until(sa, ctx.now) if limits.mode == "warmup" else None
        if until is not None:
            r.append(f"health:email_warming_up_until:{until.isoformat()}")
    if msg.channel == "whatsapp":
        from paralax.orchestrator.waha_events import TIMELOCK_GATE_REASON, timelock_active

        new_chat = ctx.thread is None or not (ctx.thread.provider_thread_id or "")
        if new_chat and timelock_active(sa, ctx.now):
            r.append(TIMELOCK_GATE_REASON)  # WhatsApp restricts new contacts; replies in our chats still go
    if sa.status not in SENDABLE_ACCOUNT_STATUSES:
        r.append(f"health:account_{sa.status or 'unknown'}")
    if sa.rested_until is not None and sa.rested_until > ctx.now:
        r.append("health:account_resting")
    if (sa.subscription_status or "") != "active":
        r.append(f"health:subscription_{sa.subscription_status or 'unknown'}")
    if pool is None:
        r.append("health:pool_missing")
    else:
        if pool.status != "active":
            r.append(f"health:pool_{pool.status or 'unknown'}")
        if pool.channel != msg.channel:
            r.append("health:pool_channel_mismatch")

    # today's volume in the ACCOUNT's time zone (SQL COUNT)
    try:
        start, end = day_window_utc(ctx.now, sa.timezone or "")
    except (ZoneInfoNotFoundError, ValueError):
        r.append("health:account_timezone_invalid")
    else:
        today = sent_count(s, start=start, end=end, account_id=sa.id, exclude_message_id=msg.id)
        from paralax.orchestrator.linkedin_budget import daily_cap

        # every channel: the account's daily actions (owner-set, default its daily volume), never above the
        # daily volume while throttled or resting; a new LinkedIn account's warm-up holds it lower (2 Dec)
        volume = daily_cap(sa, ctx.now, limits=limits)
        if today >= volume:
            r.append("health:daily_volume_exhausted")
        elif sa.channel == "linkedin":
            # one daily activity budget: profile reads and Sales Navigator searches count too (CO-057 v1.2)
            from paralax.orchestrator.linkedin_budget import actions_today

            if today + actions_today(s, sa, ctx.now) >= volume:
                r.append("health:daily_activity_budget_exhausted")
        daily_cap = (sa.platform_limit or {}).get("daily")
        if sa.channel == "email":
            from paralax.services.email_inboxes import platform_daily

            daily_cap = platform_daily(sa)  # our own form's figure: gives way to the owner's (12 Dec 2026)
        if daily_cap is not None and today >= daily_cap:
            r.append("health:platform_daily_limit")
        if sa.domain_id:
            dom = s.get(SendingDomain, sa.domain_id)
            if dom is None:
                r.append("health:domain_missing")
            else:
                if dom.status != "active":
                    r.append(f"health:domain_{dom.status or 'unknown'}")
                from paralax.services.email_inboxes import domain_cap

                d_today = sent_count(s, start=start, end=end, domain_id=dom.id, exclude_message_id=msg.id)
                if d_today >= domain_cap(s, dom, ctx.now):
                    r.append("health:domain_daily_volume_exhausted")
    # the campaign's own first messages a day (its share of the account's day; final review, 13 Dec 2026):
    # counted from this campaign's sends only; the account's numbers above still cap the total
    if msg.is_first_touch and ctx.campaign is not None:
        from paralax.orchestrator.pools import campaign_share_reached

        if campaign_share_reached(s, ctx.campaign, msg.channel, ctx.now, exclude_message_id=msg.id):
            r.append("health:campaign_per_day_reached")
    r += _email_auth_reasons(s, sa, msg.channel)

    # Sales Navigator InMail (owner decision 2026-11-09): Priority 1 only, where a connection request isn't
    # suitable (the sender must say so; default = suitable, so no InMail), and only with credits left
    if msg.channel == "linkedin" and (ctx.linkedin_kind or "").lower() == "inmail":
        from paralax.orchestrator.linkedin_budget import inmail_reasons

        cc = ctx.campaign_company
        r += [
            f"health:{x}"
            for x in inmail_reasons(
                priority=cc.priority if cc is not None else None,
                account=sa,
                connection_request_suitable=bool(ctx.extras.get("connection_request_suitable", True)),
            )
        ]

    # never continue a banned account's threads from another account
    lead = ctx.lead
    if lead is not None:
        banned_threads = s.scalar(
            select(func.count(Thread.id))
            .join(SendingAccount, SendingAccount.id == Thread.sending_account_id)
            .where(
                Thread.lead_id == lead.id, Thread.channel == msg.channel, SendingAccount.status == "banned"
            )
        )
        banned_msgs = s.scalar(
            select(func.count(Message.id))
            .join(SendingAccount, SendingAccount.id == Message.sending_account_id)
            .where(
                Message.lead_id == lead.id,
                Message.channel == msg.channel,
                Message.id != msg.id,
                Message.direction == "out",
                Message.status.in_(COUNTED_STATUSES),
                SendingAccount.status == "banned",
            )
        )
        if banned_threads or banned_msgs:
            r.append("health:lead_thread_on_banned_account")

    # ---- WhatsApp new-number warm-up (owner decision 10 Nov 2026) — owned by orchestrator/warmup.py ----
    # first touches only: no new chats within 24 h of a (re)connect (both modes); week-1 cap 10/15 new chats a
    # day in warm-up; full sending (the account's limits, 12 Dec 2026) has no steps, hold or 50 ceiling
    if msg.channel == "whatsapp" and ctx.is_first_touch:
        from paralax.orchestrator.warmup import gate_reasons as warmup_reasons

        r += warmup_reasons(s, sa, msg, ctx.now, limits=limits)
    # ---- end warm-up block ----
    return blocks(NAME, r)
