"""The sending-limits card (owner, 12 Dec 2026; docs/superpowers/specs/2026-12-12-campaign-limits-design.md):
read a posted form into account or campaign settings, save them with an event, and build what the card shows
(each field's value, today's default and "Recommended: X - why").

Form rules:

- A field that is not in the form is left alone (the Accounts page posts only some fields).
- An empty field removes the key: the default (today's value) applies. ``0`` is stored as ``0`` ("none").
- Days and hours are saved per channel as a whole block (setting any one switches that channel to the
  campaign's hours, which replace the send windows): the block is prefilled with today's hours, and "Use
  today's default hours" removes the channel's hours keys entirely. Unticking every day is an error, never
  "send on no day" by accident.
- Gaps are entered in minutes and stored in seconds; profile-read gaps in seconds.

All checks are ``campaign_limits.check_account_values`` / ``check_campaign_values`` (types, order, the legal
08:00-21:00 floor; no ceilings). Values come only from the owner's form: agents never reach this module.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import Brief, Campaign, SendingAccount
from paralax.services import campaign_limits as cl

CHANNEL_NAMES = {"whatsapp": "WhatsApp", "linkedin": "LinkedIn", "email": "Email"}
DAY_LABELS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
DAY_VALUES = frozenset(str(d) for d in range(7))
MODE_WORDS = {"warmup": "Warm-up", "full": "Full sending"}
UNUSABLE = ("retired", "banned")
NESTED = ("hours.", "gaps.", "per_day.")  # campaign settings stored per channel or per gap

# Account fields: label, per channel where it differs.
ACCOUNT_LABELS: dict[str, str] = {
    "daily_actions": "Actions a day",
    "invites_per_day": "Invitations a day",
    "invites_per_week": "Invitations in 7 days",
    "pending_max": "Invitations waiting for an answer",
    "profile_reads_per_day": "Profile reads a day",
    "reads_per_company_per_day": "Profile reads per company a day",
    "whatsapp_new_chats_per_day": "New chats a day",
    "email_per_inbox_per_day": "Emails a day from this inbox",
    "min_gap_seconds": "Shortest gap between any two sends (seconds)",
}
DAILY_ACTIONS_HINT = {
    "linkedin": "Requests, messages and profile reads together.",
    "whatsapp": "Every message from this number.",
    "email": "Every email from this inbox.",
}
# One line on why, by field and mode ("*" = either mode).
REASONS: dict[tuple[str, str], str] = {
    ("daily_actions", "linkedin.warmup"): "the warm-up raises it: 10, 20, then 35 a day over three weeks",
    ("daily_actions", "linkedin.full"): "about 25 requests, each with a profile read",
    ("daily_actions", "whatsapp.full"): "new chats plus follow-ups and replies; at least the new chats a day",
    ("daily_actions", "whatsapp"): "every message from this number counts; the account's daily volume today",
    ("daily_actions", "email"): "every email from this inbox counts; the inbox's daily volume today",
    ("invites_per_day", "warmup"): "follows the warm-up ramp",
    ("invites_per_day", "full"): "LinkedIn watches daily bursts",
    ("invites_per_week", "warmup"): "a new account stays well under LinkedIn's weekly figure",
    ("invites_per_week", "full"): "LinkedIn's own figure is about 100 a week",
    ("pending_max", "*"): "keep it under 150: withdraw old invitations instead",
    ("profile_reads_per_day", "*"): "LinkedIn limits how many profiles one account views",
    ("reads_per_company_per_day", "*"): "many people at one company in a day looks like scraping",
    ("min_gap_seconds", "linkedin"): "under 2 minutes between LinkedIn actions looks like a machine",
    ("min_gap_seconds", "*"): "under 20 seconds between two sends looks like a machine",
    ("whatsapp_new_chats_per_day", "warmup"): "the warm-up sets it: 10 (days 1-3), 15 (days 4-7), then 20",
    ("whatsapp_new_chats_per_day", "full"): "above 50 new chats a day one number risks a ban",
    ("email_per_inbox_per_day", "warmup"): "nothing before the inbox's warm-up date, then 10-20",
    ("email_per_inbox_per_day", "full"): "above 50 a day from one inbox hurts deliverability",
    ("whatsapp_per_person_day", "*"): "more than one a day to one person reads as spam",
    ("whatsapp_per_person_week", "*"): "more than two a week to one person reads as spam",
    ("whatsapp_max_unanswered", "*"): "stop after two messages with no answer",
    ("linkedin_max_unanswered", "*"): "one message, then wait for an answer",
    ("gaps", "*"): "a random gap looks like a person",
    ("per_day", "*"): "its share of the account's day; the account's own numbers still cap the total",
    ("hours", "*"): "the marketing hours of Cabinet Resolution 56/2024; Friday is a half day",
    ("reads", "*"): "reads look like a person browsing in working hours",
    ("default", "*"): "today's figure",
}
CAMPAIGN_COUNT_LABELS = {
    "whatsapp_per_person_day": ("whatsapp", "Messages a day to one person"),
    "whatsapp_per_person_week": ("whatsapp", "Messages in 7 days to one person"),
    "whatsapp_max_unanswered": ("whatsapp", "Messages with no answer before stopping"),
    "linkedin_max_unanswered": ("linkedin", "Messages with no answer before stopping"),
}
GAP_LABELS = {
    "linkedin_invite": ("linkedin", "Minutes between connection requests"),
    "linkedin_message": ("linkedin", "Minutes between messages"),
    "whatsapp": ("whatsapp", "Minutes between messages"),
    # no email gap: email has no pacing between sends today (owner review, 13 Dec 2026)
}
PER_DAY_LABEL = "First messages a day from this campaign"
PER_DAY_HINT = (
    "Counted from this campaign's own sends: its share of the account's day. The account's own numbers still "
    "cap the total. Empty = no share."
)
# Recommendations that fill a value only in full sending; in warm-up the ramp sets them (left empty).
RAMP_FIELDS = frozenset(
    {"daily_actions", "invites_per_day", "whatsapp_new_chats_per_day", "email_per_inbox_per_day"}
)


# ------------------------------------------------------------------------------------------ views


@dataclass
class FieldView:
    name: str  # the form field (for a pair: the first of the two)
    label: str
    value: str = ""
    placeholder: str = ""
    default: str = ""  # today's default, in words
    recommended: str = ""  # "Recommended: X - why"
    error: str = ""
    hint: str = ""
    name2: str = ""  # a pair (gaps): the second field
    value2: str = ""
    placeholder2: str = ""


@dataclass
class HoursView:
    channel: str
    custom: bool
    days: set[int]
    first_start: str
    first_end: str
    friday_end: str
    reply_start: str
    reply_end: str
    holidays: str
    default: str
    recommended: str
    errors: list[str] = field(default_factory=list)


@dataclass
class ReadsView:
    custom: bool
    days: set[int]
    start: str
    end: str
    gap_min: str
    gap_max: str
    default: str
    recommended: str
    errors: list[str] = field(default_factory=list)


@dataclass
class AccountBlock:
    account: SendingAccount
    channel_name: str
    mode: str  # what it does now (the chosen mode, or the automatic one)
    mode_choice: str  # "warmup" | "full" as stored, "" = automatic (warm-up while new, then full)
    mode_default: str
    mode_recommended: str
    fields: list[FieldView]
    also_used_by: list[str]
    warnings: list[str]
    errors: dict[str, str] = field(default_factory=dict)
    notice: str = ""


@dataclass
class ChannelBlock:
    channel: str
    channel_name: str
    mode: str  # whose recommendations are shown (the channel's account mode)
    fields: list[FieldView]
    hours: HoursView
    warnings: list[str]


@dataclass
class CampaignCard:
    campaign: Campaign
    accounts: list[AccountBlock]
    channels: list[ChannelBlock]
    reads: ReadsView | None
    errors: dict[str, str] = field(default_factory=dict)
    notice: str = ""


# ------------------------------------------------------------------------------------------ helpers


def _num(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value)


def _rec_words(value: Any) -> str:
    if isinstance(value, list | tuple) and len(value) == 2 and not isinstance(value[0], str):
        return f"{_num(value[0])}-{_num(value[1])}"
    return _num(value)


def _minutes(seconds: float) -> str:
    return _num(round(seconds / 60, 2))


def _hhmm(t: time) -> str:
    return "24:00" if t >= time(23, 59) else t.strftime("%H:%M")


def _days_words(days: Any) -> str:
    days = sorted(days)
    if days == [0, 1, 2, 3, 4]:
        return "Mon-Fri"
    if days == list(range(7)):
        return "every day"
    return ", ".join(DAY_LABELS[d] for d in days) or "no days"


def _hours_words(h: cl.Hours) -> str:
    out = f"{_days_words(h.days)}, first messages {_hhmm(h.first[0])}-{_hhmm(h.first[1])}"
    out += f", Friday until {_hhmm(h.friday_end)}" if h.friday_end else ", no Friday cut"
    out += f", replies {_hhmm(h.reply[0])}-{_hhmm(h.reply[1])}"
    if h.holidays:
        out += ", not on " + ", ".join(f"{m:02d}-{d:02d}" for m, d in sorted(h.holidays))
    return out


def _reason(key: str, mode: str, channel: str = "") -> str:
    return (
        REASONS.get((key, f"{channel}.{mode}"))
        or REASONS.get((key, channel))
        or REASONS.get((key, mode))
        or REASONS.get((key, "*"))
        or REASONS[("default", "*")]
    )


class _Unset:
    """The account as if it stored no limits: what "today's default" is for each field."""

    def __init__(self, account: SendingAccount) -> None:
        self._account = account

    def __getattr__(self, name: str) -> Any:
        return getattr(self._account, name)

    @property
    def config(self) -> dict[str, Any]:
        out = dict(self._account.config or {})
        out.pop(cl.ACCOUNT_KEY, None)
        return out


def account_defaults(account: SendingAccount, now: datetime) -> cl.AccountLimits:
    return cl.account_limits(_Unset(account), now)  # type: ignore[arg-type]


def _stored_account(account: SendingAccount) -> dict[str, Any]:
    raw = (account.config or {}).get(cl.ACCOUNT_KEY)
    return dict(raw) if isinstance(raw, Mapping) else {}


def _stored_campaign(campaign: Campaign) -> dict[str, Any]:
    raw = (campaign.options or {}).get(cl.CAMPAIGN_KEY)
    return dict(raw) if isinstance(raw, Mapping) else {}


def _get(form: Any, name: str) -> str | None:
    """A field's text, or None when the form does not have it."""
    if name not in form:
        return None
    raw = form.get(name)
    text = "" if raw is None else str(raw).strip()
    # Python's isdigit() accepts digits such as "²" that int() refuses: anything not ASCII is made a value
    # every check refuses, so it becomes a field error, never a crash.
    return text if text.isascii() else "?"


