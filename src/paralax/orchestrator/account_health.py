"""Account health: provider status checks, platform limits, adaptive volume, resting and the pool pause.

Runs as job ``accounts.health`` every 15 minutes (Channel Operator playbook, ``agents/channel_operator``).

Per account, in order:
1. **Provider status** (chat accounts): ``account_status`` via the WhatsApp/LinkedIn sender. needs_reconnect,
   permissions, stopped, disconnected or not_found → account ``paused`` + a critical alert (CO-058 steps 1-2).
   ok → ``last_health_check_at`` recorded and ``platform_limit`` refreshed from ``platform_limit()`` (and
   ``account_limits(account_id)`` when the adapter has it).
2. **Ban / suspension** (signal ``banned`` / ``suspended``): status set, critical alert, the open threads are
   frozen and handed to a human (CO-004; the send gate and ``pools.choose_account`` never move them).
3. **Triggers** measured from data on the playbook's rolling windows and minimum samples (CO-009):
   email bounces (CO-030) and complaints (CO-031); WhatsApp blocks/reports (CO-042), warnings (CO-046),
   first-touch reply rate and two-unanswered share (CO-047); LinkedIn acceptance (CO-053) and warnings
   (CO-055). A throttle halves the volume, never below 5 (CO-010); a second trigger while throttled rests
   the account (CO-010 → CO-011); rests resume at half volume (CO-012).
4. **Clean days** (CO-027): one evaluation per local day.
5. **Raise**: NEVER automatic. After the clean-day criteria, a Gate 4 proposal (``volume.raise``, scoped to
   the account) via ``services.decisions.propose`` (CO-016; ramp steps CO-027/044/052). Approved proposals
   are applied here.
Per pool: a complaint spike (email ≥3 complaints / 7 d or a measurable rate ≥0.3 %; WhatsApp ≥3
blocks/reports / 7 d) → pool ``paused_for_review`` + critical alert; no accounts may be added (CO-005).

Signals the data model has no column for (complaints, blocks, reports, warnings, bans, LinkedIn
acceptance) are recorded with :func:`record_account_signal` / ``health["linkedin_acceptance"]`` by whoever
sees them (inbox classifier, send path, adapters, a human).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import AccountPool, Decision, Event, HumanTask, Message, SendingAccount, Thread
from paralax.orchestrator.handlers import JobContext, handler

log = logging.getLogger(__name__)

AGENT = "channel_operator"
RAISE_KEY = "volume.raise"
SIGNAL_EVENT = "account.signal"
SIGNAL_KINDS = ("complaint", "block", "report", "warning", "restriction", "banned", "suspended")
PAUSE_PROVIDER_STATUSES = ("needs_reconnect", "permissions", "stopped", "disconnected", "not_found")
STOPPED_STATUSES = ("paused", "suspended", "banned", "retired")
SENT = ("sent", "delivered", "bounced")
CHAT_SENDER_CAPABILITY = {"whatsapp": "whatsapp_sender", "linkedin": "linkedin_sender"}

# Fallbacks mirror agents/channel_operator/defaults.yaml (the file wins when it loads).
_FALLBACK: dict[str, Any] = {
    "throttle": {"cut_fraction": 0.5, "min_volume_after_cut": 5},
    "rest": {"default_hours": 24, "resume_fraction": 0.5, "resume_clean_days_before_ramp": 3},
    "clean_day": {"min_plan_fraction_sent": 0.8},
    "raise": {
        "min_clean_days": 14,
        "max_step_fraction": 0.25,
        "email": {"placement_min": 0.90, "placement_test_max_age_days": 7, "max_bounce_rate_30d": 0.02},
        "whatsapp": {"min_first_touch_reply_rate": 0.15},
        "linkedin": {"min_acceptance_rate_last_100": 0.40},
    },
    "measurement": {
        "bounce_window_days": 7,
        "bounce_min_sends_for_rate": 50,
        "complaint_min_sends_for_rate": 1000,
        "linkedin_acceptance_sample": 50,
        "whatsapp_reply_sample_first_touches": 40,
    },
    "email": {
        "inbox": {"ramp_step": 5, "ramp_clean_days_per_step": 3},
        "throttle": {
            "bounce_rate": 0.02,
            "bounce_count_fallback_7d": 3,
            "complaint_rate": 0.001,
            "complaint_count_domain_7d": 1,
        },
        "pause": {
            "bounce_rate": 0.05,
            "bounce_rest_hours": 48,
            "complaint_count_domain_7d": 2,
            "complaint_rest_hours": 72,
        },
        "pool": {"pause_complaint_count_7d": 3, "pause_complaint_rate": 0.003},
    },
    "whatsapp": {
        "number": {"ramp_start_new_chats_per_day": 5, "ramp_step": 5, "ramp_clean_days_per_step": 3},
        "throttle": {"first_touch_reply_rate_min": 0.10, "unanswered_two_share_max": 0.5},
        "rest": {
            "block_or_report_hours": 48,
            "blocks_reports_7d_for_long_rest": 2,
            "long_rest_days": 7,
            "after_warning_clears_hours": 72,
        },
        "pool": {"pause_blocks_reports_7d": 3},
    },
    "linkedin": {
        "account": {"ramp_start_invites_per_day": 5, "ramp_step": 5, "ramp_clean_days_per_step": 5},
        "throttle": {"acceptance_rate": 0.30, "throttled_invites_per_day": 10},
        "pause": {"acceptance_rate": 0.20, "acceptance_pause_days": 7},
        "rest": {"warning_extra_days": 7, "limit_block_default_days": 7},
    },
}


@lru_cache(maxsize=1)
def _defaults() -> dict[str, Any]:
    try:
        from paralax.agents.knowledge import KnowledgeBase

        return dict(KnowledgeBase.load(AGENT).defaults or {})
    except Exception:  # noqa: BLE001 - fall back to the mirrored values
        return {}


def setting(path: str) -> Any:
    """A dotted value from defaults.yaml, falling back to the mirrored value above."""
    for src in (_defaults(), _FALLBACK):
        node: Any = src
        for part in path.split("."):
            node = node.get(part) if isinstance(node, dict) else None
            if node is None:
                break
        if node is not None:
            return node
    raise KeyError(path)


# ------------------------------------------------------------------------------------------ signals


def record_account_signal(
    session: Any,
    account: SendingAccount,
    kind: str,
    *,
    clock: Clock,
    payload: dict[str, Any] | None = None,
    campaign_id: str | None = None,
    actor_id: str = "system",
) -> Event:
    """Record a health signal (complaint, block, report, warning, restriction, banned, suspended).

    Optional payload keys: ``platform_days`` (a stated restriction length), ``until`` (ISO end of a
    suspension), ``lead_id``.
    """
    if kind not in SIGNAL_KINDS:
        raise ValueError(f"unknown signal {kind!r}; use one of {SIGNAL_KINDS}")
    return record_event(
        session,
        entity_type="sending_account",
        entity_id=account.id,
        type=SIGNAL_EVENT,
        actor_type="system",
        actor_id=actor_id,
        campaign_id=campaign_id,
        payload={"kind": kind, **(payload or {})},
        clock=clock,
    )


def _signals(session: Any, account_ids: list[str], kinds: tuple[str, ...], since: datetime) -> list[Event]:
    if not account_ids:
        return []
    rows = session.scalars(
        select(Event).where(
            Event.entity_type == "sending_account",
            Event.entity_id.in_(account_ids),
            Event.type == SIGNAL_EVENT,
            Event.occurred_at >= since,
        )
    )
    return [e for e in rows if (e.payload or {}).get("kind") in kinds]


# ------------------------------------------------------------------------------------------ helpers


def _health(account: SendingAccount) -> dict[str, Any]:
    return dict(account.health or {})


def _event(session: Any, account: SendingAccount, type_: str, payload: dict[str, Any], clock: Clock) -> None:
    record_event(
        session,
        entity_type="sending_account",
        entity_id=account.id,
        type=type_,
        actor_type="agent",
        actor_id=AGENT,
        payload=payload,
        clock=clock,
    )


def _alert(
    session: Any,
    *,
    severity: str,
    kind: str,
    key: str,
    subject: str,
    message: str,
    clock: Clock,
    notifier: Any = None,
) -> None:
    from paralax.alerts.service import raise_alert

    raise_alert(
        session,
        severity=severity,
        kind=kind,
        dedupe_key=key,
        subject=subject,
        message=message,
        clock=clock,
        notifier=notifier,
    )


def _label(account: SendingAccount) -> str:
    return f"{account.channel} account {account.display_name or account.address}"


def cut_volume(current: int) -> int:
    """CO-010: half the current planned volume, rounded down, never below 5 (and never above current)."""
    floor_ = int(setting("throttle.min_volume_after_cut"))
    halved = int(current * float(setting("throttle.cut_fraction")))
    return min(int(current), max(floor_, halved))


def _sent_count(session: Any, account_id: str, since: datetime, until: datetime | None = None) -> int:
    q = select(func.count(Message.id)).where(
        Message.sending_account_id == account_id,
        Message.direction == "out",
        Message.status.in_(SENT),
        Message.sent_at >= since,
    )
    if until is not None:
        q = q.where(Message.sent_at < until)
    return int(session.scalar(q) or 0)


# ------------------------------------------------------------------------------------------ triggers


@dataclass
class Trigger:
    rule: str
    action: str  # throttle | rest
    key: str  # identity for idempotency; re-fires only when ``numerator`` grows
    numerator: int
    metrics: dict[str, Any] = field(default_factory=dict)
    rest_until: datetime | None = None
    throttle_to: int | None = None
    restart_volume: int | None = None  # after a restriction: restart from the ramp start (CO-012)


def email_triggers(session: Any, account: SendingAccount, now: datetime) -> list[Trigger]:
    out: list[Trigger] = []
    days = int(setting("measurement.bounce_window_days"))
    since = now - timedelta(days=days)
    sent = _sent_count(session, account.id, since)
    bounced = int(
        session.scalar(
            select(func.count(Message.id)).where(
                Message.sending_account_id == account.id,
                Message.direction == "out",
                Message.status == "bounced",
                Message.sent_at >= since,
            )
        )
        or 0
    )
    m = {"window": f"{days}d", "bounced": bounced, "sent": sent}
    if sent >= int(setting("measurement.bounce_min_sends_for_rate")):
        rate = bounced / sent
        m["rate"] = round(rate, 4)
        if rate >= float(setting("email.pause.bounce_rate")):
            hours = float(setting("email.pause.bounce_rest_hours"))
            out.append(
                Trigger("CO-030", "rest", "bounce_pause", bounced, m, rest_until=now + timedelta(hours=hours))
            )
        elif rate >= float(setting("email.throttle.bounce_rate")):
            out.append(Trigger("CO-030", "throttle", "bounce", bounced, m))
    elif bounced >= int(setting("email.throttle.bounce_count_fallback_7d")):
        out.append(Trigger("CO-030", "throttle", "bounce", bounced, m))

    complaints7 = _signals(session, [account.id], ("complaint",), now - timedelta(days=7))
    n7 = len(complaints7)
    cm = {"window": "7d", "complaints": n7}
    if n7 >= int(setting("email.pause.complaint_count_domain_7d")):
        hours = float(setting("email.pause.complaint_rest_hours"))
        out.append(
            Trigger("CO-031", "rest", "complaint_rest", n7, cm, rest_until=now + timedelta(hours=hours))
        )
    elif n7 >= int(setting("email.throttle.complaint_count_domain_7d")):
        out.append(Trigger("CO-031", "throttle", "complaint", n7, cm))
    else:
        sent30 = _sent_count(session, account.id, now - timedelta(days=30))
        if sent30 >= int(setting("measurement.complaint_min_sends_for_rate")):
            n30 = len(_signals(session, [account.id], ("complaint",), now - timedelta(days=30)))
            if n30 / sent30 >= float(setting("email.throttle.complaint_rate")):
                out.append(
                    Trigger(
                        "CO-031",
                        "throttle",
                        "complaint_rate",
                        n30,
                        {"window": "30d", "complaints": n30, "sent": sent30},
                    )
                )
    return out


def whatsapp_quality(session: Any, account: SendingAccount) -> dict[str, Any]:
    """CO-047: reply rate and two-unanswered share over the last N first touches from this number."""
    n = int(setting("measurement.whatsapp_reply_sample_first_touches"))
    firsts = list(
        session.scalars(
            select(Message)
            .where(
                Message.sending_account_id == account.id,
                Message.channel == "whatsapp",
                Message.direction == "out",
                Message.is_first_touch.is_(True),
                Message.status.in_(("sent", "delivered")),
            )
            .order_by(Message.sent_at.desc())
            .limit(n)
        )
    )
    replied = unanswered_two = 0
    for ft in firsts:
        got_reply = session.scalars(
            select(Message.id).where(
                Message.lead_id == ft.lead_id,
                Message.channel == "whatsapp",
                Message.direction == "in",
                Message.received_at >= ft.sent_at,
            )
        ).first()
        if got_reply is not None:
            replied += 1
            continue
        outs = session.scalar(
            select(func.count(Message.id)).where(
                Message.lead_id == ft.lead_id,
                Message.sending_account_id == account.id,
                Message.channel == "whatsapp",
                Message.direction == "out",
                Message.status.in_(("sent", "delivered")),
            )
        )
        if int(outs or 0) >= 2:
            unanswered_two += 1
    return {"first_touches": len(firsts), "replied": replied, "unanswered_two": unanswered_two, "sample": n}


def whatsapp_triggers(session: Any, account: SendingAccount, now: datetime) -> list[Trigger]:
    out: list[Trigger] = []
    br = sorted(
        _signals(session, [account.id], ("block", "report"), now - timedelta(days=7)),
        key=lambda e: e.occurred_at,
    )
    if len(br) >= int(setting("whatsapp.rest.blocks_reports_7d_for_long_rest")):
        days = float(setting("whatsapp.rest.long_rest_days"))
        out.append(
            Trigger(
                "CO-042",
                "rest",
                "block_report",
                len(br),
                {"window": "7d", "blocks_reports": len(br)},
                rest_until=br[-1].occurred_at + timedelta(days=days),
            )
        )
    elif br:
        hours = float(setting("whatsapp.rest.block_or_report_hours"))
        until = br[-1].occurred_at + timedelta(hours=hours)
        if until > now:
            out.append(
                Trigger(
                    "CO-042",
                    "rest",
                    "block_report",
                    len(br),
                    {"window": "7d", "blocks_reports": len(br)},
                    rest_until=until,
                )
            )
    warns = _signals(session, [account.id], ("warning", "restriction"), now - timedelta(days=30))
    if warns:
        last = max(warns, key=lambda e: e.occurred_at)
        hours = float(setting("whatsapp.rest.after_warning_clears_hours"))
        out.append(
            Trigger(
                "CO-046",
                "rest",
                "warning",
                len(warns),
                {"window": "30d", "warnings": len(warns)},
                rest_until=last.occurred_at + timedelta(hours=hours),
                restart_volume=int(setting("whatsapp.number.ramp_start_new_chats_per_day")),
            )
        )
    q = whatsapp_quality(session, account)
    if q["first_touches"] >= q["sample"]:
        rate = q["replied"] / q["first_touches"]
        m = {**q, "reply_rate": round(rate, 4)}
        if rate < float(setting("whatsapp.throttle.first_touch_reply_rate_min")):
            out.append(Trigger("CO-047", "throttle", "reply_rate", q["first_touches"] - q["replied"], m))
        elif q["unanswered_two"] / q["first_touches"] > float(
            setting("whatsapp.throttle.unanswered_two_share_max")
        ):
            out.append(Trigger("CO-047", "throttle", "unanswered_two", q["unanswered_two"], m))
    return out


def linkedin_acceptance(account: SendingAccount) -> tuple[int, int] | None:
    """(accepted, invited) over the last invitations at least 7 days old, when known.

    Written to ``health["linkedin_acceptance"] = {"accepted": a, "invited": n}`` by whoever can see
    invitation outcomes (the LinkedIn adapter / send path)."""
    rec = (account.health or {}).get("linkedin_acceptance")
    if not isinstance(rec, dict):
        return None
    try:
        return int(rec.get("accepted", 0)), int(rec.get("invited", 0))
    except (TypeError, ValueError):
        return None


def refresh_linkedin_acceptance(session: Any, account: SendingAccount, now: datetime) -> None:
    """Accepted / invited over this account's connection notes sent 7 to 90 days ago (owner, 2 Dec 2026: until
    now nothing wrote it, so the CO-053 throttle and pause never fired). Stored on ``health``."""
    from paralax.db.models import ContactPoint

    min_age = timedelta(days=int(setting("measurement.linkedin_acceptance_min_age_days")))
    base = (
        select(func.count(Message.id))
        .join(ContactPoint, ContactPoint.id == Message.contact_point_id)
        .where(
            Message.sending_account_id == account.id,
            Message.channel == "linkedin",
            Message.direction == "out",
            Message.linkedin_kind == "connection_note",
            Message.status.in_(SENT),
            Message.sent_at <= now - min_age,
            Message.sent_at >= now - timedelta(days=90),
        )
    )
    invited = int(session.scalar(base) or 0)
    if invited == 0:
        return  # nothing of ours to measure yet: keep any figure another source recorded
    accepted = int(session.scalar(base.where(ContactPoint.linkedin_connected_at.is_not(None))) or 0)
    record = {"accepted": accepted, "invited": invited}
    account.health = {**(account.health or {}), "linkedin_acceptance": record}


def linkedin_triggers(session: Any, account: SendingAccount, now: datetime) -> list[Trigger]:
    out: list[Trigger] = []
    if session is not None and getattr(session, "scalar", None) is not None:
        refresh_linkedin_acceptance(session, account, now)
    acc = linkedin_acceptance(account)
    if acc is not None:
        accepted, invited = acc
        if invited >= int(setting("measurement.linkedin_acceptance_sample")):
            rate = accepted / invited
            m = {"accepted": accepted, "invited": invited, "rate": round(rate, 4)}
            if rate < float(setting("linkedin.pause.acceptance_rate")):
                days = float(setting("linkedin.pause.acceptance_pause_days"))
                out.append(
                    Trigger(
                        "CO-053",
                        "rest",
                        "acceptance_pause",
                        invited - accepted,
                        m,
                        rest_until=now + timedelta(days=days),
                    )
                )
            elif rate < float(setting("linkedin.throttle.acceptance_rate")):
                to = int(setting("linkedin.throttle.throttled_invites_per_day"))
                out.append(Trigger("CO-053", "throttle", "acceptance", invited - accepted, m, throttle_to=to))
    warns = _signals(session, [account.id], ("warning", "restriction"), now - timedelta(days=30))
    if warns:
        last = max(warns, key=lambda e: e.occurred_at)
        stated = (last.payload or {}).get("platform_days")
        base = (
            float(stated)
            if isinstance(stated, int | float)
            else float(setting("linkedin.rest.limit_block_default_days"))
        )
        days = base + float(setting("linkedin.rest.warning_extra_days"))
        out.append(
            Trigger(
                "CO-055",
                "rest",
                "warning",
                len(warns),
                {"window": "30d", "warnings": len(warns), "platform_days": stated},
                rest_until=last.occurred_at + timedelta(days=days),
                restart_volume=int(setting("linkedin.account.ramp_start_invites_per_day")),
            )
        )
    return out


TRIGGERS: dict[str, Callable[[Any, SendingAccount, datetime], list[Trigger]]] = {
    "email": email_triggers,
    "whatsapp": whatsapp_triggers,
    "linkedin": linkedin_triggers,
}


# ------------------------------------------------------------------------------------------ actions


def throttle(session: Any, account: SendingAccount, trig: Trigger, *, clock: Clock) -> None:
    before = int(account.current_daily_volume)
    after = min(before, trig.throttle_to) if trig.throttle_to is not None else cut_volume(before)
    account.current_daily_volume = after
    h = _health(account)
    h.update(state="throttled", throttled_at=clock.now().isoformat(), clean_days=0)
    h.setdefault("pre_incident_volume", before)
    account.health = h
    _event(
        session,
        account,
        "account.throttled",
        {"rule": trig.rule, "trigger": trig.key, "from": before, "to": after, **trig.metrics},
        clock,
    )


def rest(session: Any, account: SendingAccount, trig: Trigger, *, clock: Clock, notifier: Any = None) -> None:
    now = clock.now()
    until = trig.rest_until or now + timedelta(hours=float(setting("rest.default_hours")))
    if account.rested_until is not None and account.rested_until > until:
        until = account.rested_until  # never shorten a rest
    before = int(account.current_daily_volume)
    h = _health(account)
    pre = int(h.get("pre_incident_volume") or before)
    if trig.restart_volume is not None:
        resume = min(before, trig.restart_volume)  # CO-012: after a restriction, restart from the ramp start
    else:
        resume = min(
            before,
            max(
                int(setting("throttle.min_volume_after_cut")),
                int(pre * float(setting("rest.resume_fraction"))),
            ),
        )
    account.rested_until = until
    account.current_daily_volume = resume
    h.update(state="resting", rested_at=now.isoformat(), pre_incident_volume=pre, clean_days=0)
    account.health = h
    payload = {
        "rule": trig.rule,
        "trigger": trig.key,
        "until": until.isoformat(),
        "from": before,
        "resume_at": resume,
        **trig.metrics,
    }
    _event(session, account, "account.rested", payload, clock)
    _alert(
        session,
        severity="warning",
        kind="account_rested",
        key=f"account:{account.id}:rest",
        subject=f"{_label(account)} is resting until {until:%Y-%m-%d %H:%M} UTC ({trig.rule})",
        message=f"Trigger {trig.key}: {trig.metrics}. Sends resume at {resume}/day.",
        clock=clock,
        notifier=notifier,
    )


def pause_account(
    session: Any, account: SendingAccount, *, reason: str, clock: Clock, notifier: Any = None
) -> None:
    """Provider says the account can't send: pause it and send a critical alert (CO-058 steps 1-2)."""
    if account.status not in STOPPED_STATUSES:
        prev = account.status
        account.status = "paused"
        _event(session, account, "account.paused", {"rule": "CO-058", "reason": reason, "from": prev}, clock)
    _alert(
        session,
        severity="critical",
        kind="account_disconnected",
        key=f"account:{account.id}:status",
        subject=f"{_label(account)} needs attention: {reason}",
        message=(
            "Sending from this account is paused. "
            + (
                "Reconnect the number on the dashboard (Accounts, Connect a number: scan the QR code); it "
                "resumes by itself once WhatsApp is connected again"
                if account.provider == "waha"
                else "Reconnect it in Unipile, then resume it on the dashboard"
            )
            + " (wait 24 h after reconnecting before outreach, CO-043)."
        ),
        clock=clock,
        notifier=notifier,
    )


