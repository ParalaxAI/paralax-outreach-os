"""Sending limits: the one place they are read (owner, 12 Dec 2026; docs/superpowers/specs/
2026-12-12-campaign-limits-design.md).

Every pace limit is an owner-set value. Two stores, both existing JSON columns:

- **Account settings** in ``SendingAccount.config[ACCOUNT_KEY]`` (one value per account, shared by every
  campaign on it): ``mode`` (``"warmup"`` | ``"full"``), daily actions, LinkedIn invites a day / a week /
  waiting, profile reads, reads per company, WhatsApp new chats, email per inbox, the minimum gap between any
  two sends. Flat keys named after the :class:`AccountLimits` fields.
- **Campaign settings** in ``Campaign.options[CAMPAIGN_KEY]`` (this campaign only): days and hours per
  channel (``hours.<channel>.days|first|friday_end|reply|holidays``), gaps per channel
  (``gaps.<key> = [min, max]`` seconds), its own first messages a day per channel (``per_day.<channel>``,
  its share of the account's day), WhatsApp messages per person, max unanswered, LinkedIn read days, hours
  and gap. Flat keys named after the :class:`CampaignLimits` fields.

Unset (absent or ``None``) = today's value, read from where it lives today (the UAE pack, the LinkedIn budget,
the send planner's pacing, the WhatsApp warm-up, the email inbox), so the numbers have one source. ``0`` means
"none". There is no ceiling in code: :func:`check_account_values` / :func:`check_campaign_values` refuse only
wrong types, wrong order and hours outside the legal floor (08:00-21:00 Dubai, TDRA); :func:`warnings_for`
names the danger lines. Days are weekday ints (Monday 0), hours ``"HH:MM"`` strings, holidays ``"MM-DD"``.

Nothing here writes. Defaults are imported inside functions: the modules that hold them will read limits
through this one.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, time
from types import MappingProxyType
from typing import Any, Literal

from paralax.db.models import Campaign, SendingAccount

Mode = Literal["warmup", "full"]
MODES: tuple[str, ...] = ("warmup", "full")

ACCOUNT_KEY = "limits"  # in SendingAccount.config
CAMPAIGN_KEY = "limits"  # in Campaign.options

# TDRA: nothing 21:00-07:00; Paralax keeps every send inside 08:00-21:00 Dubai, whatever is set.
LEGAL_EARLIEST = time(8, 0)
LEGAL_LATEST = time(21, 0)
# Cabinet Resolution 56/2024: marketing messages 09:00-18:00. Outside it saves with a warning.
RESOLUTION_START = time(9, 0)
RESOLUTION_END = time(18, 0)

CHANNELS: tuple[str, ...] = ("whatsapp", "linkedin", "email")
GAP_KEYS: tuple[str, ...] = ("linkedin_invite", "linkedin_message", "whatsapp", "email")
HOURS_KEYS: tuple[str, ...] = ("days", "first", "friday_end", "reply", "holidays")
NO_FRIDAY_CUT = ("none", "off")  # stored ``friday_end`` values meaning "no Friday cut"

# The account fields each channel uses (also what an admin may store for it).
ACCOUNT_FIELDS: Mapping[str, tuple[str, ...]] = {
    "linkedin": (
        "daily_actions",
        "invites_per_day",
        "invites_per_week",
        "pending_max",
        "profile_reads_per_day",
        "reads_per_company_per_day",
        "min_gap_seconds",
    ),
    "whatsapp": ("daily_actions", "whatsapp_new_chats_per_day", "min_gap_seconds"),
    "email": ("daily_actions", "email_per_inbox_per_day", "min_gap_seconds"),
}
_COUNT_FIELDS = frozenset(
    {
        "daily_actions",
        "invites_per_day",
        "invites_per_week",
        "pending_max",
        "profile_reads_per_day",
        "reads_per_company_per_day",
        "whatsapp_new_chats_per_day",
        "email_per_inbox_per_day",
    }
)
_CAMPAIGN_COUNT_FIELDS: tuple[str, ...] = (
    "whatsapp_per_person_day",
    "whatsapp_per_person_week",
    "whatsapp_max_unanswered",
    "linkedin_max_unanswered",
)
_CAMPAIGN_KEYS = frozenset(
    {"hours", "gaps", "per_day", "read_days", "read_hours", "read_gap_seconds", *_CAMPAIGN_COUNT_FIELDS}
)

# Danger lines (warn, still save).
LINKEDIN_INVITES_WEEK_DANGER = 100  # LinkedIn's own weekly figure is about 100
LINKEDIN_INVITES_DAY_DANGER = 50
LINKEDIN_PENDING_DANGER = 150
LINKEDIN_GAP_DANGER_SECONDS = 120  # the old locked floor between two LinkedIn actions
ANY_GAP_DANGER_SECONDS = 20  # the old locked floor between any two sends (Unipile [S34])
WHATSAPP_NEW_CHATS_DANGER = 50
EMAIL_PER_INBOX_DANGER = 50
NEW_ACCOUNT_DAYS = 21


@dataclass(frozen=True)
class Hours:
    days: frozenset[int]  # weekdays allowed, Monday 0
    first: tuple[time, time]  # first messages and follow-ups, start inclusive, end exclusive
    friday_end: time | None  # first messages stop at this time on Friday; None = no Friday cut
    reply: tuple[time, time]  # replies to someone who wrote first
    holidays: frozenset[tuple[int, int]]  # (month, day): no sends


@dataclass(frozen=True)
class AccountLimits:
    mode: Mode
    daily_actions: int
    invites_per_day: int
    invites_per_week: int
    pending_max: int
    profile_reads_per_day: int
    reads_per_company_per_day: int
    whatsapp_new_chats_per_day: int | None  # None = the warm-up (or the daily volume) decides
    email_per_inbox_per_day: int
    min_gap_seconds: float
    throttled: bool  # throttled or resting: the daily limit is min(configured, current_daily_volume)


@dataclass(frozen=True)
class CampaignLimits:
    hours: Mapping[str, Hours]
    gaps: Mapping[str, tuple[float, float]]
    whatsapp_per_person_day: int
    whatsapp_per_person_week: int
    whatsapp_max_unanswered: int
    linkedin_max_unanswered: int
    read_days: frozenset[int]
    read_hours: tuple[time, time]
    read_gap_seconds: tuple[float, float]
    # first messages this campaign sends a day per channel, counted from its own sends: its share of the
    # account's day (the account's own numbers still cap the total). None = no share (today's behaviour). A
    # send-only campaign's LinkedIn pace is its own ``per_day`` (``domain.send_only``), so None here.
    per_day: Mapping[str, int | None]


# The spec's recommendations table, by (channel, mode). Single numbers, ranges as (min, max). Keys follow the
# stored shape (account fields flat; campaign ``gaps`` / ``hours`` nested) so a form can apply them directly;
# ``per_day`` is the channel's campaign share (stored as ``per_day.<channel>``).
# read-only: every recommendation below shares it (final review, 13 Dec 2026)
_LAW_HOURS: Mapping[str, Any] = MappingProxyType(
    {"days": (0, 1, 2, 3, 4), "first": ("09:00", "18:00"), "friday_end": "11:30"}
)
_LAW_HOURS_EVERY_DAY: Mapping[str, Any] = MappingProxyType({**_LAW_HOURS, "days": (0, 1, 2, 3, 4, 5, 6)})
RECOMMENDED: Mapping[tuple[str, Mode], Mapping[str, Any]] = {
    ("linkedin", "warmup"): {
        "per_day": 25,  # this campaign's share of the account's day (first messages)
        "daily_actions": (10, 35),  # 10, 20, 35 a day over three weeks (the ramp)
        "invites_per_day": (10, 35),  # follows the ramp
        "invites_per_week": 50,
        "pending_max": 100,
        "profile_reads_per_day": 50,
        "reads_per_company_per_day": 3,
        "min_gap_seconds": 120,
        "linkedin_max_unanswered": 1,
        "gaps": {"linkedin_invite": (300, 900)},  # 5-15 min
        "hours": _LAW_HOURS,
    },
    ("linkedin", "full"): {
        "per_day": 25,  # this campaign's share of the account's day (first messages)
        "daily_actions": 50,  # about 25 requests plus reads
        "invites_per_day": (20, 25),
        "invites_per_week": (80, 100),
        "pending_max": (100, 150),  # under 150: withdraw old ones
        "profile_reads_per_day": 50,
        "reads_per_company_per_day": 3,
        "min_gap_seconds": 120,
        "linkedin_max_unanswered": 1,
        "gaps": {"linkedin_invite": (180, 600)},  # 3-10 min
        "hours": _LAW_HOURS,  # weekends work but look less human
    },
    ("whatsapp", "warmup"): {
        "per_day": 20,  # this campaign's share of the account's day (first messages)
        "whatsapp_new_chats_per_day": (10, 20),  # 10 (days 1-3), 15 (days 4-7), then 20
        "min_gap_seconds": 20,
        "whatsapp_per_person_day": 1,
        "whatsapp_per_person_week": 2,
        "whatsapp_max_unanswered": 2,
        "gaps": {"whatsapp": (300, 900)},  # 5-15 min
        "hours": _LAW_HOURS,
    },
    ("whatsapp", "full"): {
        "per_day": 20,  # this campaign's share of the account's day (first messages)
        "daily_actions": (30, 60),  # new chats plus follow-ups and replies: never below the new chats
        "whatsapp_new_chats_per_day": (20, 50),
        "min_gap_seconds": 20,
        "whatsapp_per_person_day": 1,
        "whatsapp_per_person_week": 2,
        "whatsapp_max_unanswered": 2,
        "gaps": {"whatsapp": (180, 720)},  # 3-12 min
        "hours": _LAW_HOURS,
    },
    ("email", "warmup"): {
        "email_per_inbox_per_day": (10, 20),  # none before the inbox's warm-up date, then 10-20
        "min_gap_seconds": 20,
        "hours": _LAW_HOURS_EVERY_DAY,
    },
    ("email", "full"): {
        "email_per_inbox_per_day": (30, 50),
        "min_gap_seconds": 20,
        "hours": _LAW_HOURS_EVERY_DAY,
    },
}


# ------------------------------------------------------------------------------------------ parsing


def _blank(raw: Any) -> bool:
    return raw is None or (isinstance(raw, str) and not raw.strip())


def _count(raw: Any) -> int | None:
    """A whole number >= 0, or None when it is not one."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if raw >= 0 else None
    if isinstance(raw, float) and raw.is_integer():
        return int(raw) if raw >= 0 else None
    if isinstance(raw, str) and raw.strip().isdigit():
        return int(raw.strip())
    return None


