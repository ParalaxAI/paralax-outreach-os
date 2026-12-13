"""Read-only: when will the approved first messages actually go out, given the caps?

A queue of approved messages is easy to mistake for a stuck one. The real limits are the new-chat caps of
the connected WhatsApp numbers (warm-up: 10 a day on days 1-3, 15 on days 4-7, then held until you
approve a raise), the testing-mode cap on redirected messages, and the campaign's WhatsApp days (by default
nothing goes out on Saturday or Sunday; campaign limits, owner 12 Dec 2026). This lays the waiting messages
against those caps, day by day, and says on which date the last one goes out. It changes nothing and sends
nothing."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock, SystemClock
from paralax.db.models import Campaign, Lead, Message, SendingAccount

DUBAI = ZoneInfo("Asia/Dubai")
WAITING = ("approved", "scheduled")  # released: only the cap holds them back
IN_REVIEW = ("draft", "checked", "in_sample")  # not released yet: they wait for a person
HORIZON_DAYS = 60


def _label(account: SendingAccount) -> str:
    name = (getattr(account, "display_name", "") or "").strip()
    tail = (account.address or "")[-4:]
    return name or (f"number ending {tail}" if tail else account.id[:8])


def _day_cap(session: Session, account: SendingAccount, when: datetime) -> int:
    """New chats this number may open on the day of ``when`` (warm-up cap, daily volume, platform limit)."""
    from paralax.orchestrator.warmup import warmup_stage

    cap = min(int(warmup_stage(session, account, when).new_chat_cap), int(account.current_daily_volume))
    daily = (account.platform_limit or {}).get("daily")
    if isinstance(daily, int | float):
        cap = min(cap, int(daily))
    return max(0, cap)


def send_schedule(session: Session, campaign_id: str, *, clock: Clock | None = None) -> dict[str, Any]:
    from paralax.orchestrator import pools, sandbox
    from paralax.orchestrator.warmup import warmup_stage
    from paralax.services import ops
    from paralax.services.campaign_limits import campaign_limits

    now = (clock or SystemClock()).now()
    hours = campaign_limits(session.get(Campaign, campaign_id)).hours["whatsapp"]
    lead_ids = list(session.scalars(select(Lead.id).where(Lead.campaign_id == campaign_id)))
    first_touches = (
        list(
            session.scalars(
                select(Message).where(
                    Message.lead_id.in_(lead_ids),
                    Message.channel == "whatsapp",
                    Message.direction == "out",
                    Message.is_first_touch.is_(True),
                )
            )
        )
        if lead_ids
        else []
    )
    waiting = sum(1 for m in first_touches if m.status in WAITING)
    in_review = sum(1 for m in first_touches if m.status in IN_REVIEW)

    accounts = [
        a
        for a in session.scalars(select(SendingAccount).where(SendingAccount.channel == "whatsapp"))
        if a.status in pools.USABLE
    ]
    testing = ops.is_held(session)
    rows = []
    for a in accounts:
        stage = warmup_stage(session, a, now)
        rows.append(
            {
                "number": _label(a),
                "stage": stage.stage,
                "new_chats_today_cap": _day_cap(session, a, now),
                "left_today": pools.headroom(session, a, now, new_chat=True),
                "next_step": stage.next_step,
            }
        )
    result: dict[str, Any] = {
        "campaign_id": campaign_id,
        "waiting_to_send": waiting,
        "waiting_for_approval": in_review,
        "numbers": rows,
        "testing_mode": testing,
        "testing_cap_per_day": sandbox.MAX_PER_DAY if testing else None,
        "days": [],
        "last_message_goes_out_on": None,
    }
    if not accounts:
        result["text"] = (
            f"{waiting} first message(s) are approved, but no WhatsApp number can open new chats right now."
        )
        return result

    queue = waiting
    today = now.astimezone(DUBAI).date()
    for offset in range(HORIZON_DAYS):
        if queue <= 0:
            break
        day: date = today + timedelta(days=offset)
        if day.weekday() not in hours.days or (day.month, day.day) in hours.holidays:
            continue  # not one of the campaign's WhatsApp days (by default Monday to Friday)
        when = datetime.combine(day, datetime.min.time(), tzinfo=DUBAI).replace(hour=12)
        if offset == 0:
            room = sum(r["left_today"] for r in rows)
            if testing:
                room = min(room, max(0, sandbox.MAX_PER_DAY - sandbox.redirected_today(session, now)))
        else:
            room = sum(_day_cap(session, a, when) for a in accounts)
            if testing:
                room = min(room, sandbox.MAX_PER_DAY)
        sent = min(queue, room)
        if sent:
            result["days"].append({"date": day.isoformat(), "new_chats": sent})
            queue -= sent
    if queue > 0:
        result["text"] = (
            f"{waiting} first message(s) are approved and the caps clear fewer than that in the next "
            f"{HORIZON_DAYS} days ({queue} would still be waiting)."
        )
        return result
    if not waiting:
        result["text"] = "No approved first messages are waiting to go out."
        return result
    last = result["days"][-1]["date"]
    result["last_message_goes_out_on"] = last
    n_days = len(result["days"])
    result["text"] = (
        f"{waiting} first message(s) are approved. At the current caps they go out over {n_days} working "
        f"day(s); the last on {last}."
        + (f" Testing mode is on, so no more than {sandbox.MAX_PER_DAY} a day." if testing else "")
    )
    return result