def _getlist(form: Any, name: str) -> list[str]:
    if hasattr(form, "getlist"):
        return [str(x) for x in form.getlist(name)]
    raw = form.get(name)
    return [str(x) for x in raw] if isinstance(raw, list | tuple) else ([] if raw is None else [str(raw)])


# ------------------------------------------------------------------------------------------ parse


def parse_account(form: Any, channel: str) -> tuple[dict[str, Any], dict[str, str]]:
    """The account settings in ``form`` for a ``channel`` account: ``(values, errors)``. ``values`` holds only
    the keys the form has; ``None`` = remove the key (use the default)."""
    raw: dict[str, Any] = {}
    for key in ("mode", *cl.ACCOUNT_FIELDS.get(channel, ())):
        text = _get(form, key)
        if text is not None:
            raw[key] = text
    errors = cl.check_account_values(channel, raw)
    values: dict[str, Any] = {}
    for key, text in raw.items():
        if key in errors:
            continue
        if text == "":
            values[key] = None
        elif key == "mode":
            values[key] = text
        elif key == "min_gap_seconds":
            values[key] = int(float(text)) if float(text).is_integer() else float(text)
        else:
            values[key] = int(text)
    return values, errors


def _minutes_pair(form: Any, low_name: str, high_name: str, *, scale: float) -> tuple[Any, str]:
    """(value, error): ``None`` = both empty (remove), else ``[low, high]`` in seconds."""
    low, high = _get(form, low_name) or "", _get(form, high_name) or ""
    if not low and not high:
        return None, ""
    try:
        lo, hi = float(low), float(high)
    except ValueError:
        return False, "Enter a shortest and a longest gap, or leave both empty for the default."
    if lo < 0 or hi < 0:
        return False, "A gap can't be below 0."
    if lo > hi:
        return False, "The shortest gap must come first."
    secs = [lo * scale, hi * scale]
    return [int(s) if float(s).is_integer() else s for s in secs], ""