def _seconds(raw: Any) -> float | None:
    if isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if value >= 0 and value == value and value != float("inf") else None


def _hhmm(raw: Any) -> time | None:
    if isinstance(raw, time):
        return raw.replace(tzinfo=None)
    if not isinstance(raw, str):
        return None
    parts = raw.strip().split(":")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        return None
    h, m = int(parts[0]), int(parts[1])
    if h == 24 and m == 0:
        return time(23, 59, 59, 999999)  # "24:00" = end of day
    if 0 <= h <= 23 and 0 <= m <= 59:
        return time(h, m)
    return None


def _span(raw: Any) -> tuple[time, time] | None:
    if not isinstance(raw, list | tuple) or len(raw) != 2:
        return None
    start, end = _hhmm(raw[0]), _hhmm(raw[1])
    return (start, end) if start is not None and end is not None else None


def _days(raw: Any) -> frozenset[int] | None:
    if not isinstance(raw, list | tuple | set | frozenset):
        return None
    out = [_count(d) for d in raw]
    if any(d is None or d > 6 for d in out):
        return None
    return frozenset(d for d in out if d is not None)


def _holidays(raw: Any) -> frozenset[tuple[int, int]] | None:
    if not isinstance(raw, list | tuple | set | frozenset):
        return None
    out: set[tuple[int, int]] = set()
    for item in raw:
        if isinstance(item, list | tuple) and len(item) == 2:
            month, day = _count(item[0]), _count(item[1])
        elif isinstance(item, str) and len(item.strip().split("-")) == 2:
            month, day = (_count(p) for p in item.strip().split("-"))
        else:
            return None
        if month is None or day is None:
            return None
        try:
            datetime(2024, month, day)  # 2024: a leap year, so 02-29 is a date
        except ValueError:
            return None
        out.add((month, day))
    return frozenset(out)


