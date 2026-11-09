"""New-number warm-up for WhatsApp (owner decision 10 Nov 2026).

A brand-new WhatsApp number opens few new chats while WhatsApp gets used to it:

* **No new chats for 24 h after any (re)connect** (CO-043; Unipile advises waiting up to 24 h [S34]).
* **Week 1:** 10 new chats a day on days 1-3, 15 on days 4-7 (owner decision 10 Nov 2026, Day-4 brief).
* **After week 1** the number stays at the last week-1 step until the owner approves a raise. The step up
  toward 20-50 a day is ONLY a Gate 4 proposal (``volume.raise``, the same key and scope as
  ``account_health.maybe_propose_raise``; one open proposal per account). Nothing here raises a volume.

The age of a number is counted from its first connect: ``account.warmup_state["connected_at"]`` (written by
:func:`record_connected`), else ``health["connected_at"]`` (the WAHA connect flow), else ``created_at``. The
24 h wait runs from the latest recorded (re)connect (``warmup_state``, ``health``, ``account.connected``
events, or an ``account.resumed`` event when a WhatsApp session comes back) and only applies when a connect
was recorded.

The cap here limits **new chats** (first touches) only. It is applied on top of the daily volume and the
platform limit (``pools.headroom``), by the send planner, by ``pools.choose_account(new_chat=True)`` and by
the health gate at send time (``gate_reasons``). Replies and follow-ups in an existing chat are not new chats.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import Decision, Message, SendingAccount

DECISION_REF = "Owner decision 10 Nov 2026 (docs/BUILD_PLAN_REVISED_2026-11-10.md, Day 4 'Pacing')"

# Defaults. ``agents/channel_operator/defaults.yaml`` may override any of them under ``whatsapp.warmup``.
WARMUP_DEFAULTS: dict[str, Any] = {
    "decision_ref": DECISION_REF,
    # day N counts from the first connect (day 1 = the first 24 h)
    "stages": [
        {"from_day": 1, "to_day": 3, "new_chats_per_day": 10},  # owner decision 10 Nov 2026
        {"from_day": 4, "to_day": 7, "new_chats_per_day": 15},  # owner decision 10 Nov 2026
    ],
    "post_connect_wait_hours": 24,  # CO-043 · Unipile "up to 24 h" after (re)connecting [S34]
    "first_raise_to": 20,  # CO-044 default, the low end of the owner's 20-50 range
    "max_new_chats_per_day": 50,  # owner decision 10 Nov 2026: 20-50 per number, never more
}

COUNTED = ("sending", "sent", "delivered", "bounced")  # statuses that used a new-chat slot
STOPPED = ("paused", "suspended", "banned", "retired")
RAISE_KEY = "volume.raise"
AGENT = "channel_operator"


def config() -> dict[str, Any]:
    """The warm-up settings: defaults above, overridden by ``whatsapp.warmup`` in the Channel Operator's
    defaults.yaml when present."""
    cfg = copy.deepcopy(WARMUP_DEFAULTS)
    try:
        from paralax.orchestrator.account_health import setting

        override = setting("whatsapp.warmup")
    except (KeyError, Exception):  # noqa: BLE001 - no override
        override = None
    if isinstance(override, dict):
        cfg.update(override)
    return cfg


@dataclass
class WarmupStage:
    age_days: int | None
    stage: str
    new_chat_cap: int
    next_step: str


# ------------------------------------------------------------------------------------------ helpers


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat(timespec="seconds")


def _parse(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return _aware(datetime.fromisoformat(str(value)))
    except ValueError:
        return None


def connected_at(account: SendingAccount) -> datetime | None:
    """First connect time: ``warmup_state`` (``record_connected``), else the WAHA connect flow's
    ``health["connected_at"]``, else when the account row was created."""
    return (
        _parse((account.warmup_state or {}).get("connected_at"))
        or _parse((account.health or {}).get("connected_at"))
        or _aware(account.created_at)
    )


def _is_reconnect_event(e: Any) -> bool:
    if e.type == "account.connected":
        return True
    p = e.payload or {}
    return e.type == "account.resumed" and (
        "WORKING" in str(p.get("reason") or "") or bool(p.get("reconnect"))
    )


def last_connected_at(account: SendingAccount, session: Any = None) -> datetime | None:
    """The most recent recorded (re)connect, or None if no connect was ever recorded. Sources:
    ``warmup_state``, ``health["connected_at"]`` and, with a session, ``account.connected`` events and
    ``account.resumed`` events of a WhatsApp session coming back (WAHA ``WORKING``)."""
    st = account.warmup_state or {}
    times = [
        _parse(st.get("last_connected_at")),
        _parse(st.get("connected_at")),
        _parse((account.health or {}).get("connected_at")),
    ]
    if session is not None:
        from paralax.db.models import Event

        for e in session.scalars(
            select(Event).where(
                Event.entity_type == "sending_account",
                Event.entity_id == account.id,
                Event.type.in_(("account.connected", "account.resumed")),
            )
        ):
            if _is_reconnect_event(e):
                times.append(_aware(e.occurred_at))
    known = [t for t in times if t is not None]
    return max(known) if known else None


def age_days(account: SendingAccount, now: datetime) -> int:
    """Day number since the first connect: 1 during the first 24 h, 2 during the next, ..."""
    start = connected_at(account)
    if start is None:
        return 1
    return max(1, (now - start) // timedelta(days=1) + 1)


def raise_decisions(session: Any, account: SendingAccount, statuses: tuple[str, ...]) -> list[Decision]:
    rows = session.scalars(
        select(Decision).where(Decision.default_key == RAISE_KEY, Decision.status.in_(statuses))
    )
    return [d for d in rows if (d.scope_ref or {}).get("sending_account_id") == account.id]


def _decision_volume(d: Decision) -> int | None:
    v = d.proposed_value.get("daily_volume") if isinstance(d.proposed_value, dict) else d.proposed_value
    return int(v) if isinstance(v, int | float) and not isinstance(v, bool) else None


def _week1_last_cap(cfg: dict[str, Any]) -> int:
    stages = cfg["stages"]
    return int(stages[-1]["new_chats_per_day"]) if stages else 0


def _week1_days(cfg: dict[str, Any]) -> int:
    stages = cfg["stages"]
    return int(stages[-1]["to_day"]) if stages else 0


# ------------------------------------------------------------------------------------------ the stage


def warmup_stage(session: Any, account: SendingAccount, now: datetime) -> WarmupStage:
    """Where this number is in its warm-up, its new-chat cap today and what happens next (plain English).

    ``new_chat_cap`` is the warm-up cap only; the daily volume and platform limit still apply on top.
    """
    if account.channel != "whatsapp":
        return WarmupStage(None, "No warm-up (not a WhatsApp number)", int(account.current_daily_volume), "")
    cfg = config()
    now = _aware(now) or now
    day = age_days(account, now)
    ceiling = int(cfg["max_new_chats_per_day"])

    if account.status in STOPPED:
        return WarmupStage(
            day,
            f"{account.status.capitalize()}: no new chats",
            0,
            "Fix the number's problem on the Accounts page; it then waits 24 h after reconnecting.",
        )
    rested = _aware(account.rested_until)
    if rested is not None and rested > now:
        return WarmupStage(
            day,
            "Resting: no new chats",
            0,
            f"New chats resume after {rested.astimezone(UTC):%d %b %H:%M} UTC.",
        )

    last = last_connected_at(account, session)
    wait = timedelta(hours=float(cfg["post_connect_wait_hours"]))
    if last is not None and now < last + wait:
        until = last + wait
        return WarmupStage(
            day,
            "Just connected: waiting 24 h before new chats",
            0,
            f"New chats can start after {until.astimezone(UTC):%d %b %H:%M} UTC.",
        )

    pending = raise_decisions(session, account, ("pending",))
    if account.prewarmed:
        cap = min(int(account.current_daily_volume), ceiling)
        return WarmupStage(day, "Established", cap, "Any raise above this needs your approval.")

    for i, st in enumerate(cfg["stages"]):
        if int(st["from_day"]) <= day <= int(st["to_day"]):
            cap = int(st["new_chats_per_day"])
            if i + 1 < len(cfg["stages"]):
                nxt = cfg["stages"][i + 1]
                step = f"{nxt['new_chats_per_day']} new chats a day from day {nxt['from_day']}."
            else:
                step = (
                    f"After day {st['to_day']} a raise to {cfg['first_raise_to']} a day is proposed "
                    "for your approval; it never goes up on its own."
                )
            return WarmupStage(day, f"Week 1: warming up (day {day})", cap, step)

    # after week 1: only an approved raise lifts the cap
    approved = raise_decisions(session, account, ("approved",))
    if approved:
        vols = [v for v in (_decision_volume(d) for d in approved) if v is not None]
        applied = int(account.current_daily_volume) if account.approved_raise_decision_id else None
        cap = min(applied if applied is not None else max(vols or [_week1_last_cap(cfg)]), ceiling)
        nxt = (
            f"A further raise (up to {ceiling} a day) is proposed only after clean days; "
            "you approve every step."
            if not pending
            else "A further raise is waiting for your approval on the Decisions page."
        )
        return WarmupStage(day, "Established", cap, nxt)
    hold = _week1_last_cap(cfg)
    if pending:
        vol = _decision_volume(pending[0])
        return WarmupStage(
            day,
            "Ramp waiting for your approval",
            hold,
            f"Approve the raise to {vol if vol is not None else '?'} a day on the Decisions page; "
            f"until then it stays at {hold}.",
        )
    return WarmupStage(
        day,
        f"Warm-up done: holding at {hold} a day",
        hold,
        f"A raise to {cfg['first_raise_to']} a day will be proposed for your approval.",
    )


# ------------------------------------------------------------------------------------------ counting


def _local_day_utc(now: datetime, tz: str) -> tuple[datetime, datetime]:
    from paralax.orchestrator.pools import _day_window

    return _day_window(now, tz)


def new_chats_today(
    session: Any, account: SendingAccount, now: datetime, *, exclude_message_id: str | None = None
) -> int:
    """First touches from this number today (its own time zone) that used a slot."""
    start, end = _local_day_utc(now, account.timezone)
    q = select(func.count(Message.id)).where(
        Message.sending_account_id == account.id,
        Message.channel == "whatsapp",
        Message.direction == "out",
        Message.is_first_touch.is_(True),
        Message.status.in_(COUNTED),
        Message.sent_at >= start,
        Message.sent_at < end,
    )
    if exclude_message_id is not None:
        q = q.where(Message.id != exclude_message_id)
    return int(session.scalar(q) or 0)


def new_chats_left(session: Any, account: SendingAccount, now: datetime) -> int:
    """How many more new chats the warm-up allows today (sent ones only; the planner subtracts its plan)."""
    if account.channel != "whatsapp":
        return 10**9
    return max(0, warmup_stage(session, account, now).new_chat_cap - new_chats_today(session, account, now))


def gate_reasons(session: Any, account: SendingAccount, message: Any, now: datetime) -> list[str]:
    """Send-time check for a WhatsApp first touch (called from the health gate). Fail closed."""
    if account.channel != "whatsapp":
        return []
    cfg = config()
    last = last_connected_at(account, session)
    if last is not None and now < last + timedelta(hours=float(cfg["post_connect_wait_hours"])):
        return ["health:warmup_wait_after_connect"]
    cap = warmup_stage(session, account, now).new_chat_cap
    used = new_chats_today(session, account, now, exclude_message_id=getattr(message, "id", None))
    if used >= cap:
        return ["health:warmup_new_chat_cap"]
    return []


# ------------------------------------------------------------------------------------------ connect


def record_connected(
    session: Any, account: SendingAccount, *, clock: Clock, actor_id: str = "system"
) -> None:
    """Call when a number is connected or reconnected (QR scanned / session WORKING again).

    First connect: the warm-up starts now, and the number's daily volume is LOWERED to the last week-1 step
    if it was higher (lowering is allowed on our own; raising is not). Every connect starts a 24 h wait
    before new chats.
    """
    now = clock.now()
    st = dict(account.warmup_state or {})
    first = not st.get("connected_at")
    if first:
        st["connected_at"] = _iso(now)
    st["last_connected_at"] = _iso(now)
    st["connections"] = [*list(st.get("connections") or [])[-9:], _iso(now)]
    account.warmup_state = st
    lowered = None
    if first and account.channel == "whatsapp" and not account.prewarmed:
        cap = _week1_last_cap(config())
        if int(account.current_daily_volume) > cap:
            lowered = (int(account.current_daily_volume), cap)
            account.current_daily_volume = cap
    record_event(
        session,
        entity_type="sending_account",
        entity_id=account.id,
        type="account.connected",
        actor_type="system",
        actor_id=actor_id,
        payload={
            "first": first,
            "rule": "CO-043",
            "decision": DECISION_REF,
            **({"volume_lowered": {"from": lowered[0], "to": lowered[1]}} if lowered else {}),
        },
        clock=clock,
    )
    session.flush()


# ------------------------------------------------------------------------------------------ raise (Gate 4)


def maybe_propose_warmup_raise(session: Any, account: SendingAccount, *, clock: Clock) -> Decision | None:
    """After week 1: propose the first step up (Gate 4, ``volume.raise``). Never changes a volume.

    Only for an active, untroubled WhatsApp number past week 1 with no approved raise and no open proposal.
    """
    if account.channel != "whatsapp" or account.prewarmed or account.status != "active":
        return None
    now = clock.now()
    rested = _aware(account.rested_until)
    if rested is not None and rested > now:
        return None
    if (account.health or {}).get("state") in ("throttled", "resting", "banned", "suspended"):
        return None
    cfg = config()
    day = age_days(account, now)
    if day <= _week1_days(cfg):
        return None
    if raise_decisions(session, account, ("pending", "approved")):
        return None  # one open proposal per account; an approved raise means the warm-up is over
    last = last_connected_at(account, session)
    if last is not None and now < last + timedelta(hours=float(cfg["post_connect_wait_hours"])):
        return None
    hold = _week1_last_cap(cfg)
    proposed = min(int(cfg["first_raise_to"]), int(cfg["max_new_chats_per_day"]))
    lim = (account.platform_limit or {}).get("daily")
    if isinstance(lim, int | float) and lim > 0:
        proposed = min(proposed, int(lim))
    if proposed <= hold:
        return None
    from paralax.agents.base import ProposedDecision
    from paralax.services.decisions import propose

    label = account.display_name or account.address
    proposal = ProposedDecision(
        default_key=RAISE_KEY,
        proposed_value={"daily_volume": proposed, "from": hold},
        scope_type="global",
        scope_ref={"sending_account_id": account.id, "channel": account.channel, "address": account.address},
        reasoning=(
            f"{label} finished its week-1 warm-up (day {day}) at {hold} new chats a day with no account "
            f"trouble. {DECISION_REF}: step up toward 20-50 a day only with your approval."
        ),
        expected_effect=f"Up to {proposed - hold} more new chats a day from this number.",
        risk="More new chats a day draws more WhatsApp scrutiny; any warning sign throttles or rests it.",
        confidence=0.6,
    )
    return propose(session, agent=AGENT, proposal=proposal, campaign_id=None, clock=clock)


def review_warmups(session: Any, clock: Clock) -> int:
    """Scheduler hook: propose the post-week-1 raise for every eligible WhatsApp number. Returns proposals."""
    n = 0
    for acc in list(session.scalars(select(SendingAccount).where(SendingAccount.channel == "whatsapp"))):
        try:
            with session.begin_nested():
                if maybe_propose_warmup_raise(session, acc, clock=clock) is not None:
                    n += 1
        except Exception:  # noqa: BLE001 - one account must not stop the others
            import logging

            logging.getLogger(__name__).exception("warm-up review failed for %s", acc.id)
    return n