def mark_banned(
    session: Any,
    account: SendingAccount,
    *,
    reason: str,
    clock: Clock,
    until: datetime | None = None,
    notifier: Any = None,
) -> list[str]:
    """Ban (no end time) or suspension (with ``until``): status set, critical alert, threads frozen and handed
    to a human (CO-004, IR-1). Returns the frozen leads. Their threads are never continued elsewhere."""
    status = "suspended" if until is not None else "banned"
    if account.status == status:
        return []
    account.status = status
    if until is not None:
        account.rested_until = until
    lead_ids = list(
        dict.fromkeys(session.scalars(select(Thread.lead_id).where(Thread.sending_account_id == account.id)))
    )
    h = _health(account)
    h.update(state=status, frozen_leads=len(lead_ids), banned_reason=reason)
    account.health = h
    _event(
        session,
        account,
        f"account.{status}",
        {
            "rule": "CO-004",
            "reason": reason,
            "until": until.isoformat() if until else None,
            "frozen_lead_ids": lead_ids,
        },
        clock,
    )
    _alert(
        session,
        severity="critical",
        kind="account_banned",
        key=f"account:{account.id}:banned",
        subject=f"{_label(account)} is {status}: {reason}",
        message=f"{len(lead_ids)} conversations are frozen. They will not be continued from another account "
        "or channel. A human decides each one.",
        clock=clock,
        notifier=notifier,
    )
    if lead_ids:
        session.add(
            HumanTask(
                kind="manual_review",
                reason=(
                    f"{_label(account)} is {status} ({reason}). Frozen leads (CO-004): {', '.join(lead_ids)}"
                ),
            )
        )
    session.flush()
    return lead_ids