def _pair(raw: Any) -> tuple[float, float] | None:
    if not isinstance(raw, list | tuple) or len(raw) != 2:
        return None
    low, high = _seconds(raw[0]), _seconds(raw[1])
    return (low, high) if low is not None and high is not None and low <= high else None


def _clamp(span: tuple[time, time]) -> tuple[time, time]:
    """Keep a send window inside the legal floor, whatever is stored."""
    return max(span[0], LEGAL_EARLIEST), min(span[1], LEGAL_LATEST)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


# ------------------------------------------------------------------------------------------ defaults


def _default_hours(channel: str) -> Hours:
    from paralax.compliance.uae import UAE_RULES

    first = UAE_RULES["allowed_hours"]
    reply = UAE_RULES.get("reply_hours") or first
    days = set(first["weekdays"])
    if channel in {str(c).lower() for c in UAE_RULES.get("weekend_channels") or []}:
        days |= {5, 6}
    friday_end = UAE_RULES.get("friday_end")
    return Hours(
        days=frozenset(days),
        first=(_hhmm(first["start"]), _hhmm(first["end"])),  # type: ignore[arg-type]
        friday_end=_hhmm(friday_end) if friday_end else None,
        reply=(_hhmm(reply["start"]), _hhmm(reply["end"])),  # type: ignore[arg-type]
        holidays=frozenset(),  # the pack has no holiday today (send-only campaigns keep their own)
    )