def _hours_block(form: Any, channel: str, errors: dict[str, str]) -> dict[str, Any] | None:
    p = f"hours.{channel}."
    days = sorted({int(d) for d in _getlist(form, p + "days") if d in DAY_VALUES})
    if not days:
        errors[p + "days"] = "Pick at least one day."
    holidays = [h for h in (_get(form, p + "holidays") or "").replace(",", " ").split() if h]
    return {
        "days": days,
        "first": [_get(form, p + "first_start") or "", _get(form, p + "first_end") or ""],
        "friday_end": _get(form, p + "friday_end") or "none",
        "reply": [_get(form, p + "reply_start") or "", _get(form, p + "reply_end") or ""],
        "holidays": holidays,
    }


def parse_campaign(form: Any, channels: list[str]) -> tuple[dict[str, Any], dict[str, str]]:
    """The campaign settings in ``form`` for ``channels``: ``(values, errors)``. Keys are the stored keys,
    with ``hours.<channel>`` and ``gaps.<key>`` for the nested ones; ``None`` = remove (use the default)."""
    values: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for key, (channel, _label) in CAMPAIGN_COUNT_LABELS.items():
        text = _get(form, key) if channel in channels else None
        if text is not None:
            values[key] = None if text == "" else text
    for key, (channel, _label) in GAP_LABELS.items():
        if channel not in channels or _get(form, f"gaps.{key}.min") is None:
            continue
        pair, error = _minutes_pair(form, f"gaps.{key}.min", f"gaps.{key}.max", scale=60)
        if error:
            errors[f"gaps.{key}"] = error
        else:
            values[f"gaps.{key}"] = pair
    for channel in channels:
        text = _get(form, f"per_day.{channel}")
        if text is not None:
            values[f"per_day.{channel}"] = None if text == "" else text
    for channel in channels:
        choice = _get(form, f"hours.{channel}.mode")
        if choice is None:
            continue
        values[f"hours.{channel}"] = _hours_block(form, channel, errors) if choice == "custom" else None
    if "linkedin" in channels and _get(form, "reads.mode") is not None:
        if _get(form, "reads.mode") == "custom":
            days = sorted({int(d) for d in _getlist(form, "read_days") if d in DAY_VALUES})
            if not days:
                errors["read_days"] = "Pick at least one day."
            values["read_days"] = days
            values["read_hours"] = [_get(form, "read_start") or "", _get(form, "read_end") or ""]
            pair, error = _minutes_pair(form, "read_gap_min", "read_gap_max", scale=1)
            if error:
                errors["read_gap_seconds"] = error
            values["read_gap_seconds"] = pair if not error else None
        else:
            values.update(read_days=None, read_hours=None, read_gap_seconds=None)

    check: dict[str, Any] = {"hours": {}, "gaps": {}, "per_day": {}}
    for key, value in values.items():
        if value is None:
            continue
        if key.startswith(NESTED):
            group, sub = key.split(".", 1)
            check[group][sub] = value
        else:
            check[key] = value
    for key, message in cl.check_campaign_values(check).items():
        errors.setdefault(key, message)
    for key in [*CAMPAIGN_COUNT_LABELS, *(f"per_day.{c}" for c in channels)]:
        if values.get(key) is not None and key not in errors:
            values[key] = int(values[key])
    return values, errors