class PoolPausedForReview(RuntimeError):
    pass


def ensure_pool_accepts_accounts(session: Any, pool_id: str) -> None:
    """CO-005 (locked): never answer a complaint spike by adding accounts. Call before adding one."""
    pool = session.get(AccountPool, pool_id)
    if pool is not None and pool.status == "paused_for_review":
        raise PoolPausedForReview(
            "This pool is paused for review after a complaint spike. Fix the messages first; adding accounts "
            "is not allowed until a human resumes the pool."
        )


def check_pool(session: Any, pool: AccountPool, *, clock: Clock, notifier: Any = None) -> bool:
    """Pool-wide complaint spike → ``paused_for_review`` (CO-005). Returns True when it paused the pool."""
    if pool.status != "active" or pool.channel not in ("email", "whatsapp"):
        return False
    now = clock.now()
    ids = list(session.scalars(select(SendingAccount.id).where(SendingAccount.pool_id == pool.id)))
    metrics: dict[str, Any] = {}
    spike = False
    if pool.channel == "email":
        n7 = len(_signals(session, ids, ("complaint",), now - timedelta(days=7)))
        metrics = {"window": "7d", "complaints": n7}
        spike = n7 >= int(setting("email.pool.pause_complaint_count_7d"))
        if not spike:
            sent30 = sum(_sent_count(session, i, now - timedelta(days=30)) for i in ids)
            if sent30 >= int(setting("measurement.complaint_min_sends_for_rate")):
                n30 = len(_signals(session, ids, ("complaint",), now - timedelta(days=30)))
                metrics = {"window": "30d", "complaints": n30, "sent": sent30}
                spike = n30 / sent30 >= float(setting("email.pool.pause_complaint_rate"))
    else:
        n7 = len(_signals(session, ids, ("block", "report"), now - timedelta(days=7)))
        metrics = {"window": "7d", "blocks_reports": n7}
        spike = n7 >= int(setting("whatsapp.pool.pause_blocks_reports_7d"))
    if not spike:
        return False
    pool.status = "paused_for_review"
    record_event(
        session,
        entity_type="account_pool",
        entity_id=pool.id,
        type="pool.paused_for_review",
        actor_type="agent",
        actor_id=AGENT,
        campaign_id=pool.campaign_id,
        payload={"rule": "CO-005", **metrics, "must_not": ["add_accounts", "rotate_new_accounts"]},
        clock=clock,
    )
    _alert(
        session,
        severity="critical",
        kind="pool_paused",
        key=f"pool:{pool.id}:spike",
        subject=f"{pool.channel} pool '{pool.name}' paused for review: complaint spike",
        message=f"{metrics}. All cold sends in this pool are stopped. Review the messages and targeting; "
        "do not add accounts. Resuming needs a human.",
        clock=clock,
        notifier=notifier,
    )
    session.flush()
    return True