def _default_gaps() -> dict[str, tuple[float, float]]:
    from paralax.orchestrator.send_planner import PACING

    def gap(channel: str, key: str) -> tuple[float, float]:
        raw = (PACING.get(channel) or {}).get(key)
        return _pair(raw) or (0.0, 0.0)

    return {
        "linkedin_invite": gap("linkedin", "new_chat_gap_seconds"),
        "linkedin_message": gap("linkedin", "follow_up_gap_seconds"),
        "whatsapp": gap("whatsapp", "new_chat_gap_seconds"),
        "email": gap("email", "new_chat_gap_seconds"),
    }


def _default_mode(account: SendingAccount, now: datetime) -> Mode:
    channel = account.channel
    if channel == "linkedin":
        from paralax.orchestrator.linkedin_budget import ramp_running

        return "warmup" if ramp_running(account, now) else "full"
    if channel == "whatsapp":
        # warmup.py ramps a number (10/15 steps, then holds until a raise) unless it is pre-warmed or a raise
        # was applied.
        return "full" if account.prewarmed or account.approved_raise_decision_id else "warmup"
    if channel == "email":
        from paralax.services.email_inboxes import warming_until

        return "warmup" if warming_until(account, now) is not None else "full"
    return "full"


# ------------------------------------------------------------------------------------------ resolvers


def account_limits(account: SendingAccount, now: datetime) -> AccountLimits:
    """The account's limits: its stored settings over today's defaults."""
    from paralax.compliance.uae import UAE_RULES
    from paralax.orchestrator.linkedin_budget import PROFILE_READ_DAILY_CAP, READS_PER_COMPANY_PER_DAY
    from paralax.orchestrator.send_planner import pacing
    from paralax.services.email_inboxes import INBOX_CEILING

    stored = (account.config or {}).get(ACCOUNT_KEY)
    stored = stored if isinstance(stored, Mapping) else {}
    li = UAE_RULES["linkedin"]
    volume = int(account.current_daily_volume or 0)

    def count(key: str, default: int) -> int:
        raw = stored.get(key)
        value = None if _blank(raw) else _count(raw)
        return default if value is None else value

    raw_chats = stored.get("whatsapp_new_chats_per_day")
    new_chats = None if _blank(raw_chats) else _count(raw_chats)
    raw_gap = stored.get("min_gap_seconds")
    gap = None if _blank(raw_gap) else _seconds(raw_gap)
    raw_mode = stored.get("mode")
    mode: Mode = raw_mode if raw_mode in MODES else _default_mode(account, now)  # type: ignore[assignment]
    rested = _aware(account.rested_until)
    throttled = (account.health or {}).get("state") == "throttled" or (
        rested is not None and rested > (_aware(now) or now)
    )
    # WhatsApp full sending with the owner's new chats a day and no daily actions of their own: the number's
    # day is never below its new chats (final review, 13 Dec 2026), else the figure is silently capped.
    daily_default = volume
    if account.channel == "whatsapp" and mode == "full" and new_chats is not None:
        daily_default = max(volume, new_chats)
    return AccountLimits(
        mode=mode,
        daily_actions=count("daily_actions", daily_default),
        invites_per_day=count("invites_per_day", int(li["owner_invites_per_day"])),
        invites_per_week=count("invites_per_week", int(li["owner_invites_per_week"])),
        pending_max=count("pending_max", int(li["owner_pending_invites_max"])),
        profile_reads_per_day=count("profile_reads_per_day", PROFILE_READ_DAILY_CAP),
        reads_per_company_per_day=count("reads_per_company_per_day", READS_PER_COMPANY_PER_DAY),
        whatsapp_new_chats_per_day=new_chats,
        email_per_inbox_per_day=count(
            "email_per_inbox_per_day", volume if account.channel == "email" else INBOX_CEILING
        ),
        min_gap_seconds=float(pacing(account.channel)["min_any_gap_seconds"]) if gap is None else gap,
        throttled=throttled,
    )


