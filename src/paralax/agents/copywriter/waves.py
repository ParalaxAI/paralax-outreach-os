"""When a company's wave 2 and wave 3 first messages may be drafted and sent (CW-064, BM-013, SOP §3).

* W2 starts ``sequence.wave2_delay_days`` (3) WORKING days after W1's first touch at the company (owner,
  10 Nov 2026; L3: no messages of any kind on Saturday or Sunday, recipient's local date).
* W3 becomes eligible ``sequence.wave3_after_days_from_w2_start`` (8) days after W2's start, rolled to the
  next working day, and only if NOBODY at the company has replied.
* A reply from anyone at the company, on any channel (or the company lock it sets), holds every un-started
  wave (CW-018, the company lock). An automatic reply (out of office) does not count, as for the lock
  (CM-008).

``company_wave_status`` reads the database; the date helpers are pure. The pipeline drafts a wave's people
only when the status is ``due``; each wave still goes through its own sample approval and every send gate,
and the send is not due before ``not_before`` (09:00 local on the due date).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

_DAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


@dataclass(frozen=True)
class WaveTiming:
    wave2_delay: int = 3
    wave2_unit: str = "working_days"
    wave3_after_w2: int = 8
    working_days: frozenset[int] = frozenset({0, 1, 2, 3, 4})
    tz: str = "Asia/Dubai"
    send_from: time = time(9, 0)


def timing(defaults: Any = None) -> WaveTiming:
    """The wave timing from the Copywriter defaults (``sequence.*``); the shipped values when none given."""
    if defaults is None:
        from paralax.agents.knowledge import KnowledgeBase

        defaults = KnowledgeBase.load("copywriter").defaults

    def get(key: str, default: Any) -> Any:
        if hasattr(defaults, "get") and not isinstance(defaults, dict):
            v = defaults.get(f"sequence.{key}")
        else:
            v = (defaults.get("sequence") or {}).get(key)
        return default if v in (None, "", []) else v

    days = frozenset(
        _DAYS[str(d)[:3].lower()] for d in get("working_days", []) if str(d)[:3].lower() in _DAYS
    )
    hh, _, mm = str(get("wave_send_from", "09:00")).partition(":")
    return WaveTiming(
        wave2_delay=int(get("wave2_delay_days", 3)),
        wave2_unit=str(get("wave2_delay_unit", "working_days")),
        wave3_after_w2=int(get("wave3_after_days_from_w2_start", 8)),
        working_days=days or frozenset({0, 1, 2, 3, 4}),
        tz=str(get("wave_timezone", "Asia/Dubai")),
        send_from=time(int(hh or 9), int(mm or 0)),
    )


def next_working_day(d: date, t: WaveTiming) -> date:
    """``d`` itself when it is a working day, else the next one (Saturday/Sunday -> Monday)."""
    for _ in range(14):
        if d.weekday() in t.working_days:
            return d
        d += timedelta(days=1)
    return d


def add_working_days(d: date, n: int, t: WaveTiming) -> date:
    """``n`` working days after ``d`` (Thursday + 3 = Tuesday; weekend days are not counted)."""
    out = d
    left = n
    while left > 0:
        out += timedelta(days=1)
        if out.weekday() in t.working_days:
            left -= 1
    return out


def local_date(dt: datetime, t: WaveTiming) -> date:
    aware = dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    return aware.astimezone(ZoneInfo(t.tz)).date()


def wave_dates(w1_first_touch: datetime, t: WaveTiming) -> tuple[date, date]:
    """(W2 from, W3 eligible from) as local dates."""
    w1 = local_date(w1_first_touch, t)
    if t.wave2_unit.startswith("working"):
        w2 = add_working_days(w1, t.wave2_delay, t)
    else:
        w2 = next_working_day(w1 + timedelta(days=t.wave2_delay), t)
    w3 = next_working_day(w2 + timedelta(days=t.wave3_after_w2), t)
    return w2, w3


def send_from(d: date, t: WaveTiming) -> datetime:
    """The first instant a wave's message may go out on its due date (aware, UTC)."""
    return datetime.combine(d, t.send_from, tzinfo=ZoneInfo(t.tz)).astimezone(UTC)