# ------------------------------------------------------------------------------------------ evaluation


def evaluate_triggers(
    session: Any, account: SendingAccount, *, clock: Clock, notifier: Any = None
) -> list[str]:
    """Measure and act. Each trigger acts once per incident (re-fires only when its numerator grows)."""
    now = clock.now()
    h = _health(account)
    if h.get("state") == "resting" and (account.rested_until is None or account.rested_until <= now):
        h["state"] = "throttled"  # CO-012: back at half volume, on watch until 3 clean days
        account.health = h
        _event(
            session,
            account,
            "account.resumed",
            {"rule": "CO-012", "volume": account.current_daily_volume},
            clock,
        )
    fn = TRIGGERS.get(account.channel)
    triggers = fn(session, account, now) if fn else []
    fired: dict[str, int] = dict(_health(account).get("fired") or {})
    acted: list[str] = []
    for trig in triggers:
        if trig.key in fired and trig.numerator <= int(fired[trig.key]):
            continue
        fired[trig.key] = trig.numerator
        state = _health(account).get("state")
        if trig.action == "throttle" and state == "throttled":
            trig = Trigger(
                f"{trig.rule}+CO-010", "rest", trig.key, trig.numerator, trig.metrics
            )  # 2nd → rest
        if trig.action == "throttle" and state != "resting":
            throttle(session, account, trig, clock=clock)
        elif trig.action == "rest":
            rest(session, account, trig, clock=clock, notifier=notifier)
        acted.append(f"{trig.action}:{trig.rule}")
        h = _health(account)
        h["last_trigger_at"] = now.isoformat()
        account.health = h
    keys = {t.key for t in triggers}
    h = _health(account)
    h["fired"] = {k: v for k, v in fired.items() if k in keys}  # cleared conditions can fire again later
    account.health = h
    return acted