def _read_hours(raw: Any) -> dict[str, Any]:
    """The readable keys of one stored hours block, parsed (``days``, ``first``, ``reply`` clamped to the
    legal floor, ``friday_end`` (None = no Friday cut), ``holidays``). Blank or unreadable keys are left out,
    so the caller keeps its own value for them."""
    if not isinstance(raw, Mapping):
        return {}
    out: dict[str, Any] = {}
    days = None if _blank(raw.get("days")) else _days(raw.get("days"))
    if days is not None:
        out["days"] = days
    for key in ("first", "reply"):
        span = None if _blank(raw.get(key)) else _span(raw.get(key))
        if span is not None:
            out[key] = _clamp(span)
    raw_friday = raw.get("friday_end")
    if raw_friday is False or (isinstance(raw_friday, str) and raw_friday.strip().lower() in NO_FRIDAY_CUT):
        out["friday_end"] = None
    elif not _blank(raw_friday) and _hhmm(raw_friday) is not None:
        out["friday_end"] = _hhmm(raw_friday)
    holidays = None if _blank(raw.get("holidays")) else _holidays(raw.get("holidays"))
    if holidays is not None:
        out["holidays"] = holidays
    return out


def _hours_for(channel: str, raw: Any) -> Hours:
    base = _default_hours(channel)
    return replace(base, **_read_hours(raw))


def stored_hours(campaign: Campaign | None, channel: str) -> dict[str, Any]:
    """Only the hours keys the campaign stores readably for ``channel``, parsed as :class:`Hours` fields.
    For a caller with its own fallback for the rest (send-only campaigns fall back to their own days and
    hours, and keep 1 January, not the pack's)."""
    return _read_hours(stored_hours_block(campaign, channel))


def stored_hours_block(campaign: Campaign | None, channel: str) -> Mapping[str, Any] | None:
    """The campaign's stored hours block for ``channel`` as stored (``limits.hours.<channel>``), or None when
    it has no readable key. For a record that carries it to code without the campaign (agents)."""
    stored = ((campaign.options or {}) if campaign is not None else {}).get(CAMPAIGN_KEY)
    hours = stored.get("hours") if isinstance(stored, Mapping) else None
    raw = hours.get(channel) if isinstance(hours, Mapping) else None
    return raw if isinstance(raw, Mapping) and _read_hours(raw) else None


def channel_hours(channel: str, raw: Any) -> Hours | None:
    """A stored hours block read over ``channel``'s defaults; None when it has no readable key (then the
    caller keeps its own rule, which for some copies differs from the channel default, e.g. Mon-Fri working
    days for email)."""
    if channel not in CHANNELS or not _read_hours(raw):
        return None
    return _hours_for(channel, raw)


def hours_if_set(campaign: Campaign | None, channel: str) -> Hours | None:
    """The campaign's days and hours for ``channel`` when it sets them readably, else None (today's rule)."""
    return channel_hours(channel, stored_hours_block(campaign, channel))


