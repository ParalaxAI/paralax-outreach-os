"""Working-hours latency (PR-020 to PR-024), ported from DubiCars ``analysis.working_seconds``.

DubiCars counted only 09:00-21:00 Dubai time, every day. Here the clock is chosen per company:
1. the company's published opening hours (stored with their source URL), else
2. the country/industry fallback clock from ``defaults.yaml › working_clocks`` (UAE: Mon-Fri offices with
   the Friday prayer break as a labelled ASSUMPTION, retail 7-day, clinics Mon-Sat).

A country can get its own fallback table with ``working_clocks.country_fallback.<CC>.<industry|default>``
(through a Gate 4 approved default); without one the UAE table (``industry_fallback``) is used.
All inputs and outputs are timezone-aware; nothing uses the machine's local time (PR-012).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_DAY_ALIASES = {d.lower(): i for i, d in enumerate(DAYS)} | {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}
TZ_LABELS = {"Asia/Dubai": "Dubai time", "Asia/Riyadh": "Riyadh time", "Asia/Qatar": "Doha time"}

# The DubiCars analyser clock, used when no defaults are available at all.
DUBICARS_CLOCK = {"tz": "Asia/Dubai", "hours": {d: ["09:00-21:00"] for d in DAYS}, "hours_per_day": 12}


def _tz(name: str) -> tzinfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        if name == "Asia/Dubai":  # no DST: a fixed +04:00 is exact
            from datetime import timezone

            return timezone(timedelta(hours=4), "Asia/Dubai")
        raise


def _hm(s: str) -> int:
    h, m = s.strip().split(":")
    v = int(h) * 60 + int(m)
    if not 0 <= v <= 24 * 60:
        raise ValueError(f"bad time {s!r}")
    return v


def parse_hours(raw: Mapping[str, Any] | None) -> dict[int, list[tuple[int, int]]]:
    """``{"Mon": ["09:00-18:00"], "Fri": ["09:00-12:30", "14:00-18:00"]}`` -> weekday -> minute ranges.
    A missing day, ``null``, ``[]`` or ``"closed"`` means closed. ``"24h"`` means open all day."""
    out: dict[int, list[tuple[int, int]]] = {}
    for day, spans in (raw or {}).items():
        idx = _DAY_ALIASES.get(str(day).strip().lower())
        if idx is None:
            raise ValueError(f"unknown day {day!r}")
        if spans in (None, "", "closed") or spans == []:
            continue
        items = [spans] if isinstance(spans, str) else list(spans)
        ranges: list[tuple[int, int]] = []
        for s in items:
            s = str(s).strip().lower()
            if s in ("closed", ""):
                continue
            if s in ("24h", "24 hours", "open 24 hours"):
                ranges.append((0, 24 * 60))
                continue
            a, b = s.replace("–", "-").split("-")
            lo, hi = _hm(a), _hm(b)
            if hi <= lo:
                raise ValueError(f"range {s!r} ends before it starts (overnight ranges are not supported)")
            ranges.append((lo, hi))
        if ranges:
            out[idx] = sorted(ranges)
    return out


def _fmt_hm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


@dataclass
class WorkingClock:
    id: str
    tz_name: str
    hours: dict[int, list[tuple[int, int]]]
    source: str = "industry_fallback"  # "published" source URL, or industry_fallback / country_fallback
    assumptions: list[str] = field(default_factory=list)
    hours_per_day: float | None = None

    @property
    def tz(self) -> tzinfo:
        return _tz(self.tz_name)

    @property
    def day_minutes(self) -> float:
        """Working minutes in one working day: ``hours_per_day`` if set, else the longest day."""
        if self.hours_per_day:
            return float(self.hours_per_day) * 60
        days = [sum(b - a for a, b in spans) for spans in self.hours.values()]
        return float(max(days)) if days else 0.0

    @property
    def plain(self) -> str:
        """Plain words for the clock (PR-023), e.g. "working hours, 09:00-21:00 Dubai time, every day"."""
        label = TZ_LABELS.get(self.tz_name, self.tz_name)
        groups: dict[tuple[tuple[int, int], ...], list[int]] = {}
        for d, spans in sorted(self.hours.items()):
            groups.setdefault(tuple(spans), []).append(d)
        if not groups:
            return "working hours: none published"
        parts = []
        for spans, days in groups.items():
            when = ", ".join(f"{_fmt_hm(a)}-{_fmt_hm(b)}" for a, b in spans)
            if len(days) == 7:
                daytxt = "every day"
            elif days == list(range(days[0], days[-1] + 1)) and len(days) > 1:
                daytxt = f"{DAYS[days[0]]}-{DAYS[days[-1]]}"
            else:
                daytxt = ", ".join(DAYS[d] for d in days)
            parts.append(f"{when} {label}, {daytxt}" if len(days) == 7 else f"{daytxt} {when} {label}")
        return "working hours, " + "; ".join(parts)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "plain": self.plain,
            "assumptions": list(self.assumptions),
        }


def clock_from_config(clock_id: str, cfg: Mapping[str, Any], *, source: str) -> WorkingClock:
    hours = parse_hours(cfg.get("hours") or {})
    assumptions: list[str] = [str(a) for a in cfg.get("assumptions") or []]
    if cfg.get("friday_break_is_assumption"):
        fri = hours.get(4) or []
        for (_, end1), (start2, _) in zip(fri, fri[1:], strict=False):
            assumptions.append(f"friday_break_{_fmt_hm(end1)}-{_fmt_hm(start2)}")
    return WorkingClock(
        id=clock_id,
        tz_name=str(cfg.get("tz") or "Asia/Dubai"),
        hours=hours,
        source=source,
        assumptions=assumptions,
        hours_per_day=cfg.get("hours_per_day"),
    )


def select_clock(
    working_clocks: Mapping[str, Any] | None,
    *,
    industry: str | None,
    country: str | None = "AE",
    published_hours: Mapping[str, Any] | None = None,
    published_source: str = "",
    tz_name: str = "Asia/Dubai",
) -> WorkingClock:
    """PR-020: published hours first, then the country/industry fallback."""
    wc = dict(working_clocks or {})
    if published_hours:
        return WorkingClock(
            id="published",
            tz_name=tz_name,
            hours=parse_hours(published_hours),
            source=published_source or "published",
        )
    table: Mapping[str, Any] = wc.get("industry_fallback") or {}
    source = "industry_fallback"
    per_country = (wc.get("country_fallback") or {}).get((country or "").upper())
    if isinstance(per_country, Mapping) and per_country:
        table, source = per_country, "country_fallback"
    clock_id = str(table.get(industry or "") or table.get("default") or "")
    cfg = wc.get(clock_id) if clock_id else None
    if not isinstance(cfg, Mapping):
        return clock_from_config("retail_7day", DUBICARS_CLOCK, source="dubicars_default")
    return clock_from_config(clock_id, cfg, source=source)


def working_seconds(start: datetime, end: datetime, clock: WorkingClock) -> float:
    """Seconds between ``start`` and ``end`` that fall inside the clock's working hours."""
    if start is None or end is None or end <= start:
        return 0.0
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("naive datetime; use timezone-aware UTC")
    tz = clock.tz
    s, e = start.astimezone(tz), end.astimezone(tz)
    total = 0.0
    day = s.replace(hour=0, minute=0, second=0, microsecond=0)
    while day < e:
        for lo_m, hi_m in clock.hours.get(day.weekday(), []):
            lo = max(s, day + timedelta(minutes=lo_m))
            hi = min(e, day + timedelta(minutes=hi_m))
            if hi > lo:
                total += (hi - lo).total_seconds()
        day = (day + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return total


def working_minutes(start: datetime, end: datetime, clock: WorkingClock) -> float:
    return working_seconds(start, end, clock) / 60.0


def observation_window_minutes(clock: WorkingClock, working_days: int) -> float:
    """PR-022: the censoring value, ``working_days`` x one working day of this clock."""
    return float(working_days) * clock.day_minutes


def window_end(start: datetime, clock: WorkingClock, working_minutes_budget: float) -> datetime | None:
    """The instant when ``working_minutes_budget`` working minutes have passed since ``start``."""
    if working_minutes_budget <= 0:
        return start
    tz = clock.tz
    s = start.astimezone(tz)
    left = working_minutes_budget
    day = s.replace(hour=0, minute=0, second=0, microsecond=0)
    for _ in range(366):
        for lo_m, hi_m in clock.hours.get(day.weekday(), []):
            lo = max(s, day + timedelta(minutes=lo_m))
            hi = day + timedelta(minutes=hi_m)
            if hi <= lo:
                continue
            span = (hi - lo).total_seconds() / 60
            if span >= left:
                return (lo + timedelta(minutes=left)).astimezone(UTC)
            left -= span
        day = (day + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return None


def display_minutes(minutes: float | None, *, clock_word: str = "working", precision: str = "second") -> str:
    """RB-012 / PR-024 style: under a minute -> "within a minute"; < 180 -> whole minutes; else hours."""
    if minutes is None:
        return ""
    if minutes < 1 or (precision == "minute" and minutes < 1.0):
        return "within a minute"
    prefix = f"{clock_word} " if clock_word else ""
    if minutes < 180:
        m = int(math.floor(minutes + 0.5))
        return f"{m} {prefix}minute{'s' if m != 1 else ''}"
    h = round(minutes / 60.0, 1)
    txt = f"{h:.1f}".rstrip("0").rstrip(".")
    return f"{txt} {prefix}hours"
