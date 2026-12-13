"""Send-only LinkedIn campaigns (owner, 10 Dec 2026): "Just send LinkedIn connection requests".

The owner already has the list (people, LinkedIn links, companies, a note per person). A send-only campaign
skips every research agent and only sends connection requests from one connected LinkedIn account, at a pace
the owner sets and can change at any time. Every request still goes through ``message.send``: all nine send
gates and the outbox. Pure code here (no database): settings, hours, the note template and its checks, the
header mapping of an uploaded list and the finish-date projection. Database work: ``services.send_only``;
planning and the step before each send: ``orchestrator.send_only``.

Owner decisions (10 Dec 2026, ``docs/decisions/2026-12-10-send-only-campaigns.md``):
- D2: a send-only campaign chooses its own days (weekends allowed) and hours inside 08:00-21:00 Dubai.
  Friday still ends at 11:30 and nothing goes out on 1 January. Other campaigns keep Mon-Fri 09:00-18:00.

Campaign limits (owner, 12 Dec 2026, ``docs/superpowers/specs/2026-12-12-campaign-limits-design.md``): no
fixed ceiling on the per-day or the gap (above 25 a day or under 3 minutes the page warns and still saves; the
account's own limits still apply). When the campaign's sending limits set LinkedIn days and hours
(``limits.hours.linkedin``), those are this campaign's days and hours, key by key; a key that is not set or
can't be read falls back to the settings stored here. 1 January stays a default holiday and the Friday cut
stays 11:30 unless those limits change them. Everything stays inside the legal floor (08:00-21:00 Dubai).
- D4: the "too similar to another message to the same company" check does not apply (the owner's template).
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from paralax.services.campaign_limits import LEGAL_EARLIEST, LEGAL_LATEST, stored_hours

DUBAI = ZoneInfo("Asia/Dubai")
MODE_KEY = "mode"
SEND_ONLY = "send_only"
SETTINGS_KEY = "send_only"  # Campaign.options[SETTINGS_KEY]: the pacing settings below

DAY_NAMES: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_WORDS = {
    "mon": "Mon",
    "tue": "Tue",
    "wed": "Wed",
    "thu": "Thu",
    "fri": "Fri",
    "sat": "Sat",
    "sun": "Sun",
}
EARLIEST = LEGAL_EARLIEST  # the legal floor: every send inside 08:00-21:00 Dubai, whatever is set
LATEST = LEGAL_LATEST
FRIDAY_END = time(11, 30)  # default (owner decision G6): Friday is a half day; campaign limits may change it
HOLIDAYS: frozenset[tuple[int, int]] = frozenset({(1, 1)})  # (month, day): 1 January by default (D2)

PER_DAY_DEFAULT = 15
PER_DAY_WARN = 25  # above this the page warns (the account's default invitations a day); still saves
GAP_FLOOR_MINUTES = 3  # the old locked LinkedIn floor (send_planner PACING): under it the page warns
GAP_MAX_MINUTES = 240
NOTE_MAX_DEFAULT = 200  # a free LinkedIn account's note limit
NOTE_MAX_LIMIT = 300  # never above the UAE pack's note_max_chars
TEMPLATE_MAX = 600


# ------------------------------------------------------------------------------------------ settings


@dataclass(frozen=True)
class Settings:
    per_day: int = PER_DAY_DEFAULT
    days: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri")
    start: str = "09:00"
    end: str = "18:00"
    gap_min: int = 20  # minutes between two of this campaign's requests (random between min and max)
    gap_max: int = 40
    finish_by: date | None = None
    account_id: str | None = None
    template: str = ""
    note_max: int = NOTE_MAX_DEFAULT
    # From the campaign's limits only (``limits.hours.linkedin``), never stored in these settings:
    friday_end: time | None = FRIDAY_END  # None = no Friday cut
    holidays: frozenset[tuple[int, int]] = HOLIDAYS
    hours_from_limits: bool = False  # days or hours come from the campaign's sending limits

    def as_dict(self) -> dict[str, Any]:
        return {
            "per_day": self.per_day,
            "days": list(self.days),
            "start": self.start,
            "end": self.end,
            "gap_min": self.gap_min,
            "gap_max": self.gap_max,
            "finish_by": self.finish_by.isoformat() if self.finish_by else None,
            "account_id": self.account_id,
            "template": self.template,
            "note_max": self.note_max,
        }

    @property
    def start_time(self) -> time:
        return _hhmm(self.start) or time(9, 0)

    @property
    def end_time(self) -> time:
        return _hhmm(self.end) or time(18, 0)

    @property
    def days_label(self) -> str:
        return ", ".join(DAY_WORDS[d] for d in DAY_NAMES if d in self.days) or "no days"


def is_send_only(campaign: Any) -> bool:
    """True for a "Just send LinkedIn connection requests" campaign."""
    if campaign is None:
        return False
    return (getattr(campaign, "options", None) or {}).get(MODE_KEY) == SEND_ONLY


def _hhmm(raw: Any) -> time | None:
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(raw or ""))
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if h == 24 and mi == 0:
        return time(23, 59)
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        return None
    return time(h, mi)


def _int(raw: Any, default: int) -> int:
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return default


def settings_of(campaign: Any) -> Settings:
    """The stored settings, with defaults for anything missing or unreadable (never raises). The campaign's
    LinkedIn days and hours from its sending limits replace the stored ones, key by key (see the module
    docstring). For sending; the settings form and its change log use :func:`own_settings_of`."""
    return with_limits_hours(own_settings_of(campaign), campaign)


def own_settings_of(campaign: Any) -> Settings:
    """The settings stored on the campaign (``options["send_only"]``) without the limits overlay, with
    defaults for anything missing or unreadable (never raises). What the settings form shows and saves, so a
    save never copies the limits' days and hours into the campaign's own."""
    raw = (getattr(campaign, "options", None) or {}).get(SETTINGS_KEY) if campaign is not None else None
    s, _errors = check_settings(raw if isinstance(raw, dict) else {}, lenient=True)
    return s


def with_limits_hours(s: Settings, campaign: Any) -> Settings:
    """``s`` with the campaign's ``limits.hours.linkedin`` days, first-message hours, Friday end and holidays
    where they are set and readable; the rest stay as stored (not the pack's)."""
    if campaign is None or not isinstance(getattr(campaign, "options", None), dict):
        return s
    hours = stored_hours(campaign, "linkedin")
    changes: dict[str, Any] = {}
    if "days" in hours:
        changes["days"] = tuple(DAY_NAMES[i] for i in sorted(hours["days"]))
    if "first" in hours:
        start, end = hours["first"]
        if start < end:
            changes["start"], changes["end"] = start.strftime("%H:%M"), end.strftime("%H:%M")
    for key in ("friday_end", "holidays"):
        if key in hours:
            changes[key] = hours[key]
    if not changes:
        return s
    return replace(s, **changes, hours_from_limits=True)


def settings_warnings(s: Settings, *, invites_per_day: int | None = None) -> list[str]:
    """Plain-English warnings for values past the known danger lines; they never block saving (owner, 12 Dec
    2026). ``invites_per_day``: the account's own invitations a day, when known."""
    out: list[str] = []
    cap = PER_DAY_WARN if invites_per_day is None else invites_per_day
    if s.per_day > cap:
        out.append(
            f"{s.per_day} requests a day is above the account's {cap} invitations a day: the account's limit "
            "stops the sends at that number."
        )
    if s.gap_min < GAP_FLOOR_MINUTES:
        out.append(
            f"A gap under {GAP_FLOOR_MINUTES} minutes between two requests looks like a machine to LinkedIn."
        )
    return out


def check_settings(raw: dict[str, Any], *, lenient: bool = False) -> tuple[Settings, dict[str, str]]:
    """Read and check the settings form. Returns (settings, errors); with ``lenient`` a bad value falls back
    to its default instead of being an error (used when reading what is stored)."""
    d = Settings()
    errors: dict[str, str] = {}

    # no ceiling (owner, 12 Dec 2026): above the account's invitations a day, settings_warnings() warns
    per_day = _int(raw.get("per_day"), d.per_day) if raw.get("per_day") not in (None, "") else d.per_day
    if per_day < 1:
        errors["per_day"] = "Per day is a whole number, 1 or more."
        per_day = 1

    days_raw = raw.get("days")
    if isinstance(days_raw, str):
        days_raw = [x for x in re.split(r"[,\s]+", days_raw) if x]
    days = tuple(d2 for d2 in DAY_NAMES if d2 in {str(x).strip().lower()[:3] for x in (days_raw or [])})
    if days_raw is None or (not days_raw and lenient):
        days = d.days
    if not days:
        errors["days"] = "Pick at least one day."
        days = d.days

    start = _hhmm(raw.get("start")) if raw.get("start") not in (None, "") else d.start_time
    end = _hhmm(raw.get("end")) if raw.get("end") not in (None, "") else d.end_time
    if start is None or end is None:
        errors["hours"] = "Write the hours as HH:MM, for example 09:00 and 18:00."
        start, end = d.start_time, d.end_time
    elif start < EARLIEST or end > LATEST or start >= end:
        errors["hours"] = "The hours must fit inside 08:00-21:00 Dubai time, and From must be before To."
        start, end = max(start, EARLIEST), min(end, LATEST)
        if start >= end:
            start, end = d.start_time, d.end_time

    gap_min = _int(raw.get("gap_min"), d.gap_min) if raw.get("gap_min") not in (None, "") else d.gap_min
    gap_max = _int(raw.get("gap_max"), d.gap_max) if raw.get("gap_max") not in (None, "") else d.gap_max
    # under GAP_FLOOR_MINUTES settings_warnings() warns (owner, 12 Dec 2026); the account's gap still applies
    if gap_min < 0 or gap_max > GAP_MAX_MINUTES or gap_min > gap_max:
        errors["gaps"] = (
            f"The gap is in minutes: 0 or more, at most {GAP_MAX_MINUTES}, and the smallest gap can't be "
            "bigger than the largest."
        )
        gap_min = max(gap_min, 0)
        gap_max = min(max(gap_max, gap_min), GAP_MAX_MINUTES)
        gap_min = min(gap_min, gap_max)

    finish_by: date | None = None
    fb = raw.get("finish_by")
    if isinstance(fb, date):
        finish_by = fb
    elif fb not in (None, ""):
        try:
            finish_by = date.fromisoformat(str(fb).strip())
        except ValueError:
            errors["finish_by"] = "Pick a date for Finish by, or leave it empty."

    account_id = str(raw.get("account_id") or "").strip() or None

    template = str(raw.get("template") or "").strip()
    if len(template) > TEMPLATE_MAX:
        errors["template"] = f"Keep the template under {TEMPLATE_MAX} characters."
        template = template[:TEMPLATE_MAX]

    note_max = _int(raw.get("note_max"), d.note_max) if raw.get("note_max") not in (None, "") else d.note_max
    if not 50 <= note_max <= NOTE_MAX_LIMIT:
        errors["note_max"] = (
            f"The note limit is between 50 and {NOTE_MAX_LIMIT} characters (LinkedIn's limit)."
        )
        note_max = min(max(note_max, 50), NOTE_MAX_LIMIT)

    s = Settings(
        per_day=per_day,
        days=days,
        start=start.strftime("%H:%M"),
        end=end.strftime("%H:%M"),
        gap_min=gap_min,
        gap_max=gap_max,
        finish_by=finish_by,
        account_id=account_id,
        template=template,
        note_max=note_max,
    )
    return s, ({} if lenient else errors)


# ------------------------------------------------------------------------------------------ hours (D2)


def allowed_at(s: Settings, t: datetime) -> bool:
    """May this campaign send (or read a profile for a send) at ``t``? Its own days and hours, inside
    08:00-21:00 Dubai; Friday only before its Friday end (11:30 by default); never on a holiday (1 January by
    default) (owner, 10 Dec 2026, D2; the campaign's limits may change the Friday end and holidays)."""
    if t is None or t.tzinfo is None:
        return False
    local = t.astimezone(DUBAI)
    if (local.month, local.day) in s.holidays:
        return False
    if DAY_NAMES[local.weekday()] not in s.days:
        return False
    now_t = local.time().replace(tzinfo=None)
    start, end = max(s.start_time, EARLIEST), min(s.end_time, LATEST)
    if not start <= now_t < end:
        return False
    return not (local.weekday() == 4 and s.friday_end is not None and now_t >= s.friday_end)


def window_minutes(s: Settings, day: date, *, after: datetime | None = None) -> float:
    """Minutes this campaign may send on ``day`` (Dubai), from ``after`` when it falls on that day."""
    if (day.month, day.day) in s.holidays or DAY_NAMES[day.weekday()] not in s.days:
        return 0.0
    start = datetime.combine(day, max(s.start_time, EARLIEST), tzinfo=DUBAI)
    end_t = min(s.end_time, LATEST)
    if day.weekday() == 4 and s.friday_end is not None:
        end_t = min(end_t, s.friday_end)
    end = datetime.combine(day, end_t, tzinfo=DUBAI)
    if after is not None:
        start = max(start, after.astimezone(DUBAI))
    return max(0.0, (end - start).total_seconds() / 60)


def next_open(s: Settings, after: datetime, *, horizon_days: int = 14) -> datetime | None:
    """The next time this campaign may send, at or after ``after`` (minute resolution)."""
    local = after.astimezone(DUBAI)
    for i in range(horizon_days + 1):
        day = local.date() + timedelta(days=i)
        if window_minutes(s, day) <= 0:
            continue
        start = datetime.combine(day, max(s.start_time, EARLIEST), tzinfo=DUBAI)
        if i == 0 and after > start:
            if allowed_at(s, after):
                return after
            continue
        return start
    return None


# ------------------------------------------------------------------------------------------ the list


HEADER_WORDS: dict[str, tuple[str, ...]] = {
    "url": (
        "url",
        "linkedin",
        "linkedin url",
        "linkedin link",
        "linkedin profile",
        "linkedin profile url",
        "profile",
        "profile url",
        "profile link",
    ),
    "name": ("name", "full name", "person", "contact", "contact name", "person name"),
    "first": ("first name", "firstname", "first"),
    "company": ("company", "company name", "dealer", "dealer name", "business", "business name"),
    "title": ("title", "seniority", "designation", "role", "position", "job title"),
    "note": (
        "note",
        "message",
        "connection note",
        "connection request",
        "connection message",
        "connection request note",
        "invite note",
    ),
    "order": ("order", "#", "rank", "priority", "no", "sr", "sr no", "s no"),
    "status": ("status", "sent"),
    "sent_at": ("sent at", "sent on", "sent date", "date sent", "date"),
}
SENT_WORDS = frozenset({"sent", "yes", "y", "true", "1", "x", "invited", "requested", "done", "invite sent"})
CONNECTED_WORDS = frozenset({"accepted", "connected"})
SKIPPED_WORDS = frozenset({"skipped", "skip", "removed", "do not send", "don't send", "dont send"})
TO_SEND_WORDS = frozenset(
    {"", "pending", "to send", "not sent", "new", "todo", "to do", "no", "n", "false", "0"}
)


def norm_header(h: str) -> str:
    h = re.sub(r"[_:\-./]+", " ", str(h or "").strip().lower())
    return re.sub(r"\s+", " ", h).strip()


def map_headers(header: Sequence[str]) -> dict[str, int]:
    """Column index per field; matching is case-insensitive and tolerant of spaces, underscores and dashes."""
    low = [norm_header(h) for h in header]
    out: dict[str, int] = {}
    for key, words in HEADER_WORDS.items():
        for w in words:
            if w in low and key not in out and low.index(w) not in out.values():
                out[key] = low.index(w)
                break
    return out


def status_of(raw: str) -> str | None:
    """'send' | 'sent' | 'connected' | 'skipped', or None when the word is not understood."""
    v = re.sub(r"\s+", " ", str(raw or "").strip().lower())
    if v in TO_SEND_WORDS:
        return "send"
    if v in SENT_WORDS or v.startswith("sent"):
        return "sent"
    if v in CONNECTED_WORDS:
        return "connected"
    if v in SKIPPED_WORDS or v.startswith("skip"):
        return "skipped"
    return None


def profile_key(url: str) -> str:
    """The LinkedIn link in one form, for matching and de-duplication: ``linkedin.com/in/<handle>`` (no query,
    no trailing slash, http or https, with or without www). "" when it is not a person's profile link."""
    from paralax.domain.normalize import normalize_linkedin

    raw = (url or "").strip()
    if "linkedin.com/in/" not in raw.lower():
        return ""
    key = normalize_linkedin(raw.split("#")[0])
    return key if key.startswith("linkedin.com/in/") and len(key) > len("linkedin.com/in/") else ""


def profile_url(key: str) -> str:
    return f"https://www.{key}" if key else ""


def parse_sent_at(raw: str, *, now: datetime) -> datetime | None:
    """A "sent at" cell: ISO date or date-time, dd/mm/yyyy (hh:mm), or an Excel serial day number. Dates
    without a time count as 12:00 Dubai. Never later than ``now``. None when empty or unreadable."""
    v = str(raw or "").strip()
    if not v:
        return None
    dt: datetime | None = None
    if re.fullmatch(r"\d{4,5}(\.\d+)?", v):
        days = float(v)
        if days.is_integer():
            days += 0.5  # a date without a time: 12:00
        if 20000 < days < 80000:
            dt = (datetime(1899, 12, 30) + timedelta(days=days)).replace(tzinfo=DUBAI)
    if dt is None:
        try:
            dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            dt = None
    if dt is None:
        m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})(?:[ T,]+(\d{1,2}):(\d{2}))?", v)
        if m:
            d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            y = y + 2000 if y < 100 else y
            try:
                dt = datetime(y, mo, d, int(m.group(4) or 12), int(m.group(5) or 0), tzinfo=DUBAI)
            except ValueError:
                dt = None
    if dt is None:
        return None
    if dt.tzinfo is None:
        if dt.time() == time(0, 0):
            dt = dt.replace(hour=12)
        dt = dt.replace(tzinfo=DUBAI)
    return min(dt, now)