def campaign_limits(campaign: Campaign | None) -> CampaignLimits:
    """The campaign's limits: its stored settings over today's defaults (``None`` = no campaign: defaults)."""
    from paralax.compliance.uae import UAE_RULES
    from paralax.orchestrator.linkedin_budget import READ_DAYS, READ_GAP_SECONDS, READ_HOURS

    stored = ((campaign.options or {}) if campaign is not None else {}).get(CAMPAIGN_KEY)
    stored = stored if isinstance(stored, Mapping) else {}
    raw_hours = stored.get("hours") if isinstance(stored.get("hours"), Mapping) else {}
    raw_gaps = stored.get("gaps") if isinstance(stored.get("gaps"), Mapping) else {}
    gaps = _default_gaps()
    for key in GAP_KEYS:
        value = None if _blank(raw_gaps.get(key)) else _pair(raw_gaps.get(key))
        if value is not None:
            gaps[key] = value

    cap = UAE_RULES.get("whatsapp_recipient_cap") or {}
    defaults = {
        "whatsapp_per_person_day": int(cap.get("per_day", 1)),
        "whatsapp_per_person_week": int(cap.get("per_rolling_week", 2)),
        "whatsapp_max_unanswered": int(UAE_RULES["whatsapp"]["max_unanswered"]),
        "linkedin_max_unanswered": int(UAE_RULES["linkedin"]["max_unanswered_messages"]),
    }
    counts: dict[str, int] = {}
    for key, default in defaults.items():
        raw = stored.get(key)
        value = None if _blank(raw) else _count(raw)
        counts[key] = default if value is None else value

    read_days = None if _blank(stored.get("read_days")) else _days(stored.get("read_days"))
    read_hours = None if _blank(stored.get("read_hours")) else _span(stored.get("read_hours"))
    read_gap = None if _blank(stored.get("read_gap_seconds")) else _pair(stored.get("read_gap_seconds"))
    raw_per_day = stored.get("per_day") if isinstance(stored.get("per_day"), Mapping) else {}
    per_day: dict[str, int | None] = {
        ch: None if _blank(raw_per_day.get(ch)) else _count(raw_per_day.get(ch)) for ch in CHANNELS
    }
    if campaign is not None:
        from paralax.domain.send_only import is_send_only

        if is_send_only(campaign):
            per_day["linkedin"] = None  # its own send-only per-day applies
    return CampaignLimits(
        per_day=MappingProxyType(per_day),
        hours={ch: _hours_for(ch, raw_hours.get(ch)) for ch in CHANNELS},
        gaps=gaps,
        read_days=READ_DAYS if read_days is None else read_days,
        read_hours=read_hours or (time(READ_HOURS[0]), time(READ_HOURS[1])),
        read_gap_seconds=read_gap or (float(READ_GAP_SECONDS[0]), float(READ_GAP_SECONDS[1])),
        **counts,
    )


def campaign_sets(campaign: Campaign | None, key: str) -> bool:
    """Does the campaign store a readable value for ``key`` (a count field, or ``hours.<channel>``)? For the
    few places where a campaign value must win over another override only when the owner set it."""
    stored = ((campaign.options or {}) if campaign is not None else {}).get(CAMPAIGN_KEY)
    if not isinstance(stored, Mapping):
        return False
    if key.startswith("hours."):
        hours = stored.get("hours")
        raw = hours.get(key.split(".", 1)[1]) if isinstance(hours, Mapping) else None
        return isinstance(raw, Mapping) and any(not _blank(raw.get(k)) for k in HOURS_KEYS)
    if key.startswith("per_day."):
        return campaign_limits(campaign).per_day.get(key.split(".", 1)[1]) is not None
    raw = stored.get(key)
    return not _blank(raw) and _count(raw) is not None


def account_sets(account: SendingAccount, key: str) -> bool:
    """Does the account store a readable value for ``key`` (``mode`` or a count field)? For the places where
    an unset account must keep today's behaviour exactly (the WhatsApp warm-up's pre-warmed path)."""
    stored = (account.config or {}).get(ACCOUNT_KEY)
    if not isinstance(stored, Mapping):
        return False
    raw = stored.get(key)
    if key == "mode":
        return raw in MODES
    return not _blank(raw) and _count(raw) is not None


# ------------------------------------------------------------------------------------------ checks


def check_account_values(channel: str, values: Mapping[str, Any]) -> dict[str, str]:
    """Errors (field -> message) in account settings for ``channel``: types only, no ceilings."""
    errors: dict[str, str] = {}
    allowed = {"mode", *ACCOUNT_FIELDS.get(channel, ())}
    for key, raw in values.items():
        if key not in allowed:
            errors[key] = f"Not a setting for a {channel} account."
        elif _blank(raw):
            continue  # empty = use the default
        elif key == "mode":
            if raw not in MODES:
                errors[key] = "Pick warm-up or full sending."
        elif key in _COUNT_FIELDS:
            if _count(raw) is None:
                errors[key] = "Enter a whole number, 0 or more."
        elif key == "min_gap_seconds" and _seconds(raw) is None:
            errors[key] = "Enter a number of seconds, 0 or more."
    return errors