def _local_today(account: SendingAccount, now: datetime) -> date:
    try:
        return now.astimezone(ZoneInfo(account.timezone or "Asia/Dubai")).date()
    except Exception:  # noqa: BLE001
        return now.date()


def update_clean_days(session: Any, account: SendingAccount, *, clock: Clock) -> None:
    """CO-027: once per local day, judge yesterday. Clean = ≥80 % of plan sent and no trigger fired.
    Days with no sends (weekends, no demand) are not sending days and are skipped."""
    now = clock.now()
    today = _local_today(account, now)
    h = _health(account)
    if h.get("clean_day_checked") == today.isoformat():
        return
    h["clean_day_checked"] = today.isoformat()
    zone = ZoneInfo(account.timezone or "Asia/Dubai")
    y = today - timedelta(days=1)
    start = datetime(y.year, y.month, y.day, tzinfo=zone)
    sent = _sent_count(session, account.id, start, start + timedelta(days=1))
    if sent > 0:
        plan = max(1, int(account.current_daily_volume))
        trig_at = h.get("last_trigger_at")
        triggered = bool(trig_at) and datetime.fromisoformat(trig_at).astimezone(zone).date() >= y
        clean = sent >= plan * float(setting("clean_day.min_plan_fraction_sent")) and not triggered
        h["clean_days"] = int(h.get("clean_days", 0)) + 1 if clean else 0
        if (
            clean
            and h.get("state") == "throttled"
            and h["clean_days"] >= int(setting("rest.resume_clean_days_before_ramp"))
        ):
            h["state"] = "healthy"
            h.pop("pre_incident_volume", None)
    account.health = h