# ------------------------------------------------------------------------------------------ the note

_COMPANY_ACCOUNT = re.compile(r"\b(?:fze|fzco|fz\s?-?\s?llc|llc|l\.l\.c\.?|trading|motors)\b|account", re.I)
_PLACEHOLDER_FIRST = re.compile(r"\{\s*first(?:\s*name)?\s*\}", re.I)
_PLACEHOLDER_COMPANY = re.compile(r"\{\s*company(?:\s*name)?\s*\}", re.I)
_GREETING_FIRST = re.compile(r"^(\s*)(?:hi|hello|hey|dear)\s+\{\s*first(?:\s*name)?\s*\}", re.I)


def looks_like_company(name: str, company: str) -> bool:
    """The row is a company or owner account, not a person: the name is the company's, or carries a company
    word (FZE, LLC, Trading, Motors) or "account"."""
    from paralax.domain.checklist import norm_name

    n = (name or "").strip()
    if not n:
        return True
    if company and norm_name(n) == norm_name(company):
        return True
    return bool(_COMPANY_ACCOUNT.search(n))


def first_name(name: str, company: str, first_col: str = "") -> str | None:
    """Who to greet: the first-name column, else the first word of the name. None = greet "Hey there"."""
    if looks_like_company(name, company):
        return None
    word = (first_col or "").strip() or (name or "").strip()
    word = re.split(r"\s+", word)[0] if word else ""
    word = word.strip(".,;:()[]\"'")
    return word or None