def _check_span(errors: dict[str, str], field: str, raw: Any, *, legal: bool) -> None:
    span = _span(raw)
    if span is None:
        errors[field] = "Enter a start and an end as HH:MM."
    elif span[0] >= span[1]:
        errors[field] = "The start must be before the end."
    elif legal and (span[0] < LEGAL_EARLIEST or span[1] > LEGAL_LATEST):
        errors[field] = "Sends must stay inside 08:00-21:00 Dubai time (the law)."


def check_campaign_values(values: Mapping[str, Any]) -> dict[str, str]:
    """Errors (field -> message) in campaign settings: types, order and the legal hours floor; no ceilings.
    Field names are dotted paths, e.g. ``hours.whatsapp.first``."""
    errors: dict[str, str] = {}
    for key, raw in values.items():
        if key not in _CAMPAIGN_KEYS:
            errors[key] = "Not a campaign setting."
        elif _blank(raw):
            continue
        elif key == "hours":
            _check_hours(errors, raw)
        elif key == "gaps":
            _check_gaps(errors, raw)
        elif key == "per_day":
            _check_per_day(errors, raw)
        elif key in _CAMPAIGN_COUNT_FIELDS:
            if _count(raw) is None:
                errors[key] = "Enter a whole number, 0 or more."
        elif key == "read_days":
            if _days(raw) is None:
                errors[key] = "Pick days from Monday to Sunday."
        elif key == "read_hours":
            _check_span(errors, key, raw, legal=False)
        elif key == "read_gap_seconds" and _pair(raw) is None:
            errors[key] = "Enter a shortest and a longest gap in seconds, shortest first."
    return errors


def _check_hours(errors: dict[str, str], raw: Any) -> None:
    if not isinstance(raw, Mapping):
        errors["hours"] = "Hours are set per channel."
        return
    for channel, spec in raw.items():
        base = f"hours.{channel}"
        if channel not in CHANNELS:
            errors[base] = "Not a channel."
            continue
        if _blank(spec):
            continue
        if not isinstance(spec, Mapping):
            errors[base] = "Hours are days, first-message hours, a Friday end, reply hours and holidays."
            continue
        for key, value in spec.items():
            field = f"{base}.{key}"
            if key not in HOURS_KEYS:
                errors[field] = "Not an hours setting."
            elif _blank(value):
                continue
            elif key == "days":
                if _days(value) is None:
                    errors[field] = "Pick days from Monday to Sunday."
            elif key in ("first", "reply"):
                _check_span(errors, field, value, legal=True)
            elif key == "friday_end":
                if value is False or (isinstance(value, str) and value.strip().lower() in NO_FRIDAY_CUT):
                    continue
                end = _hhmm(value)
                if end is None:
                    errors[field] = "Enter a time as HH:MM, or none."
                elif not LEGAL_EARLIEST < end <= LEGAL_LATEST:
                    errors[field] = "The Friday end must be inside 08:00-21:00 Dubai time."
            elif key == "holidays" and _holidays(value) is None:
                errors[field] = "Enter dates as MM-DD, e.g. 01-01."


def _check_per_day(errors: dict[str, str], raw: Any) -> None:
    if not isinstance(raw, Mapping):
        errors["per_day"] = "First messages a day are set per channel."
        return
    for channel, value in raw.items():
        field = f"per_day.{channel}"
        if channel not in CHANNELS:
            errors[field] = "Not a channel."
        elif not _blank(value) and _count(value) is None:
            errors[field] = "Enter a whole number, 0 or more."


def _check_gaps(errors: dict[str, str], raw: Any) -> None:
    if not isinstance(raw, Mapping):
        errors["gaps"] = "Gaps are set per channel."
        return
    for key, value in raw.items():
        field = f"gaps.{key}"
        if key not in GAP_KEYS:
            errors[field] = "Not a gap setting."
        elif not _blank(value) and _pair(value) is None:
            errors[field] = "Enter a shortest and a longest gap in seconds, shortest first."