# ------------------------------------------------------------------------------------------ save


def save_account(
    session: Session, account: SendingAccount, values: Mapping[str, Any], *, user_id: str, clock: Clock
) -> bool:
    """Write the account settings; logs ``sending_account.limits_changed``. False when nothing changed."""
    before = _stored_account(account)
    after = dict(before)
    for key, value in values.items():
        if value is None:
            after.pop(key, None)
        else:
            after[key] = value
    if after == before:
        return False
    config = dict(account.config or {})
    if after:
        config[cl.ACCOUNT_KEY] = after
    else:
        config.pop(cl.ACCOUNT_KEY, None)
    account.config = config
    record_event(
        session,
        entity_type="sending_account",
        entity_id=account.id,
        type="sending_account.limits_changed",
        actor_type="user",
        actor_id=user_id,
        payload={"before": before, "after": after},
        clock=clock,
    )
    return True


def save_campaign(
    session: Session, campaign: Campaign, values: Mapping[str, Any], *, user_id: str, clock: Clock
) -> bool:
    """Write the campaign settings; logs ``campaign.limits_changed``. False when nothing changed."""
    before = _stored_campaign(campaign)
    after = dict(before)
    nested = {g: dict(after.get(g) or {}) for g in ("hours", "gaps", "per_day")}
    for key, value in values.items():
        if key.startswith(NESTED):
            group, sub = key.split(".", 1)
            target = nested[group]
        else:
            sub, target = key, after
        if value is None:
            target.pop(sub, None)
        else:
            target[sub] = value
    for group, block in nested.items():
        if block:
            after[group] = block
        else:
            after.pop(group, None)
    if after == before:
        return False
    options = dict(campaign.options or {})
    if after:
        options[cl.CAMPAIGN_KEY] = after
    else:
        options.pop(cl.CAMPAIGN_KEY, None)
    campaign.options = options
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign.id,
        type="campaign.limits_changed",
        actor_type="user",
        actor_id=user_id,
        campaign_id=campaign.id,
        payload={"before": before, "after": after},
        clock=clock,
    )
    return True


# ------------------------------------------------------------------------------------------ which accounts


def _send_only_account_id(campaign: Campaign) -> str | None:
    from paralax.domain.send_only import SETTINGS_KEY, is_send_only

    if not is_send_only(campaign):
        return None
    raw = (campaign.options or {}).get(SETTINGS_KEY)
    return str(raw.get("account_id") or "") or None if isinstance(raw, Mapping) else None