def render(template: str, first: str | None, company: str) -> str:
    """The template with {First} and {Company} filled in. With no first name the greeting is "Hey there"."""
    text = template or ""
    if first is None:
        text = _GREETING_FIRST.sub(lambda m: f"{m.group(1)}Hey there", text)
        text = _PLACEHOLDER_FIRST.sub("there", text)
    else:
        text = _PLACEHOLDER_FIRST.sub(first, text)
    text = _PLACEHOLDER_COMPANY.sub((company or "").strip(), text)
    return re.sub(r"[ \t]+", " ", text).strip()


_PLAIN: dict[str, str] = {
    "content:empty_body": "the note is empty",
    "content:empty_template_field": "a {placeholder} was left in the note",
    "content:link_in_first_message": "it has a link",
    "content:booking_ask_in_first_message": "it asks to book a call or meeting",
    "content:recipient_name_missing": "the person's first name is missing",
    "content:wrong_recipient_name": "it greets a different name",
    "content:company_name_missing": "the company name is missing",
    "content:other_company_named": "it names another company in this campaign",
    "content:not_exactly_one_question": "it asks more than one question",
    "content:question_not_at_end": "the question is not at the end",
    "content:too_many_words:chat": "it has 60 words or more",
    "content:price_in_first_message": "it mentions a price",
    "content:image_in_first_message": "it has an image",
    "compliance:linkedin_note_link": "it has a link",
    "compliance:linkedin_note_pitch": "it uses a sales word (price, offer, demo, book, discount, trial...)",
    "compliance:linkedin_note_too_long": "it is longer than LinkedIn allows",
    "compliance:sender_not_identified": "it doesn't say who it is from",
}