# ------------------------------------------------------------------------------------------ warnings


def warnings_for(
    channel: str,
    acc: AccountLimits | None,
    camp: CampaignLimits | None,
    *,
    account_age_days: int | None,
) -> list[str]:
    """Plain-English warnings for values above the known danger lines. They never block saving."""
    out: list[str] = []
    if acc is not None:
        if channel == "linkedin":
            if acc.invites_per_week > LINKEDIN_INVITES_WEEK_DANGER:
                out.append(
                    f"{acc.invites_per_week} invitations a week is above LinkedIn's own figure of about "
                    f"{LINKEDIN_INVITES_WEEK_DANGER}: the account may be restricted."
                )
            if acc.invites_per_day > LINKEDIN_INVITES_DAY_DANGER:
                out.append(
                    f"{acc.invites_per_day} invitations a day is above {LINKEDIN_INVITES_DAY_DANGER}: "
                    "LinkedIn watches daily bursts."
                )
            if acc.pending_max > LINKEDIN_PENDING_DANGER:
                out.append(
                    f"{acc.pending_max} invitations waiting is above {LINKEDIN_PENDING_DANGER}: "
                    "withdraw old ones instead."
                )
            if acc.min_gap_seconds < LINKEDIN_GAP_DANGER_SECONDS:
                out.append(
                    f"A gap under {LINKEDIN_GAP_DANGER_SECONDS // 60} minutes between LinkedIn actions "
                    "looks like a machine."
                )
        elif acc.min_gap_seconds < ANY_GAP_DANGER_SECONDS:
            out.append(
                f"A gap under {ANY_GAP_DANGER_SECONDS} seconds between two sends looks like a machine."
            )
        if channel == "whatsapp" and (acc.whatsapp_new_chats_per_day or 0) > WHATSAPP_NEW_CHATS_DANGER:
            out.append(
                f"{acc.whatsapp_new_chats_per_day} new chats a day is above {WHATSAPP_NEW_CHATS_DANGER} "
                "for one number: WhatsApp may ban it."
            )
        if channel == "email" and acc.email_per_inbox_per_day > EMAIL_PER_INBOX_DANGER:
            out.append(
                f"{acc.email_per_inbox_per_day} emails a day from one inbox is above "
                f"{EMAIL_PER_INBOX_DANGER}: deliverability suffers."
            )
        if acc.mode == "full" and account_age_days is not None and account_age_days < NEW_ACCOUNT_DAYS:
            out.append(
                f"Full sending on an account connected {account_age_days} days ago: an account new to "
                f"Paralax should warm up for {NEW_ACCOUNT_DAYS} days."
            )
    if camp is not None:
        out += _campaign_warnings(channel, camp)
    return out


def _campaign_warnings(channel: str, camp: CampaignLimits) -> list[str]:
    out: list[str] = []
    hours = camp.hours.get(channel)
    if hours is not None:
        if channel != "email" and hours.days & {5, 6}:
            out.append("Sending on Saturday or Sunday: the UAE weekend; it looks less human.")
        if hours.first[0] < RESOLUTION_START or hours.first[1] > RESOLUTION_END:
            out.append(
                "First messages outside 09:00-18:00 are outside Cabinet Resolution 56/2024's marketing hours."
            )
        if hours.friday_end is None and 4 in hours.days:
            out.append("No Friday cut: Friday is a half day in the UAE (prayer at 13:15).")
    if channel == "whatsapp":
        if camp.whatsapp_per_person_day > 1:
            out.append(f"{camp.whatsapp_per_person_day} WhatsApp messages a day to one person reads as spam.")
        if camp.whatsapp_per_person_week > 2:
            out.append(
                f"{camp.whatsapp_per_person_week} WhatsApp messages a week to one person reads as spam."
            )
    gap_keys = {"linkedin": ("linkedin_invite", "linkedin_message"), "whatsapp": ("whatsapp",)}
    floor = LINKEDIN_GAP_DANGER_SECONDS if channel == "linkedin" else ANY_GAP_DANGER_SECONDS
    for key in gap_keys.get(channel, ()):
        low = camp.gaps.get(key, (floor, floor))[0]
        if low < floor:
            out.append(f"A gap of {low:g} seconds ({key.replace('_', ' ')}) is under {floor:g} seconds.")
    return out