def campaign_channels(session: Session, campaign: Campaign, *, all_if_unset: bool = True) -> list[str]:
    """The channels the campaign sends on: LinkedIn for a send-only campaign, else its brief's channels (no
    brief yet: every channel, so the owner can set them while building)."""
    from paralax.domain.send_only import is_send_only

    if is_send_only(campaign):
        return ["linkedin"]
    brief = session.get(Brief, campaign.approved_brief_id) if campaign.approved_brief_id else None
    if brief is None:
        brief = session.scalars(
            select(Brief).where(Brief.campaign_id == campaign.id).order_by(Brief.version.desc())
        ).first()
    allowed = (brief.limits or {}).get("channels_allowed") if brief is not None else None
    chosen = {str(c).lower() for c in allowed or []}
    if not chosen and all_if_unset:
        return list(cl.CHANNELS)
    return [c for c in cl.CHANNELS if c in chosen]


def campaign_accounts(session: Session, campaign: Campaign) -> list[SendingAccount]:
    """The accounts the campaign sends from: a send-only campaign's chosen account, else every usable account
    on its channels (each message goes from the account with the most room)."""
    from paralax.domain.send_only import is_send_only

    if is_send_only(campaign):
        acc_id = _send_only_account_id(campaign)
        acc = session.get(SendingAccount, acc_id) if acc_id else None
        return [acc] if acc is not None else []
    channels = campaign_channels(session, campaign)
    accounts = session.scalars(
        select(SendingAccount).where(
            SendingAccount.channel.in_(channels), SendingAccount.status.not_in(UNUSABLE)
        )
    ).all()
    return sorted(accounts, key=lambda a: (cl.CHANNELS.index(a.channel), a.address))


def used_by(session: Session, account: SendingAccount, *, exclude: str | None = None) -> list[str]:
    """Names of the campaigns (not archived) that send from ``account``."""
    from paralax.domain.send_only import is_send_only

    names = []
    for c in session.scalars(select(Campaign).where(Campaign.status != "archived").order_by(Campaign.name)):
        if c.id == exclude:
            continue
        if is_send_only(c):
            uses = _send_only_account_id(c) == account.id
        else:
            uses = account.channel in campaign_channels(session, c, all_if_unset=False)
        if uses:
            names.append(c.name)
    return names


# ------------------------------------------------------------------------------------------ build the card


def _age_days(account: SendingAccount, now: datetime) -> int | None:
    created = cl._aware(account.created_at)  # noqa: SLF001 - the module's own tz helper
    return None if created is None else max(0, (now - created).days)


def account_warnings(account: SendingAccount, now: datetime) -> list[str]:
    """``warnings_for`` over the values the owner stored only: a default never warns (owner review, 13 Dec
    2026). Unset fields take values no danger line catches."""
    stored = _stored_account(account)
    if not stored:
        return []
    limits = cl.account_limits(account, now)
    neutral = replace(
        limits,
        mode=limits.mode if stored.get("mode") in cl.MODES else "warmup",
        invites_per_day=limits.invites_per_day if cl.account_sets(account, "invites_per_day") else 0,
        invites_per_week=limits.invites_per_week if cl.account_sets(account, "invites_per_week") else 0,
        pending_max=limits.pending_max if cl.account_sets(account, "pending_max") else 0,
        whatsapp_new_chats_per_day=(
            limits.whatsapp_new_chats_per_day if cl.account_sets(account, "whatsapp_new_chats_per_day") else 0
        ),
        email_per_inbox_per_day=(
            limits.email_per_inbox_per_day if cl.account_sets(account, "email_per_inbox_per_day") else 0
        ),
        min_gap_seconds=limits.min_gap_seconds if "min_gap_seconds" in stored else float("inf"),
    )
    out = cl.warnings_for(account.channel, neutral, None, account_age_days=_age_days(account, now))
    chats = limits.whatsapp_new_chats_per_day
    if (
        account.channel == "whatsapp"
        and cl.account_sets(account, "daily_actions")
        and chats is not None
        and cl.account_sets(account, "whatsapp_new_chats_per_day")
        and chats > limits.daily_actions
    ):
        out.append(
            f"{chats} new chats a day is more than the number's {limits.daily_actions} actions a day: "
            f"at most {limits.daily_actions} messages go out a day, new chats included. "
            "Raise the actions a day too."
        )
    return out


def campaign_warnings(campaign: Campaign, channel: str) -> list[str]:
    """``warnings_for`` over the campaign values the owner stored only (a default never warns)."""
    stored = _stored_campaign(campaign)
    if not stored:
        return []
    limits = cl.campaign_limits(campaign)
    gaps = stored.get("gaps") if isinstance(stored.get("gaps"), Mapping) else {}
    inf = float("inf")
    neutral = replace(
        limits,
        hours={channel: limits.hours[channel]} if cl.campaign_sets(campaign, f"hours.{channel}") else {},
        gaps={k: v if k in gaps else (inf, inf) for k, v in limits.gaps.items()},
        **{
            key: getattr(limits, key) if cl.campaign_sets(campaign, key) else 0
            for key in ("whatsapp_per_person_day", "whatsapp_per_person_week")
        },
    )
    return cl.warnings_for(channel, None, neutral, account_age_days=None)