def plain(reason: str) -> str:
    if reason.startswith("content:banned_phrase:"):
        return f'it uses a banned phrase ("{reason.split(":", 2)[2]}")'
    if reason.startswith("evidence:"):
        return "it states a number or fact we have no evidence for"
    return _PLAIN.get(reason, reason)


def note_problems(
    note: str,
    *,
    first: str | None,
    company: str,
    note_max: int = NOTE_MAX_DEFAULT,
    sender_names: Iterable[str] = ("Paralax",),
    other_companies: Iterable[str] = (),
    now: datetime | None = None,
) -> list[str]:
    """Reason codes (empty = fine) from the same checks the send gates run on a connection request: the
    content checklist (no link, no booking ask, names, company name, other campaign companies, one question at
    the end, word limit, price, banned phrases), the evidence check (no unbacked numbers), and the UAE pack's
    LinkedIn note rules (no link, no pitch word, length) and sender identification. The only check left out is
    the similarity to other messages at the same company (owner, 10 Dec 2026, D4)."""
    from paralax.compliance.uae import UAE_RULES
    from paralax.domain.checklist import (
        LINK_RE,
        PRICE_RE,
        ContentContext,
        default_content_blocks,
        locked_content_blocks,
        norm_name,
    )
    from paralax.domain.evidence import check_evidence

    body = note or ""
    cc = ContentContext(
        body=body,
        channel="linkedin",
        is_first_touch=True,
        recipient_first_name=first,
        company_name=company,
        other_company_names=[c for c in other_companies if norm_name(c) != norm_name(company)],
        cited_measured_count=0,
        prior_texts_same_company=(),
        offer_led=True,  # a first message with no finding cited (as the content gate builds it)
    )
    out = locked_content_blocks(cc) + default_content_blocks(cc, {})
    names = [company, norm_name(company)] + ([first] if first else [])
    out += check_evidence(
        body, [], {}, [], company_id=None, now=now or datetime.now(DUBAI), prospect_names=names
    )
    rules = UAE_RULES["linkedin"]
    if rules.get("note_no_link") and LINK_RE.search(body):
        out.append("compliance:linkedin_note_link")
    words = "|".join(re.escape(w) for w in rules["note_pitch_words"])
    if re.search(rf"\b(?:{words})\b", body, re.IGNORECASE) or PRICE_RE.search(body):
        out.append("compliance:linkedin_note_pitch")
    if len(body) > min(int(note_max), int(rules["note_max_chars"])):
        out.append("compliance:linkedin_note_too_long")
    low = body.casefold()
    sid = UAE_RULES["sender_identification"]
    if not sid.get("connection_note_exempt") and not any(n and n.casefold() in low for n in sender_names):
        out.append("compliance:sender_not_identified")
    seen: list[str] = []
    for r in out:
        if r not in seen:
            seen.append(r)
    return seen