# ------------------------------------------------------------------------------------------ raise (Gate 4)


def _account_decisions(session: Any, account: SendingAccount, statuses: tuple[str, ...]) -> list[Decision]:
    rows = session.scalars(
        select(Decision).where(Decision.default_key == RAISE_KEY, Decision.status.in_(statuses))
    )
    return [d for d in rows if (d.scope_ref or {}).get("sending_account_id") == account.id]


def apply_approved_raises(session: Any, account: SendingAccount, *, clock: Clock) -> int:
    applied = 0
    h = _health(account)
    done = set(h.get("applied_raises") or [])
    for d in _account_decisions(session, account, ("approved",)):
        if d.id in done:
            continue
        val = d.proposed_value.get("daily_volume") if isinstance(d.proposed_value, dict) else d.proposed_value
        if not isinstance(val, int | float):
            continue
        before = account.current_daily_volume
        account.current_daily_volume = int(val)
        account.approved_raise_decision_id = d.id
        done.add(d.id)
        h = _health(account)
        h.update(applied_raises=sorted(done), clean_days=0)
        account.health = h
        _event(
            session,
            account,
            "account.volume_raised",
            {"rule": "CO-016", "decision_id": d.id, "from": before, "to": int(val)},
            clock,
        )
        applied += 1
    return applied


def raise_evidence(session: Any, account: SendingAccount, now: datetime) -> tuple[bool, dict[str, Any]]:
    """CO-016 channel evidence. Returns (ok, evidence quoted with numerators and denominators)."""
    ev: dict[str, Any] = {}
    month = now - timedelta(days=30)
    if account.channel == "email":
        sent = _sent_count(session, account.id, month)
        bounced = int(
            session.scalar(
                select(func.count(Message.id)).where(
                    Message.sending_account_id == account.id,
                    Message.status == "bounced",
                    Message.sent_at >= month,
                )
            )
            or 0
        )
        complaints = len(_signals(session, [account.id], ("complaint",), month))
        placement = (account.health or {}).get("placement") or {}
        p_rate, p_at = placement.get("rate"), placement.get("at")
        fresh = bool(p_at) and now - datetime.fromisoformat(p_at) <= timedelta(
            days=int(setting("raise.email.placement_test_max_age_days"))
        )
        ev = {"sent_30d": sent, "bounced_30d": bounced, "complaints_30d": complaints, "placement": placement}
        ok = (
            sent > 0
            and bounced / sent < float(setting("raise.email.max_bounce_rate_30d"))
            and complaints == 0
            and isinstance(p_rate, int | float)
            and p_rate >= float(setting("raise.email.placement_min"))
            and fresh
            and not (account.health or {}).get("blocklisted")
        )
        return ok, ev
    warnings = len(_signals(session, [account.id], ("warning", "restriction"), month))
    if account.channel == "whatsapp":
        br = len(_signals(session, [account.id], ("block", "report"), month))
        q = whatsapp_quality(session, account)
        rate = q["replied"] / q["first_touches"] if q["first_touches"] else 0.0
        ev = {"blocks_reports_30d": br, "warnings_30d": warnings, **q, "reply_rate": round(rate, 4)}
        ok = (
            br == 0
            and warnings == 0
            and q["first_touches"] >= q["sample"]
            and rate >= float(setting("raise.whatsapp.min_first_touch_reply_rate"))
        )
        return ok, ev
    acc = linkedin_acceptance(account)
    accepted, invited = acc if acc else (0, 0)
    rate = accepted / invited if invited else 0.0
    ev = {"accepted": accepted, "invited": invited, "acceptance": round(rate, 4), "warnings_30d": warnings}
    ok = (
        invited >= 100
        and rate >= float(setting("raise.linkedin.min_acceptance_rate_last_100"))
        and warnings == 0
    )
    return ok, ev