def _rec_value(key: str, rec: Any, mode: str, default: Any) -> str:
    """The value "Use recommended" fills: a single number as is; a range: in warm-up the ramp decides
    (empty) for the ramp fields, else the value in the range nearest today's default."""
    if not isinstance(rec, list | tuple):
        return _num(rec)
    if mode == "warmup" and key in RAMP_FIELDS:
        return ""
    lo, hi = rec
    base = default if isinstance(default, int | float) else lo
    return _num(min(max(base, lo), hi))


def account_inputs(account: SendingAccount) -> dict[str, str]:
    stored = _stored_account(account)
    return {k: _num(v) for k, v in stored.items() if k != "mode" and not isinstance(v, Mapping)}


def recommended_account_inputs(account: SendingAccount, mode: str, now: datetime) -> dict[str, str]:
    rec = cl.RECOMMENDED.get((account.channel, mode)) or {}  # type: ignore[call-overload]
    defaults = account_defaults(account, now)
    out: dict[str, str] = {}
    for key in cl.ACCOUNT_FIELDS.get(account.channel, ()):
        if key in rec:
            out[key] = _rec_value(key, rec[key], mode, getattr(defaults, key))
    return out


def account_block(
    session: Session,
    account: SendingAccount,
    now: datetime,
    *,
    inputs: Mapping[str, str] | None = None,
    mode: str | None = None,
    errors: Mapping[str, str] | None = None,
    notice: str = "",
    exclude_campaign: str | None = None,
) -> AccountBlock:
    limits = cl.account_limits(account, now)
    defaults = account_defaults(account, now)
    stored_mode = _stored_account(account).get("mode")
    choice = (stored_mode if stored_mode in cl.MODES else "") if mode is None else mode
    choice = choice if choice in cl.MODES else ""
    mode = choice or limits.mode  # the mode the recommendations are for
    rec = cl.RECOMMENDED.get((account.channel, mode)) or {}  # type: ignore[call-overload]
    values = dict(account_inputs(account) if inputs is None else inputs)
    errors = dict(errors or {})
    fields = []
    for key in cl.ACCOUNT_FIELDS.get(account.channel, ()):
        default = getattr(defaults, key)
        default_words = "set by the warm-up" if default is None else _num(default)
        if key in rec:
            words = _rec_words(rec[key])
            if mode == "warmup" and key in RAMP_FIELDS and isinstance(rec[key], list | tuple):
                words += " (the warm-up ramp, automatic)"
        else:
            words = f"{default_words} (today's figure)"
        fields.append(
            FieldView(
                name=key,
                label=ACCOUNT_LABELS[key],
                value=str(values.get(key) or ""),
                placeholder=default_words,
                default=default_words,
                recommended=f"Recommended: {words} - {_reason(key, mode, account.channel)}.",
                error=errors.get(key, ""),
                hint=DAILY_ACTIONS_HINT.get(account.channel, "") if key == "daily_actions" else "",
            )
        )
    age = _age_days(account, now)
    rec_mode = "warmup" if age is not None and age < cl.NEW_ACCOUNT_DAYS else "full"
    return AccountBlock(
        account=account,
        channel_name=CHANNEL_NAMES.get(account.channel, account.channel),
        mode=mode,
        mode_choice=choice,
        mode_default=MODE_WORDS[defaults.mode],
        mode_recommended=(
            f"Recommended: {MODE_WORDS[rec_mode]} - "
            + (
                f"connected to Paralax {age} days ago; a new account warms up for {cl.NEW_ACCOUNT_DAYS} days "
                "(skip it only for an account already in daily use)."
                if rec_mode == "warmup"
                else "an account in use for weeks can send its own numbers from day one."
            )
        ),
        fields=fields,
        also_used_by=used_by(session, account, exclude=exclude_campaign),
        warnings=account_warnings(account, now),
        errors=errors,
        notice=notice,
    )