def sender_names_for(account: Any) -> list[str]:
    """What counts as naming the sender (the UAE pack's sender identification): our company name, or the
    account's display name when it is at least 3 characters."""
    from paralax.compliance.uae import UAE_RULES

    sid = UAE_RULES["sender_identification"]
    names = list(sid["names"])
    display = (getattr(account, "display_name", "") or "").strip()
    if sid.get("accept_display_name") and len(display) >= 3:
        names.append(display)
    return names


# ------------------------------------------------------------------------------------------ projection


@dataclass
class Projection:
    finish: date | None  # the day the last request is planned to go (None: not within the horizon)
    remaining: int
    per_day_needed: int | None = (
        None  # the per-day that would meet finish_by (None: not needed / not reachable)
    )
    finish_by_reachable: bool | None = None  # None when no finish_by is set
    notes: list[str] = field(default_factory=list)


def _slots_in(minutes: float, gap_min: int, gap_max: int) -> int:
    if minutes <= 0:
        return 0
    mean = (gap_min + gap_max) / 2
    return int(math.floor(minutes / max(mean, 1))) + 1


def _simulate(
    s: Settings,
    remaining: int,
    now: datetime,
    sent_days: Sequence[date],
    *,
    day_cap: int,
    week_cap: int,
    pending_max: int,
    pending_days: int,
    warmup_cap: Callable[[date], int | None] | None,
    sent_today: int,
    horizon_days: int,
) -> date | None:
    if remaining <= 0:
        return now.astimezone(DUBAI).date()
    counts: dict[date, int] = {}
    for d in sent_days:
        counts[d] = counts.get(d, 0) + 1
    today = now.astimezone(DUBAI).date()
    for i in range(horizon_days + 1):
        day = today + timedelta(days=i)
        minutes = window_minutes(s, day, after=now if i == 0 else None)
        slots = _slots_in(minutes, s.gap_min, s.gap_max)
        if slots <= 0:
            continue
        already = counts.get(day, 0)
        room = [s.per_day - (sent_today if i == 0 else 0), day_cap - already, slots]
        week = sum(n for d, n in counts.items() if day - timedelta(days=7) < d <= day)
        room.append(week_cap - week)
        pending = sum(n for d, n in counts.items() if day - timedelta(days=pending_days) < d <= day)
        room.append(pending_max - pending)
        if warmup_cap is not None:
            w = warmup_cap(day)
            if w is not None:
                room.append(w - already)
        n = max(0, min(min(room), remaining))
        if n:
            counts[day] = already + n
            remaining -= n
        if remaining <= 0:
            return day
    return None