def _ramp(channel: str) -> tuple[int, int, str]:
    if channel == "email":
        return (
            int(setting("email.inbox.ramp_step")),
            int(setting("email.inbox.ramp_clean_days_per_step")),
            "CO-027",
        )
    if channel == "whatsapp":
        return (
            int(setting("whatsapp.number.ramp_step")),
            int(setting("whatsapp.number.ramp_clean_days_per_step")),
            "CO-044",
        )
    return (
        int(setting("linkedin.account.ramp_step")),
        int(setting("linkedin.account.ramp_clean_days_per_step")),
        "CO-052",
    )


def _platform_daily_cap(account: SendingAccount) -> int | None:
    lim = account.platform_limit or {}
    for k in ("daily", "invites_per_day", "new_chats_per_day"):
        v = lim.get(k)
        if isinstance(v, int | float) and v > 0:
            return int(v)
    return None


def maybe_propose_raise(session: Any, account: SendingAccount, *, clock: Clock) -> Decision | None:
    """Gate 4 only: never changes the volume. Below the default → a ramp step after the channel's clean days;
    at/above the default → +≤25 % after 14 clean days with the CO-016 channel evidence."""
    now = clock.now()
    h = _health(account)
    if account.status != "active" or h.get("state") in ("throttled", "resting", "banned", "suspended"):
        return None
    if account.rested_until is not None and account.rested_until > now:
        return None
    if _account_decisions(session, account, ("pending",)):
        return None  # one open proposal per account
    clean = int(h.get("clean_days", 0))
    current = int(account.current_daily_volume)
    default = int(account.default_daily_volume)
    step, days_per_step, ramp_rule = _ramp(account.channel)
    if current < default:
        if clean < days_per_step:
            return None
        proposed, rule, ev = min(default, current + step), ramp_rule, {"clean_days": clean}
    else:
        if clean < int(setting("raise.min_clean_days")):
            return None
        ok, ev = raise_evidence(session, account, now)
        if not ok:
            h["raise_blocked_by"] = ev
            account.health = h
            return None
        proposed = current + max(1, int(current * float(setting("raise.max_step_fraction"))))
        rule = "CO-016"
        ev = {"clean_days": clean, **ev}
    cap = _platform_daily_cap(account)
    if cap is not None:
        proposed = min(proposed, cap)
    if proposed <= current:
        return None
    from paralax.agents.base import ProposedDecision
    from paralax.services.decisions import propose

    proposal = ProposedDecision(
        default_key=RAISE_KEY,
        proposed_value={"daily_volume": proposed, "from": current},
        scope_type="global",
        scope_ref={"sending_account_id": account.id, "channel": account.channel, "address": account.address},
        reasoning=(
            f"{_label(account)} has had {clean} clean sending days at {current}/day with no trigger fired "
            f"({rule}). Evidence: {ev}."
        ),
        expected_effect=f"Estimate: up to {proposed - current} more sends a day from this account.",
        risk="A larger daily volume raises platform scrutiny; any trigger throttles it back (CO-010).",
        confidence=0.6,
    )
    return propose(session, agent=AGENT, proposal=proposal, campaign_id=None, clock=clock)


# ------------------------------------------------------------------------------------------ provider checks

SenderFor = Callable[[SendingAccount], Any]


def default_sender_for(session: Any, clock: Clock) -> SenderFor:
    from paralax.adapters.registry import get_adapter

    cache: dict[str, Any] = {}

    def _get(account: SendingAccount) -> Any:
        cap = CHAT_SENDER_CAPABILITY.get(account.channel)
        if cap is None:
            return None
        if account.provider == "waha":  # a WAHA number is checked through WAHA, whatever the default is
            key = f"{cap}:waha"
            if key not in cache:
                cache[key] = get_adapter(cap, "waha", session=session, clock=clock)
            return cache[key]
        if account.provider == "cloud":  # a Meta Cloud API number is checked through the Cloud API
            key = f"{cap}:cloud"
            if key not in cache:
                cache[key] = get_adapter(cap, "cloud", session=session, clock=clock)
            return cache[key]
        if cap not in cache:
            cache[cap] = get_adapter(cap, session=session, clock=clock)
        return cache[cap]

    return _get