def campaign_inputs(campaign: Campaign, channels: list[str]) -> dict[str, Any]:
    """The card's inputs from what the campaign stores; hours prefilled with today's effective hours."""
    stored = _stored_campaign(campaign)
    limits = cl.campaign_limits(campaign)
    out: dict[str, Any] = {k: _num(stored.get(k)) for k in CAMPAIGN_COUNT_LABELS}
    per_day = stored.get("per_day") if isinstance(stored.get("per_day"), Mapping) else {}
    for channel in channels:
        out[f"per_day.{channel}"] = _num(per_day.get(channel))
    gaps = stored.get("gaps") if isinstance(stored.get("gaps"), Mapping) else {}
    for key in GAP_LABELS:
        pair = gaps.get(key)
        if isinstance(pair, list | tuple) and len(pair) == 2:
            out[f"gaps.{key}.min"], out[f"gaps.{key}.max"] = _minutes(pair[0]), _minutes(pair[1])
    for channel in channels:
        h = limits.hours[channel]
        p = f"hours.{channel}."
        out[p + "mode"] = "custom" if cl.campaign_sets(campaign, f"hours.{channel}") else "default"
        out[p + "days"] = [str(d) for d in sorted(h.days)]
        out[p + "first_start"], out[p + "first_end"] = _hhmm(h.first[0]), _hhmm(h.first[1])
        out[p + "friday_end"] = _hhmm(h.friday_end) if h.friday_end else ""
        out[p + "reply_start"], out[p + "reply_end"] = _hhmm(h.reply[0]), _hhmm(h.reply[1])
        out[p + "holidays"] = ", ".join(f"{m:02d}-{d:02d}" for m, d in sorted(h.holidays))
    reads_set = any(stored.get(k) not in (None, "") for k in ("read_days", "read_hours", "read_gap_seconds"))
    out["reads.mode"] = "custom" if reads_set else "default"
    out["read_days"] = [str(d) for d in sorted(limits.read_days)]
    out["read_start"], out["read_end"] = _hhmm(limits.read_hours[0]), _hhmm(limits.read_hours[1])
    out["read_gap_min"], out["read_gap_max"] = (_num(s) for s in limits.read_gap_seconds)
    return out


def form_inputs(form: Any) -> dict[str, Any]:
    """A posted form as card inputs (to show it again with its errors, or with recommendations filled)."""
    out: dict[str, Any] = {}
    for key in form:
        values = _getlist(form, key)
        out[key] = values if key.endswith("days") else (values[-1] if values else "")
    return out