@dataclass
class WaveStatus:
    """``due`` = draft now; ``waiting`` = not before ``due_date``; ``w1_not_sent`` = W1 has not gone out yet;
    ``held_reply`` = someone at the company replied (company lock): this wave is never started."""

    wave: int
    status: str
    due_date: date | None = None
    not_before: datetime | None = None
    w1_first_touch: datetime | None = None
    reason: str = ""

    def view(self) -> dict[str, Any]:
        return {
            "wave": self.wave,
            "status": self.status,
            "due_date": self.due_date.isoformat() if self.due_date else None,
            "not_before": self.not_before.isoformat() if self.not_before else None,
            "w1_first_touch": self.w1_first_touch.isoformat() if self.w1_first_touch else None,
            "reason": self.reason,
        }


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _is_auto_reply(m: Any) -> bool:
    g = m.gate_results or {}
    return bool((g.get("inbound") or {}).get("auto_reply")) or (
        (g.get("conversation_manager") or {}).get("label") == "auto_reply"
    )


def company_replied(session: Session, cc: Any) -> bool:
    """Anyone at the company replied (any channel, auto-replies excluded), or the company lock is set."""
    from paralax.db.models import Lead, Message

    if cc.company_lock_at is not None:
        return True
    inbound = session.scalars(
        select(Message)
        .join(Lead, Lead.id == Message.lead_id)
        .where(Lead.campaign_company_id == cc.id, Message.direction == "in")
    ).all()
    return any(not _is_auto_reply(m) for m in inbound)


def w1_first_touch(session: Session, cc: Any) -> datetime | None:
    """When the company's first wave-1 message went out (None while nothing has been sent)."""
    from paralax.db.models import Lead, Message

    sent = session.scalars(
        select(Message.sent_at)
        .join(Lead, Lead.id == Message.lead_id)
        .where(
            Lead.campaign_company_id == cc.id,
            Lead.wave == 1,
            Message.direction == "out",
            Message.sent_at.is_not(None),
        )
    ).all()
    return min((_aware(s) for s in sent), default=None)


def company_wave_status(
    session: Session, cc: Any, wave: int, now: datetime, t: WaveTiming | None = None
) -> WaveStatus:
    t = t or timing()
    if wave <= 1:
        return WaveStatus(wave=wave, status="due", reason="wave 1 starts the sequence")
    if company_replied(session, cc):
        return WaveStatus(
            wave=wave,
            status="held_reply",
            reason="someone at the company replied: every un-started wave is held (company lock)",
        )
    first = w1_first_touch(session, cc)
    if first is None:
        return WaveStatus(wave=wave, status="w1_not_sent", reason="wave 1 has not been sent at this company")
    w2, w3 = wave_dates(first, t)
    due = w2 if wave == 2 else w3
    nb = send_from(due, t)
    today = local_date(now, t)
    if today < due:
        return WaveStatus(
            wave=wave,
            status="waiting",
            due_date=due,
            not_before=nb,
            w1_first_touch=first,
            reason=f"wave {wave} starts {due.isoformat()}",
        )
    return WaveStatus(
        wave=wave,
        status="due",
        due_date=due,
        not_before=nb,
        w1_first_touch=first,
        reason=f"wave {wave} due since {due.isoformat()}"
        + (" and nobody at the company has replied" if wave >= 3 else ""),
    )


def next_check_at(statuses: list[WaveStatus], now: datetime, t: WaveTiming | None = None) -> datetime | None:
    """When the pipeline should look again for companies still waiting (None = nothing left to wait for)."""
    t = t or timing()
    pending = [s for s in statuses if s.status in ("waiting", "w1_not_sent")]
    if not pending:
        return None
    tomorrow = send_from(next_working_day(local_date(now, t) + timedelta(days=1), t), t)
    dates = [s.not_before for s in pending if s.status == "waiting" and s.not_before is not None]
    if any(s.status == "w1_not_sent" for s in pending):
        dates.append(tomorrow)
    return max(min(dates), now) if dates else tomorrow