def check_provider(
    session: Any, account: SendingAccount, sender: Any, *, clock: Clock, notifier: Any = None
) -> str | None:
    """account_status → pause + critical alert, or record the check and refresh platform limits."""
    if sender is None or not account.provider_account_ref:
        return None
    from paralax.services.account_controls import owner_paused

    if owner_paused(account):
        return None  # paused by the owner: Paralax doesn't touch the account at all (2 Dec 2026)
    ref = account.provider_account_ref
    try:
        st = sender.account_status(ref)
    except Exception as exc:  # noqa: BLE001
        log.warning("account_status failed for %s: %s", account.id, type(exc).__name__)
        _alert(
            session,
            severity="warning",
            kind="account_check_failed",
            key=f"account:{account.id}:check",
            subject=f"Could not check {_label(account)}",
            message=type(exc).__name__,
            clock=clock,
            notifier=notifier,
        )
        return "check_failed"
    h = _health(account)
    h["provider_status"] = st.status
    account.health = h
    # LinkedIn (owner, 2 Dec 2026: the account is permanent): anything but a fully OK status pauses it too
    if st.status in PAUSE_PROVIDER_STATUSES or (account.channel == "linkedin" and st.status != "ok"):
        was_paused = account.status == "paused"
        pause_account(
            session, account, reason=f"{st.status} {st.reason}".strip(), clock=clock, notifier=notifier
        )
        if account.provider == "waha" and not was_paused:
            from paralax.orchestrator.waha_events import PAUSED_BY_KEY

            # paused because of the WhatsApp session: resumed automatically once it is WORKING again
            account.health = {**(account.health or {}), PAUSED_BY_KEY: st.reason or st.status}
        return st.status
    if st.status != "ok":  # connecting / error: transient, watch it
        _alert(
            session,
            severity="warning",
            kind="account_status",
            key=f"account:{account.id}:status_warn",
            subject=f"{_label(account)} reports {st.status}",
            message=st.reason,
            clock=clock,
            notifier=notifier,
        )
        return st.status
    from paralax.adapters.capabilities.chat import REACHOUT_TIMELOCK
    from paralax.orchestrator.waha_events import PAUSED_BY_KEY, apply_timelock

    if (
        account.provider == "waha"
        and account.status == "paused"
        and (account.health or {}).get(PAUSED_BY_KEY)
    ):
        from paralax.orchestrator.waha_events import apply_session_status

        apply_session_status(session, account, "WORKING", clock=clock, notifier=notifier)

    # WAHA: WhatsApp's reach-out timelock leaves the session WORKING but stops NEW chats (replies still go)
    apply_timelock(
        session,
        account,
        active=st.reason == REACHOUT_TIMELOCK,
        until=st.until,
        clock=clock,
        notifier=notifier,
    )
    account.last_health_check_at = clock.now()
    limits = dict(account.platform_limit or {})
    try:
        limits.update(sender.platform_limit() or {})
        limits["refreshed_at"] = clock.now().isoformat(timespec="seconds")
        account.platform_limit = limits
    except Exception as exc:  # noqa: BLE001 - keep the last known limits
        log.warning("platform limit refresh failed for %s: %s", account.id, type(exc).__name__)
    per_account = getattr(sender, "account_limits", None)
    if callable(per_account):
        from paralax.orchestrator.chat_sends import apply_account_limits

        try:
            reported = per_account(ref) or {}
        except Exception as exc:  # noqa: BLE001 - keep the last known values
            log.warning("account limits refresh failed for %s: %s", account.id, type(exc).__name__)
        else:
            # Sales Navigator flag + real InMail balance; unreadable balance = unknown = no InMail
            apply_account_limits(account, reported, clock=clock)
    return "ok"


def _ban_signals(session: Any, account: SendingAccount, *, clock: Clock, notifier: Any = None) -> None:
    sigs = _signals(session, [account.id], ("banned", "suspended"), clock.now() - timedelta(days=365))
    if not sigs or account.status in ("banned", "retired"):
        return
    last = max(sigs, key=lambda e: e.occurred_at)
    p = last.payload or {}
    # a suspension with no end time is treated as a ban (IR-1)
    until = datetime.fromisoformat(p["until"]) if p.get("kind") == "suspended" and p.get("until") else None
    if account.status == "suspended" and until is not None:
        return  # already suspended; a human resumes it after the end time
    mark_banned(
        session,
        account,
        reason=str(p.get("reason") or p.get("kind")),
        until=until,
        clock=clock,
        notifier=notifier,
    )


def check_account(
    session: Any, account: SendingAccount, *, clock: Clock, sender: Any = None, notifier: Any = None
) -> dict[str, Any]:
    out: dict[str, Any] = {"account": account.id}
    if account.status in ("banned", "retired", "connecting"):
        return out  # "connecting": a WAHA number mid-connect (QR on screen); the connect flow owns it
    _ban_signals(session, account, clock=clock, notifier=notifier)
    if account.status in ("banned", "suspended"):
        out["status"] = account.status
        return out
    if account.channel in CHAT_SENDER_CAPABILITY:
        out["provider"] = check_provider(session, account, sender, clock=clock, notifier=notifier)
    apply_approved_raises(session, account, clock=clock)
    out["acted"] = evaluate_triggers(session, account, clock=clock, notifier=notifier)
    update_clean_days(session, account, clock=clock)
    d = maybe_propose_raise(session, account, clock=clock)
    if d is not None:
        out["proposal"] = d.id
    return out


def check_all(
    session: Any, clock: Clock, *, sender_for: SenderFor | None = None, notifier: Any = None
) -> dict[str, Any]:
    sender_for = sender_for or default_sender_for(session, clock)
    summary: dict[str, Any] = {"accounts": 0, "paused": 0, "acted": 0, "proposals": 0, "pools_paused": 0}
    for account in list(session.scalars(select(SendingAccount))):
        try:
            with session.begin_nested():
                sender = sender_for(account) if account.channel in CHAT_SENDER_CAPABILITY else None
                r = check_account(session, account, clock=clock, sender=sender, notifier=notifier)
        except Exception:  # noqa: BLE001 - one account must not stop the others
            log.exception("health check failed for account %s", account.id)
            continue
        summary["accounts"] += 1
        summary["paused"] += int(r.get("provider") in PAUSE_PROVIDER_STATUSES)
        summary["acted"] += len(r.get("acted") or [])
        summary["proposals"] += int("proposal" in r)
    for pool in list(session.scalars(select(AccountPool))):
        summary["pools_paused"] += int(check_pool(session, pool, clock=clock, notifier=notifier))
    session.flush()
    return summary


@handler("accounts.health")
def handle_accounts_health(ctx: JobContext, job: Any) -> dict[str, Any]:
    return check_all(ctx.session, ctx.clock)