def project(
    s: Settings,
    *,
    remaining: int,
    now: datetime,
    sent_days: Sequence[date] = (),
    sent_today: int = 0,
    day_cap: int | None = None,
    week_cap: int = 80,
    pending_max: int = 150,
    pending_days: int = 21,
    warmup_cap: Callable[[date], int | None] | None = None,
    horizon_days: int = 730,
) -> Projection:
    """When the last request would go, simulating day by day: this campaign's per-day, days and hours, the
    gaps, the account's caps (by default 25 a day, 80 in 7 days, 150 waiting for an answer over 21 days,
    assuming nobody accepts; the caller passes the account's own), the warm-up, the Friday cut-off and the
    holidays. ``sent_days`` are the account's earlier requests (Dubai dates; the laptop run's included),
    ``sent_today`` this campaign's requests already sent today."""
    if day_cap is None:
        from paralax.compliance.uae import UAE_RULES

        day_cap = int(UAE_RULES["linkedin"]["owner_invites_per_day"])  # the account's default
    cap = day_cap
    kw = dict(
        day_cap=cap,
        week_cap=week_cap,
        pending_max=pending_max,
        pending_days=pending_days,
        warmup_cap=warmup_cap,
        sent_today=sent_today,
        horizon_days=horizon_days,
    )
    finish = _simulate(s, remaining, now, sent_days, **kw)  # type: ignore[arg-type]
    p = Projection(finish=finish, remaining=remaining)
    if s.finish_by is not None:
        p.finish_by_reachable = finish is not None and finish <= s.finish_by
        if not p.finish_by_reachable:
            for per_day in range(1, cap + 1):
                f = _simulate(replace(s, per_day=per_day), remaining, now, sent_days, **kw)  # type: ignore[arg-type]
                if f is not None and f <= s.finish_by:
                    p.per_day_needed = per_day
                    break
    if pending_max and cap and week_cap:
        steady = min(cap, week_cap / 7, pending_max / max(pending_days, 1))
        p.notes.append(
            f"With nobody accepting, the account's limits allow about {steady:.0f} requests a day over time "
            f"({week_cap} in 7 days, {pending_max} waiting for an answer)."
        )
    return p