def email_share_recommended(session: Session, campaign: Campaign) -> int | None:
    """The campaign's first emails a day to recommend: its brief's "Emails a week" / 7, rounded up; None when
    the brief sets no number (then the field is left empty)."""
    brief = session.get(Brief, campaign.approved_brief_id) if campaign.approved_brief_id else None
    if brief is None:
        brief = session.scalars(
            select(Brief).where(Brief.campaign_id == campaign.id).order_by(Brief.version.desc())
        ).first()
    try:
        weekly = int((brief.limits or {}).get("emails_per_week") or 0) if brief is not None else 0
    except (TypeError, ValueError):
        weekly = 0
    return -(-weekly // 7) if weekly > 0 else None


def share_recommended(session: Session, campaign: Campaign, channel: str, mode: str) -> int | None:
    """The recommended per-day share for ``channel`` (None = leave empty)."""
    if channel == "email":
        return email_share_recommended(session, campaign)
    rec = cl.RECOMMENDED.get((channel, mode)) or {}  # type: ignore[call-overload]
    return rec.get("per_day")


def shows_share(campaign: Campaign, channel: str) -> bool:
    """A send-only campaign keeps its own LinkedIn per-day (its form), so the share field is not shown."""
    from paralax.domain.send_only import is_send_only

    return not (channel == "linkedin" and is_send_only(campaign))


def recommended_campaign_inputs(
    channel: str, mode: str, *, per_day: int | None = None, share: bool = True
) -> dict[str, Any]:
    rec = cl.RECOMMENDED.get((channel, mode)) or {}  # type: ignore[call-overload]
    out: dict[str, Any] = {}
    if share:
        out[f"per_day.{channel}"] = _num(per_day)
    for key, (ch, _label) in CAMPAIGN_COUNT_LABELS.items():
        if ch == channel and key in rec:
            out[key] = _num(rec[key])
    for key, pair in (rec.get("gaps") or {}).items():
        out[f"gaps.{key}.min"], out[f"gaps.{key}.max"] = _minutes(pair[0]), _minutes(pair[1])
    hours = rec.get("hours")
    if hours:
        p = f"hours.{channel}."
        out[p + "mode"] = "custom"
        out[p + "days"] = [str(d) for d in hours["days"]]
        out[p + "first_start"], out[p + "first_end"] = hours["first"]
        out[p + "friday_end"] = hours.get("friday_end") or ""
    return out


def channel_mode(accounts: list[SendingAccount], channel: str, now: datetime) -> str:
    for acc in accounts:
        if acc.channel == channel:
            return cl.account_limits(acc, now).mode
    return "full"


def campaign_card(
    session: Session,
    campaign: Campaign,
    now: datetime,
    *,
    inputs: Mapping[str, Any] | None = None,
    errors: Mapping[str, str] | None = None,
    notice: str = "",
    account_override: AccountBlock | None = None,
) -> CampaignCard:
    channels = campaign_channels(session, campaign)
    accounts = campaign_accounts(session, campaign)
    blocks = [
        account_override
        if account_override is not None and account_override.account.id == acc.id
        else account_block(session, acc, now, exclude_campaign=campaign.id)
        for acc in accounts
    ]
    values = campaign_inputs(campaign, channels)
    values.update(inputs or {})
    errors = dict(errors or {})
    defaults = cl.campaign_limits(None)
    out = []
    for channel in channels:
        mode = channel_mode(accounts, channel, now)
        rec = cl.RECOMMENDED.get((channel, mode)) or {}  # type: ignore[call-overload]
        fields = []
        if shows_share(campaign, channel):
            share = share_recommended(session, campaign, channel, mode)
            words = _num(share) if share is not None else "empty (no share)"
            fields.append(
                FieldView(
                    name=f"per_day.{channel}",
                    label=PER_DAY_LABEL,
                    value=str(values.get(f"per_day.{channel}") or ""),
                    placeholder="no share",
                    default="no share: the account's own numbers only",
                    recommended=f"Recommended: {words} - {_reason('per_day', mode)}.",
                    error=errors.get(f"per_day.{channel}", ""),
                    hint=PER_DAY_HINT,
                )
            )
        for key, (ch, label) in CAMPAIGN_COUNT_LABELS.items():
            if ch != channel:
                continue
            default = _num(getattr(defaults, key))
            words = _rec_words(rec[key]) if key in rec else f"{default} (today's figure)"
            fields.append(
                FieldView(
                    name=key,
                    label=label,
                    value=str(values.get(key) or ""),
                    placeholder=default,
                    default=default,
                    recommended=f"Recommended: {words} - {_reason(key, mode)}.",
                    error=errors.get(key, ""),
                )
            )
        for key, (ch, label) in GAP_LABELS.items():
            if ch != channel:
                continue
            lo, hi = defaults.gaps[key]
            default = f"{_minutes(lo)}-{_minutes(hi)} min"
            pair = (rec.get("gaps") or {}).get(key)
            words = f"{_minutes(pair[0])}-{_minutes(pair[1])} min" if pair else f"{default} (today's figure)"
            fields.append(
                FieldView(
                    name=f"gaps.{key}.min",
                    name2=f"gaps.{key}.max",
                    label=label,
                    value=str(values.get(f"gaps.{key}.min") or ""),
                    value2=str(values.get(f"gaps.{key}.max") or ""),
                    placeholder=_minutes(lo),
                    placeholder2=_minutes(hi),
                    default=default,
                    recommended=f"Recommended: {words} - {_reason('gaps', mode)}.",
                    error=errors.get(f"gaps.{key}", ""),
                )
            )
        p = f"hours.{channel}."
        rec_words = _hours_words(cl.channel_hours(channel, rec.get("hours")) or defaults.hours[channel])
        hours = HoursView(
            channel=channel,
            custom=values.get(p + "mode") == "custom",
            days={int(d) for d in values.get(p + "days") or [] if str(d) in DAY_VALUES},
            first_start=str(values.get(p + "first_start") or ""),
            first_end=str(values.get(p + "first_end") or ""),
            friday_end=str(values.get(p + "friday_end") or ""),
            reply_start=str(values.get(p + "reply_start") or ""),
            reply_end=str(values.get(p + "reply_end") or ""),
            holidays=str(values.get(p + "holidays") or ""),
            default=_hours_words(defaults.hours[channel]) + ", and the campaign's send windows",
            recommended=f"Recommended: {rec_words} - {_reason('hours', mode)}.",
            errors=[m for k, m in errors.items() if k == p[:-1] or k.startswith(p)],
        )
        out.append(
            ChannelBlock(
                channel=channel,
                channel_name=CHANNEL_NAMES[channel],
                mode=mode,
                fields=fields,
                hours=hours,
                warnings=campaign_warnings(campaign, channel),
            )
        )
    reads = None
    if "linkedin" in channels:
        d = defaults
        default_words = (
            f"{_days_words(d.read_days)}, {_hhmm(d.read_hours[0])}-{_hhmm(d.read_hours[1])}, "
            f"{_num(d.read_gap_seconds[0])}-{_num(d.read_gap_seconds[1])} seconds apart"
        )
        reads = ReadsView(
            custom=values.get("reads.mode") == "custom",
            days={int(x) for x in values.get("read_days") or [] if str(x) in DAY_VALUES},
            start=str(values.get("read_start") or ""),
            end=str(values.get("read_end") or ""),
            gap_min=str(values.get("read_gap_min") or ""),
            gap_max=str(values.get("read_gap_max") or ""),
            default=default_words,
            recommended=f"Recommended: {default_words} (today's figure) - {_reason('reads', 'full')}.",
            errors=[m for k, m in errors.items() if k.startswith("read_")],
        )
    return CampaignCard(
        campaign=campaign, accounts=blocks, channels=out, reads=reads, errors=errors, notice=notice
    )
