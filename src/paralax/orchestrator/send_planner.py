"""Send planner: turns a released message batch into paced ``message.send`` jobs (``Scheduler.plan_sends``).

Bulk never bypasses safety. The planner only decides WHEN each message is tried and from WHICH number; every
message still goes through ``message.send``: all send gates, the last-second recheck and the send-once outbox.

Per channel (WhatsApp today, ``PLANNED_CHANNELS``) and per sending account, for the account's current day:

* **How many:** min(account headroom today - already planned today, warm-up new-chat cap for first touches
  (``orchestrator.warmup``) - new chats sent/planned today, released messages waiting). The rest stay
  ``approved`` and roll to the next day automatically.
* **When:** inside the recipient's allowed hours in THEIR time zone (the compliance pack of the country from
  ``compliance.base.resolve_country``) ∩ the campaign send window for the channel (``Campaign.send_windows``)
  or, if the campaign has none, the Channel Operator's windows (CO-006). Sends are grouped in short runs of
  2-5 placed at random points across the open windows (jittered start, spread over the day); inside a run the
  gaps are random (default 3-12 min between new chats, 1-4 min between follow-ups), never a fixed interval
  (CO-015), never below 20 s between any two messages from the same number (CO-045, Unipile [S34]).
* **Idempotent:** a planned message becomes ``scheduled`` with ``gate_results["send_plan"]``; rerunning the
  planner never plans it again. The batch's parked ``message.send`` job is reused when there is one.
* **No catch-up burst:** at send time (``before_send``) a job that is more than ``missed_slot_grace_seconds``
  late goes back to the planner (the message is ``approved`` again) and is re-planned with fresh gaps in the
  next open window; a send closer than the minimum gap to the number's previous message waits.
* **Deterministic in tests:** pass ``rng=random.Random(seed)``.
"""

from __future__ import annotations

import logging
import math
import random
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import (
    Campaign,
    CampaignCompany,
    Company,
    ContactPoint,
    Job,
    Lead,
    Message,
    MessageBatch,
    SendingAccount,
    Thread,
)
from paralax.services import campaign_limits as cl
from paralax.services.campaign_limits import AccountLimits, CampaignLimits

log = logging.getLogger(__name__)

# LinkedIn joined 2 Dec 2026 (owner: the account is permanent; never a burst of invitations or messages)
PLANNED_CHANNELS: tuple[str, ...] = ("whatsapp", "linkedin")
PLAN_KEY = "send_plan"
INVITE_WAIT = "LinkedIn invitation limit reached (day, week or waiting for an answer): rolls to the next day"
SHARE_WAIT = "the campaign's own first messages a day are used: the rest go on its next day"
PLAN_WAIT_PREFIX = "plan:"
COUNTED = ("sending", "sent", "delivered", "bounced")

# Pacing defaults per channel. Values are Paralax starting values unless a rule id says otherwise.
PACING: dict[str, dict[str, Any]] = {
    "whatsapp": {
        # Day-4 brief: 3-12 min between new chats (CO-045 allows 3-15; we keep the tighter top end)
        "new_chat_gap_seconds": [180, 720],
        # follow-ups / replies in an existing chat are not new chats: smaller pacing
        "follow_up_gap_seconds": [60, 240],
        # CO-015, CO-045 · Unipile: at least 10-20 s between messages [S34]; locked floor
        "min_any_gap_seconds": 20,
        # short runs of consecutive sends, placed at random points across the open windows (CO-015)
        "run_size": [2, 5],
        # a job this late is not sent: it goes back to the planner (no catch-up burst after downtime)
        "missed_slot_grace_seconds": 600,
        # repeated undeliverable sends from one number in 24 h -> one "warning" health signal (CO-046)
        "undeliverable_warning_count_24h": 3,
    },
    # Owner, 2 Dec 2026 (LOCKED floor): LinkedIn actions spaced like a person working through a list
    "linkedin": {
        "new_chat_gap_seconds": [180, 600],  # invitations (first touches): 3-10 min apart
        "follow_up_gap_seconds": [120, 360],  # messages after a connection: 2-6 min apart
        "min_any_gap_seconds": 120,
        "run_size": [1, 3],
        "missed_slot_grace_seconds": 600,
        "undeliverable_warning_count_24h": 3,
    },
}
MIN_ANY_GAP_FLOOR_SECONDS = 20  # never below this, whatever the config says

# CO-006 windows (recipient's local time), used when the campaign has no send window for the channel
_FALLBACK_WINDOWS: dict[str, list[dict[str, Any]]] = {
    "whatsapp": [
        {"days": ["mon", "tue", "wed", "thu"], "from": "10:00", "to": "12:00"},
        {"days": ["mon", "tue", "wed", "thu"], "from": "16:00", "to": "18:00"},
        {"days": ["fri"], "from": "10:00", "to": "11:30"},  # Friday mornings only (owner decision G6)
    ],
}
# Owner decision G6 (10 Nov 2026), on top of the law (Cabinet Resolution 56/2024: 09:00-18:00, no day limit):
# the UAE weekend is Saturday-Sunday and Friday is a half day (federal work ends 12:00, prayer 13:15), so
# planned sends never fall on Saturday or Sunday, and on Friday only before 11:30, whatever a campaign's
# own windows say. Recipient's local time. Owner decision 29 Nov 2026: EMAIL may go out on Saturday and
# Sunday too (the pack's ``weekend_channels``); WhatsApp and LinkedIn keep the weekend ban.
# Since 12 Dec 2026 the planner reads days and the Friday end from the campaign's limits
# (``services/campaign_limits``), whose defaults are these values; the constants stay for other readers.
WEEKEND_DAYS = frozenset({5, 6})
FRIDAY = 4
FRIDAY_LAST = time(11, 30)
_FALLBACK_AVOID: dict[str, list[dict[str, Any]]] = {
    "whatsapp": [{"days": ["fri"], "from": "12:00", "to": "14:30"}],
}
_DAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def pacing(channel: str) -> dict[str, Any]:
    p = dict(PACING.get(channel) or PACING["whatsapp"])
    p["min_any_gap_seconds"] = max(MIN_ANY_GAP_FLOOR_SECONDS, float(p["min_any_gap_seconds"]))
    return p


# the campaign gap (``CampaignLimits.gaps``) for new chats / follow-ups on each channel; a channel without a
# follow-up key keeps ``PACING``'s follow-up gap
_NEW_GAP_KEY = {"linkedin": "linkedin_invite", "whatsapp": "whatsapp", "email": "email"}
_FOLLOW_UP_GAP_KEY = {"linkedin": "linkedin_message"}


@dataclass(frozen=True)
class Gaps:
    any_gap: float  # between any two sends from the account
    new_chat: tuple[float, float]  # between two new chats (first touches, LinkedIn invitations)
    follow_up: tuple[float, float]  # between follow-ups in an existing chat


def gaps_for(channel: str, campaign_limits: CampaignLimits, account_limits: AccountLimits | None) -> Gaps:
    """The gaps for one campaign's sends from one account (owner, 12 Dec 2026): the campaign's ranges, never
    below the account's minimum gap between any two sends. Unset = ``PACING``, as before."""
    p = pacing(channel)
    any_gap = float(
        account_limits.min_gap_seconds if account_limits is not None else p["min_any_gap_seconds"]
    )

    def floored(key: str | None, fallback: Any) -> tuple[float, float]:
        lo, hi = campaign_limits.gaps.get(key or "") or (float(fallback[0]), float(fallback[1]))
        lo = max(float(lo), any_gap)
        return lo, max(float(hi), lo)

    return Gaps(
        any_gap=any_gap,
        new_chat=floored(_NEW_GAP_KEY.get(channel), p["new_chat_gap_seconds"]),
        follow_up=floored(_FOLLOW_UP_GAP_KEY.get(channel), p["follow_up_gap_seconds"]),
    )


# ------------------------------------------------------------------------------------------ windows


def _setting(path: str) -> Any:
    try:
        from paralax.orchestrator.account_health import setting

        return setting(path)
    except Exception:  # noqa: BLE001 - not configured
        return None


def _hhmm(s: str) -> time:
    h, m = str(s).split(":")
    return time(int(h), int(m))


def _norm_windows(raw: Any) -> list[dict[str, Any]] | None:
    """Accept a list of {days, from, to}; days as names (mon..sun) or ints (0=Mon). None if malformed."""
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list) or not raw:
        return None
    out = []
    for w in raw:
        if not isinstance(w, dict):
            return None
        try:
            days = [d if isinstance(d, int) else _DAYS[str(d).lower()[:3]] for d in w.get("days", range(7))]
            out.append({"days": set(days), "from": _hhmm(w["from"]), "to": _hhmm(w["to"])})
        except (KeyError, ValueError, TypeError):
            return None
    return out


def windows_for(campaign: Campaign | None, channel: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(windows, avoid) for a channel, in the recipient's local time. Campaign first, then CO-006."""
    sw = (campaign.send_windows or {}) if campaign is not None else {}
    win = _norm_windows(sw.get(channel)) if isinstance(sw, dict) else None
    if win is None and isinstance(sw, dict) and "days" in sw:
        win = _norm_windows(sw)
    avoid = _norm_windows(sw.get(f"{channel}_avoid")) if isinstance(sw, dict) else None
    if win is None:
        win = _norm_windows(_setting(f"windows.{channel}")) or _norm_windows(_FALLBACK_WINDOWS.get(channel))
        if avoid is None:
            avoid = _norm_windows(_setting(f"windows.{channel}_avoid")) or _norm_windows(
                _FALLBACK_AVOID.get(channel)
            )
    if win is None:  # nothing configured at all: the pack's hours alone decide
        win = [{"days": set(range(7)), "from": time(0, 0), "to": time(23, 59)}]
    return win, avoid or []


def _in(local: datetime, wins: list[dict[str, Any]]) -> bool:
    t = local.time().replace(tzinfo=None)
    return any(local.weekday() in w["days"] and w["from"] <= t < w["to"] for w in wins)


Allowed = Callable[[datetime], bool]


def allowed_predicate(
    pack: Any,
    windows: list[dict[str, Any]],
    avoid: list[dict[str, Any]],
    channel: str = "",
    campaign_limits: CampaignLimits | None = None,
    *,
    own_hours: bool = False,
) -> Allowed:
    """When may a planned send go out (recipient's local time)? ``campaign_limits``: the campaign's resolved
    limits (None = the defaults); their days and Friday end replace the old weekend/Friday constants (the
    defaults are the same values). ``own_hours``: the campaign sets its own days and hours for ``channel``,
    which then replace the pack's hours (held inside the legal floor, 08:00-21:00 Dubai); pass the all-day
    window and no avoid list with it (``campaign_predicate`` does)."""
    tz = ZoneInfo(str((getattr(pack, "rules", {}) or {}).get("timezone") or "Asia/Dubai"))
    limits = campaign_limits if campaign_limits is not None else cl.campaign_limits(None)
    # no channel (older callers): the WhatsApp/LinkedIn days, i.e. no weekend
    hours = limits.hours.get(channel) or limits.hours["whatsapp"]

    def ok(t: datetime) -> bool:
        from paralax.orchestrator import sandbox

        if sandbox.DEMO_ANYTIME:
            return True
        if own_hours:
            if not pack.allowed_now(t, channel=channel, hours=hours):
                return False
        elif not (pack.allowed_now(t, channel=channel) if channel else pack.allowed_now(t)):
            return False
        local = t.astimezone(tz)
        if local.weekday() not in hours.days:
            return False
        if (
            hours.friday_end is not None
            and local.weekday() == FRIDAY
            and local.time().replace(tzinfo=None) >= hours.friday_end
        ):
            return False
        return _in(local, windows) and not _in(local, avoid)

    return ok


ALL_DAY: list[dict[str, Any]] = [{"days": set(range(7)), "from": time(0, 0), "to": time(23, 59)}]


def campaign_predicate(pack: Any, campaign: Campaign | None, channel: str) -> Allowed:
    """The planner's allowed-time check for one campaign and channel. The campaign's own days and hours for
    the channel (``limits.hours.<channel>``), when set, replace both the pack's hours and the send windows
    (``Campaign.send_windows`` / CO-006); unset keeps the pack hours ∩ those windows, as before."""
    limits = cl.campaign_limits(campaign)
    if cl.campaign_sets(campaign, f"hours.{channel}"):
        return allowed_predicate(pack, ALL_DAY, [], channel, limits, own_hours=True)
    win, avoid = windows_for(campaign, channel)
    return allowed_predicate(pack, win, avoid, channel, limits)


def allowed_intervals(ok: Allowed, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """Open [start, end) intervals at minute resolution where ``ok`` holds."""
    out: list[tuple[datetime, datetime]] = []
    t = start
    cur: datetime | None = None
    while t < end:
        if ok(t):
            cur = cur or t
        elif cur is not None:
            out.append((cur, t))
            cur = None
        nxt = (t + timedelta(minutes=1)).replace(second=0, microsecond=0)
        t = nxt if nxt > t else t + timedelta(minutes=1)
    if cur is not None:
        out.append((cur, end))
    return out


def next_allowed(ok: Allowed, t: datetime, end: datetime) -> datetime | None:
    if ok(t):
        return t
    nxt = (t + timedelta(minutes=1)).replace(second=0, microsecond=0)
    while nxt < end:
        if ok(nxt):
            return nxt
        nxt += timedelta(minutes=1)
    return None


# ------------------------------------------------------------------------------------------ slot math


def spread(
    intervals: list[tuple[datetime, datetime]],
    k: int,
    rng: random.Random,
    gap: tuple[float, float],
    run_size: tuple[int, int],
) -> list[datetime]:
    """Up to k times spread across the intervals: short runs (random size) at random points, random gaps
    inside. An interval takes at most what fits at the AVERAGE gap; the rest is not placed (it rolls to the
    next window), so a short leftover window never gets a squeezed catch-up burst."""
    lengths = [max(0.0, (e - s).total_seconds() - 1) for s, e in intervals]
    total = sum(lengths)
    if k <= 0 or total <= 0:
        return []
    lo, hi = float(gap[0]), float(gap[1])
    mean = (lo + hi) / 2
    caps = [int(L // mean) + 1 if L > 0 else 0 for L in lengths]
    # sends per interval, proportional to its length (largest remainder), capped by what fits at the mean gap
    raw = [k * L / total for L in lengths]
    counts = [min(c, math.floor(x)) for x, c in zip(raw, caps, strict=True)]
    for i in sorted(range(len(raw)), key=lambda i: raw[i] - math.floor(raw[i]), reverse=True):
        if sum(counts) >= k:
            break
        if counts[i] < caps[i]:
            counts[i] += 1
    for i in range(len(counts)):  # overflow from full intervals into ones with room
        while sum(counts) < k and counts[i] < caps[i]:
            counts[i] += 1
    times: list[datetime] = []
    for (s, _e), L, c in zip(intervals, lengths, counts, strict=True):
        if c <= 0:
            continue
        runs: list[int] = []
        left = c
        while left > 0:
            r = min(left, rng.randint(int(run_size[0]), int(run_size[1])))
            runs.append(r)
            left -= r
        seg = L / len(runs)
        for j, r in enumerate(runs):
            gaps = [rng.uniform(lo, hi) for _ in range(r - 1)]
            span = sum(gaps)
            if span > seg and gaps:  # squeeze a long run into its segment, never below the min gap
                f = seg / span
                gaps = [max(lo, g * f) for g in gaps]
                span = sum(gaps)
            t = s + timedelta(seconds=j * seg + rng.uniform(0, max(0.0, seg - span)))
            times.append(t)
            for g in gaps:
                t = t + timedelta(seconds=g)
                times.append(t)
    return sorted(times)


def fit(
    t: datetime,
    occupied: list[tuple[datetime, bool]],
    *,
    new_chat: bool,
    ok: Allowed,
    end: datetime,
    any_gap: float,
    new_gap: float,
    rng: random.Random | None = None,
) -> datetime | None:
    """The first time >= t that is allowed and keeps the minimum gaps to every occupied slot (None = none
    today). Between two new chats the new-chat minimum applies; between any two messages ``any_gap``. A
    pushed slot gets a little random extra, so pushed slots never line up at a fixed interval."""
    for _ in range(2000):
        moved = False
        for o, o_new in occupied:
            g = new_gap if (new_chat and o_new) else any_gap
            if abs((t - o).total_seconds()) < g:
                extra = rng.uniform(0, min(60.0, g / 3)) if rng is not None else 0.0
                t = o + timedelta(seconds=g + extra)
                moved = True
        if t >= end:
            return None
        nxt = next_allowed(ok, t, end)
        if nxt is None:
            return None
        if nxt != t:
            t, moved = nxt, True
        if not moved:
            return t
    return None


# ------------------------------------------------------------------------------------------ state


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _local_date(now: datetime, tz: str) -> str:
    try:
        return now.astimezone(ZoneInfo(tz or "Asia/Dubai")).date().isoformat()
    except Exception:  # noqa: BLE001
        return now.date().isoformat()


def _plan(msg: Message) -> dict[str, Any]:
    p = (msg.gate_results or {}).get(PLAN_KEY)
    return dict(p) if isinstance(p, dict) else {}


@dataclass
class AccountPlan:
    account: SendingAccount
    total_left: int
    new_left: int
    today: str
    horizon: datetime
    occupied: list[tuple[datetime, bool]] = field(default_factory=list)
    queue: list[tuple[Message, bool, Allowed | None]] = field(default_factory=list)
    # LinkedIn: connection requests left now (day / week / waiting caps), minus the ones already planned today
    invites_left: int = 10**9
    limits: AccountLimits | None = None  # the account's resolved limits (shared by every campaign on it)


@dataclass
class PlanResult:
    planned: int = 0
    slots: dict[str, list[dict[str, Any]]] = field(default_factory=dict)  # account id -> planned slots
    waiting: dict[str, int] = field(default_factory=dict)  # why messages were left for later -> count

    def wait(self, why: str) -> None:
        self.waiting[why] = self.waiting.get(why, 0) + 1


def _account_state(session: Session, acc: SendingAccount, now: datetime) -> AccountPlan:
    from paralax.orchestrator.pools import _day_window, headroom
    from paralax.orchestrator.warmup import new_chats_left

    limits = cl.account_limits(acc, now)
    today = _local_date(now, acc.timezone)
    start, end = _day_window(now, acc.timezone)
    planned = [
        m
        for m in session.scalars(
            select(Message).where(Message.sending_account_id == acc.id, Message.status == "scheduled")
        )
        if _plan(m).get("day") == today
    ]
    planned_new = sum(1 for m in planned if _plan(m).get("new_chat"))
    # one shared planned counter per account: every campaign's planned sends count against its headroom
    total_left = max(0, headroom(session, acc, now, limits=limits) - len(planned))
    new_left = max(0, min(total_left, new_chats_left(session, acc, now) - planned_new))
    occ: list[tuple[datetime, bool]] = []
    for m in session.scalars(
        select(Message).where(
            Message.sending_account_id == acc.id,
            Message.direction == "out",
            Message.status.in_(COUNTED),
            Message.sent_at >= start - timedelta(hours=1),
            Message.sent_at < end,
        )
    ):
        occ.append((_aware(m.sent_at) or now, bool(m.is_first_touch)))
    for m in planned:
        slot = _aware(datetime.fromisoformat(_plan(m)["slot"])) if _plan(m).get("slot") else None
        if slot is not None:
            occ.append((slot, bool(_plan(m).get("new_chat"))))
    plan = AccountPlan(acc, total_left, new_left, today, end, occ, limits=limits)
    if acc.channel == "linkedin":
        from paralax.orchestrator.gates.runner import stored_linkedin_kind
        from paralax.orchestrator.linkedin_budget import invites_left

        planned_invites = sum(1 for m in planned if stored_linkedin_kind(m) == "connection_note")
        plan.invites_left = max(0, invites_left(session, acc, now) - planned_invites)
    return plan


def _campaign_share_left(session: Session, campaign: Campaign, channel: str, now: datetime) -> int | None:
    """First messages the campaign may still plan today on ``channel`` under its own per-day share (its
    sent ones and its planned ones today both count); None = it sets no share."""
    from paralax.orchestrator.pools import campaign_day_window, campaign_first_messages_today

    share = cl.campaign_limits(campaign).per_day.get(channel)
    if share is None:
        return None
    start, end = campaign_day_window(campaign, now)
    planned = 0
    for m in session.scalars(
        select(Message)
        .join(Lead, Lead.id == Message.lead_id)
        .where(
            Lead.campaign_id == campaign.id,
            Message.channel == channel,
            Message.status == "scheduled",
            Message.is_first_touch.is_(True),
        )
    ):
        raw = _plan(m).get("slot")
        slot = _aware(datetime.fromisoformat(raw)) if raw else None
        if slot is not None and start <= slot < end:
            planned += 1
    return max(0, share - campaign_first_messages_today(session, campaign, channel, now) - planned)


def _candidates(session: Session, channel: str) -> list[Message]:
    q = (
        select(Message)
        .join(MessageBatch, MessageBatch.id == Message.batch_id)
        .where(
            MessageBatch.status == "released",
            MessageBatch.channel == channel,
            Message.channel == channel,
            Message.direction == "out",
            Message.status == "approved",
        )
        .join(Lead, Lead.id == Message.lead_id)
        .join(CampaignCompany, CampaignCompany.id == Lead.campaign_company_id)
        # follow-ups before first touches, then Priority 1 targets first, then the order they were written
        .order_by(
            Message.sequence_step.desc(),
            func.coalesce(CampaignCompany.priority, 9),
            MessageBatch.created_at,
            Message.created_at,
            Message.id,
        )
    )
    msgs = list(session.scalars(q))
    if not msgs:
        return []
    # a message with a live (non-planner) send job is already on its way: never queue it twice
    lead_ids = {m.lead_id for m in msgs}
    busy: set[str] = set()
    for j in session.scalars(
        select(Job).where(
            Job.kind == "message.send",
            Job.status.in_(("queued", "running", "waiting")),
            Job.lead_id.in_(lead_ids),
        )
    ):
        if j.status == "waiting" and (j.waiting_for or "").startswith(PLAN_WAIT_PREFIX):
            continue
        mid = (j.payload or {}).get("message_id")
        if mid:
            busy.add(mid)
    return [m for m in msgs if m.id not in busy]


def _recipient(session: Session, msg: Message) -> tuple[Lead, CampaignCompany, Company, ContactPoint | None]:
    lead = session.get_one(Lead, msg.lead_id)
    cc = session.get_one(CampaignCompany, lead.campaign_company_id)
    company = session.get_one(Company, cc.company_id)
    cp = session.get(ContactPoint, msg.contact_point_id) if msg.contact_point_id else None
    if cp is None:
        cp = session.scalars(
            select(ContactPoint)
            .where(
                ContactPoint.person_id == lead.person_id,
                ContactPoint.channel == msg.channel,
                ContactPoint.verification == "verified",
                ContactPoint.erased_at.is_(None),
            )
            .order_by(ContactPoint.created_at, ContactPoint.id)
        ).first()
    return lead, cc, company, cp


# ------------------------------------------------------------------------------------------ planning


def plan_sends(
    session: Session,
    clock: Clock,
    *,
    rng: random.Random | None = None,
    channels: Iterable[str] = PLANNED_CHANNELS,
) -> PlanResult:
    """Plan today's sends for every released batch on the planned channels. Idempotent."""
    from paralax.compliance.base import get_pack, resolve_country
    from paralax.domain.send_only import is_send_only
    from paralax.orchestrator import send_only
    from paralax.orchestrator.gates.runner import stored_linkedin_kind

    rng = rng or random.Random()  # noqa: S311 - pacing jitter, not security
    now = clock.now()
    result = PlanResult()
    so_state = send_only.PlannerState(session, now)
    for channel in channels:
        cands = _candidates(session, channel)
        if not cands:
            continue
        cands = send_only.order_candidates(session, cands)
        p = pacing(channel)
        accounts = list(
            session.scalars(
                select(SendingAccount).where(SendingAccount.channel == channel).order_by(SendingAccount.id)
            )
        )
        plans = {a.id: _account_state(session, a, now) for a in accounts}
        preds: dict[tuple[Any, ...], Allowed] = {}
        shares: dict[str, int | None] = {}  # campaign id -> its first messages left today (None = no share)
        pred_limits: dict[int, CampaignLimits] = {}  # id(predicate) -> its campaign's limits (gaps)
        immediate: list[Message] = []

        for msg in cands:
            lead, cc, company, cp = _recipient(session, msg)
            campaign = session.get(Campaign, lead.campaign_id)
            so_window = None
            if channel == "linkedin" and is_send_only(campaign) and (msg.variant_id or "") == "send_only":
                # owner, 10 Dec 2026: a send-only campaign's own per-day, days, hours, gaps and company hold
                why = so_state.admit(msg, lead, cc, campaign)
                if why:
                    result.wait(why)
                    continue
                so_window = so_state.window(campaign)
            if cc.company_lock_at is not None:
                result.wait("company paused after a reply")
                continue
            pack = get_pack(resolve_country(company, cp) or "")
            if pack is None or cp is None:
                # cannot be paced (no allowed hours / no recipient): let the gates record the block now
                immediate.append(msg)
                continue
            key = (pack.country, campaign.id if campaign is not None else None)
            if so_window is not None:
                preds[key] = so_window
            elif key not in preds:
                preds[key] = campaign_predicate(pack, campaign, channel)
            if id(preds[key]) not in pred_limits:
                pred_limits[id(preds[key])] = cl.campaign_limits(campaign)
            new_chat = bool(msg.is_first_touch)
            invite = channel == "linkedin" and stored_linkedin_kind(msg) == "connection_note"
            # the campaign's own per-day share of the account's day (final review, 13 Dec 2026)
            if new_chat and campaign is not None and campaign.id not in shares:
                shares[campaign.id] = _campaign_share_left(session, campaign, channel, now)
            share_left = shares.get(campaign.id) if new_chat and campaign is not None else None
            if share_left is not None and share_left <= 0:
                result.wait(SHARE_WAIT)
                continue

            plan = None
            if msg.sending_account_id:
                plan = plans.get(msg.sending_account_id)
            else:
                th = session.scalars(
                    select(Thread)
                    .where(
                        Thread.lead_id == lead.id,
                        Thread.channel == channel,
                        Thread.sending_account_id.isnot(None),
                    )
                    .order_by(Thread.created_at.desc())
                ).first()
                if th is not None:
                    plan = plans.get(th.sending_account_id or "")  # thread-sticky (CO-014): never moved
                else:
                    best = [pl for pl in plans.values() if (pl.new_left if new_chat else pl.total_left) > 0]
                    best.sort(
                        key=lambda pl: (
                            invite and pl.invites_left <= 0,  # an account with invitations left first
                            -(pl.new_left if new_chat else pl.total_left),
                            pl.account.risk_score,
                            pl.account.id,
                        )
                    )
                    plan = best[0] if best else None
            if plan is None or plan.total_left <= 0 or (new_chat and plan.new_left <= 0):
                result.wait("no capacity left today (daily volume or warm-up cap)")
                continue
            if invite and plan.invites_left <= 0:
                # owner, 2 Dec 2026: never let a capped invitation reach the gate (it would be blocked for
                # good); it stays approved and rolls to the next day
                result.wait(INVITE_WAIT)
                continue
            if invite:
                plan.invites_left -= 1
            plan.total_left -= 1
            if new_chat:
                plan.new_left -= 1
            if share_left is not None and campaign is not None:
                shares[campaign.id] = share_left - 1
            plan.queue.append((msg, new_chat, preds[key]))

        for plan in plans.values():
            if not plan.queue:
                continue
            _slot_account(session, plan, p, rng, now, result, clock, pred_limits=pred_limits)

        for msg in immediate:
            _queue_job(session, msg, now, clock, slot=None)
            result.planned += 1
    return result


def _slot_account(
    session: Session,
    plan: AccountPlan,
    p: dict[str, Any],
    rng: random.Random,
    now: datetime,
    result: PlanResult,
    clock: Clock,
    *,
    pred_limits: dict[int, CampaignLimits] | None = None,
) -> None:
    """Place the account's queued sends. Gaps per campaign (``gaps_for``: the campaign's ranges, never below
    the account's minimum gap); every campaign's slots share the account's ``occupied`` list."""
    channel = plan.account.channel
    default_limits = cl.campaign_limits(None)
    run_size = (int(p["run_size"][0]), int(p["run_size"][1]))
    start = now + timedelta(seconds=1)
    # follow-ups first (people already talking to us), then new chats; grouped by recipient window
    for want_new in (False, True):
        groups: dict[int, list[tuple[Message, Allowed]]] = {}
        for msg, new_chat, ok in plan.queue:
            if new_chat == want_new and ok is not None:
                groups.setdefault(id(ok), []).append((msg, ok))
        for items in groups.values():
            ok = items[0][1]
            g = gaps_for(channel, (pred_limits or {}).get(id(ok)) or default_limits, plan.limits)
            any_gap = g.any_gap
            new_lo = g.new_chat[0]
            if getattr(ok, "send_only", False):
                # owner, 10 Dec 2026: one after another, each a random gap_min..gap_max (minutes) after this
                # campaign's previous request; the account's own minimum gaps still apply below (fit)
                from paralax.orchestrator.send_only import slot_times

                times = slot_times(ok, len(items), start, plan.horizon, rng)  # type: ignore[arg-type]
            else:
                ivs = allowed_intervals(ok, start, plan.horizon)
                gap = g.new_chat if want_new else g.follow_up
                times = spread(ivs, len(items), rng, gap, run_size)
            for i, (msg, _ok) in enumerate(items):
                if i >= len(times):
                    result.wait("no open sending window left today")
                    continue
                slot = fit(
                    times[i],
                    plan.occupied,
                    new_chat=want_new,
                    ok=ok,
                    end=plan.horizon,
                    any_gap=any_gap,
                    new_gap=new_lo,
                    rng=rng,
                )
                if slot is None:
                    result.wait("no open sending window left today")
                    continue
                plan.occupied.append((slot, want_new))
                if not msg.sending_account_id:
                    msg.sending_account_id = plan.account.id
                gr = dict(msg.gate_results or {})
                gr[PLAN_KEY] = {
                    "slot": slot.astimezone(UTC).isoformat(),
                    "day": plan.today,
                    "new_chat": want_new,
                    "account": plan.account.id,
                    "planned_at": now.astimezone(UTC).isoformat(),
                }
                msg.gate_results = gr
                msg.status = "scheduled"
                _queue_job(session, msg, now, clock, slot=slot)
                result.planned += 1
                result.slots.setdefault(plan.account.id, []).append(
                    {"message_id": msg.id, "slot": slot, "new_chat": want_new}
                )
    session.flush()


def _queue_job(session: Session, msg: Message, now: datetime, clock: Clock, *, slot: datetime | None) -> Job:
    from paralax.orchestrator.queue import enqueue

    when = slot or now
    payload: dict[str, Any] = {"message_id": msg.id}
    if slot is not None:
        payload.update(slot=slot.astimezone(UTC).isoformat(), planned=True)
    parked = session.scalars(
        select(Job).where(
            Job.idempotency_key == f"message.send:{msg.id}",
            Job.status == "waiting",
            Job.waiting_for.like(f"{PLAN_WAIT_PREFIX}%"),
        )
    ).first()
    if parked is not None:
        parked.status = "queued"
        parked.waiting_for = None
        parked.lease_owner = None
        parked.run_after = when
        parked.payload = {**(parked.payload or {}), **payload}
        session.flush()
        return parked
    lead = session.get_one(Lead, msg.lead_id)
    cc = session.get_one(CampaignCompany, lead.campaign_company_id)
    return enqueue(
        session,
        kind="message.send",
        payload=payload,
        idempotency_key=f"message.send:{msg.id}:plan:{when.astimezone(UTC).isoformat()}",
        run_after=when,
        lead_id=lead.id,
        campaign_id=lead.campaign_id,
        company_id=cc.company_id,
        clock=clock,
    )


def park_for_planner(session: Session, approval_id: str, batch: MessageBatch) -> int:
    """On release of a planned-channel batch: hand its parked send jobs to the planner instead of releasing
    them all at once. Returns how many were handed over."""
    n = 0
    for j in session.scalars(
        select(Job).where(
            Job.status == "waiting", Job.waiting_for == f"approval:{approval_id}", Job.kind == "message.send"
        )
    ):
        j.waiting_for = f"{PLAN_WAIT_PREFIX}{batch.id}"
        n += 1
    session.flush()
    return n


# ------------------------------------------------------------------------------------------ at send time


@dataclass(frozen=True)
class Hold:
    action: str  # missed | wait
    until: datetime | None = None
    reason: str = ""


def before_send(
    session: Session,
    msg: Message,
    payload: dict[str, Any],
    now: datetime,
    *,
    rng: random.Random | None = None,
) -> Hold | None:
    """Pacing check right before a paced-channel send. None = go ahead.

    * a planned slot missed by more than the grace (worker down, backlog): back to the planner;
    * closer than the minimum gap to this number's previous message (any: the account's minimum gap, default
      20 s; new chats: the campaign's new-chat minimum, ``gaps_for``): wait until the gap has passed (plus a
      little jitter).
    """
    if msg.channel not in PLANNED_CHANNELS or not msg.sending_account_id:
        return None
    rng = rng or random.Random()  # noqa: S311
    p = pacing(msg.channel)
    slot = payload.get("slot")
    if slot:
        at = _aware(datetime.fromisoformat(str(slot)))
        if at is not None and (now - at).total_seconds() > float(p["missed_slot_grace_seconds"]):
            gr = dict(msg.gate_results or {})
            gr.pop(PLAN_KEY, None)
            msg.gate_results = gr
            if msg.status == "scheduled":
                msg.status = "approved"
            record_event(
                session,
                entity_type="message",
                entity_id=msg.id,
                type="message.slot_missed",
                actor_type="system",
                actor_id="send_planner",
                payload={"slot": str(slot), "late_seconds": int((now - at).total_seconds())},
                clock=_Fixed(now),
            )
            session.flush()
            return Hold("missed", None, "planned time passed; re-planned in the next open window")
    g = _message_gaps(session, msg, now)
    if (msg.gate_results or {}).get("is_reply"):
        held = _reply_backlog_hold(session, msg, now, rng, g)
        if held is not None:
            return held
    any_gap = g.any_gap
    new_lo = g.new_chat[0]
    base = select(func.max(Message.sent_at)).where(
        Message.sending_account_id == msg.sending_account_id,
        Message.direction == "out",
        Message.status.in_(COUNTED),
        Message.id != msg.id,
        Message.sent_at.isnot(None),
    )
    last_any = _aware(session.scalar(base))
    wait_until: datetime | None = None
    if last_any is not None and (now - last_any).total_seconds() < any_gap:
        wait_until = last_any + timedelta(seconds=any_gap + rng.uniform(1, 10))
    if msg.is_first_touch:
        last_new = _aware(session.scalar(base.where(Message.is_first_touch.is_(True))))
        if last_new is not None and (now - last_new).total_seconds() < new_lo:
            t = last_new + timedelta(seconds=new_lo + rng.uniform(5, 90))
            wait_until = max(wait_until or t, t)
    if wait_until is not None:
        return Hold("wait", wait_until, "minimum gap since this number's previous message")
    return None


PENDING_REPLY_STATUSES = ("approved", "scheduled")
CM_AGENT = "conversation_manager"


def reply_written_at(session: Session, msg: Message) -> datetime | None:
    """When the person wrote the message this draft answers (the Conversation Manager stores its id)."""
    meta = (msg.gate_results or {}).get(CM_AGENT) or {}
    inbound = session.get(Message, meta.get("in_reply_to")) if meta.get("in_reply_to") else None
    if inbound is None:
        return None
    return _aware(inbound.received_at or inbound.created_at)


def _recipient_pack(session: Session, msg: Message) -> Any:
    from paralax.compliance.base import get_pack, resolve_country

    lead = session.get(Lead, msg.lead_id)
    cc = session.get(CampaignCompany, lead.campaign_company_id) if lead is not None else None
    co = session.get(Company, cc.company_id) if cc is not None else None
    cp = session.get(ContactPoint, msg.contact_point_id) if msg.contact_point_id else None
    return get_pack(resolve_country(co, cp) or "")


def _message_gaps(session: Session, msg: Message, now: datetime) -> Gaps:
    """``gaps_for`` this message: its campaign's gaps, its sending account's minimum gap."""
    acc = session.get(SendingAccount, msg.sending_account_id) if msg.sending_account_id else None
    lead = session.get(Lead, msg.lead_id)
    campaign = session.get(Campaign, lead.campaign_id) if lead is not None else None
    acc_limits = cl.account_limits(acc, now) if acc is not None else None
    return gaps_for(msg.channel or "", cl.campaign_limits(campaign), acc_limits)


def _reply_backlog_hold(
    session: Session, msg: Message, now: datetime, rng: random.Random, g: Gaps
) -> Hold | None:
    """Replies that piled up while replies were not allowed (weekend, night; owner decision 10 Nov 2026) go
    out when the reply window opens OLDEST FIRST (by when the person wrote, across the channel's numbers) and
    paced per sending number with
    the follow-up gaps, never in a burst. Replies written inside the reply window are not held here (they
    already carry the Conversation Manager's human-pace delay); the 20 s floor still applies to every send.
    """
    written = reply_written_at(session, msg)
    if written is None:
        return None
    pack = _recipient_pack(session, msg)
    if pack is None or pack.allowed_now(written, is_reply=True, channel=msg.channel or ""):
        return None  # not a backlog reply
    lo, hi = g.follow_up
    # an older backlog reply still waiting (on any number of this channel) -> it goes first: the person who
    # wrote earliest is answered first; the gaps below are per number
    for other in session.scalars(
        select(Message).where(
            Message.channel == msg.channel,
            Message.direction == "out",
            Message.status.in_(PENDING_REPLY_STATUSES),
            Message.id != msg.id,
        )
    ):
        if not (other.gate_results or {}).get("is_reply"):
            continue
        w2 = reply_written_at(session, other)
        if w2 is None or (w2, other.id) >= (written, msg.id):
            continue
        jobs = session.scalars(
            select(Job).where(
                Job.kind == "message.send",
                Job.status.in_(("queued", "running")),
                Job.lead_id == other.lead_id,
            )
        )
        if any((j.payload or {}).get("message_id") == other.id for j in jobs):  # only if it can still go
            return Hold("wait", now + timedelta(seconds=rng.uniform(lo, hi)), "an older reply goes first")
    # paced per number: at least the follow-up minimum since this number's previous message
    last = _aware(
        session.scalar(
            select(func.max(Message.sent_at)).where(
                Message.sending_account_id == msg.sending_account_id,
                Message.direction == "out",
                Message.status.in_(COUNTED),
                Message.id != msg.id,
                Message.sent_at.isnot(None),
            )
        )
    )
    if last is not None and (now - last).total_seconds() < lo:
        return Hold("wait", last + timedelta(seconds=rng.uniform(lo, hi)), "pacing replies after the weekend")
    return None


class _Fixed:
    def __init__(self, at: datetime) -> None:
        self._at = at

    def now(self) -> datetime:
        return self._at


# ------------------------------------------------------------------------------------------ failures → health

_BLOCK_RE = re.compile(r"\bblock(?:ed|ing)?\b", re.IGNORECASE)
_RESTRICT_RE = re.compile(r"restrict", re.IGNORECASE)
_UNDELIVERABLE_RE = re.compile(
    r"undeliver|not\s+delivered|deliver(?:y)?\s+fail|failed\s+to\s+deliver|could\s+not\s+deliver",
    re.IGNORECASE,
)


def classify_failure(exc: BaseException) -> str | None:
    """What a WhatsApp provider error means for the number's health: block | restriction | undeliverable."""
    text = str(getattr(exc, "reason", "") or exc)
    if _RESTRICT_RE.search(text):
        return "restriction"
    if _BLOCK_RE.search(text):
        return "block"
    if _UNDELIVERABLE_RE.search(text):
        return "undeliverable"
    return None


def record_send_failure(
    session: Session, account: SendingAccount, msg: Message, exc: BaseException, *, clock: Clock
) -> str | None:
    """Feed a WhatsApp delivery failure into account health (``account_health.record_account_signal``).

    blocked → ``block`` (CO-042 rest); restricted → ``restriction`` (CO-046); undeliverable → an
    ``account.send_failure`` event, and the Nth one in 24 h on this number → one ``warning`` signal (CO-046).
    Returns the signal kind recorded (or None).
    """
    if msg.channel != "whatsapp":
        return None
    meaning = classify_failure(exc)
    if meaning is None:
        return None
    from paralax.orchestrator.account_health import SIGNAL_EVENT, record_account_signal

    lead = session.get(Lead, msg.lead_id)
    campaign_id = lead.campaign_id if lead is not None else None
    detail = {
        "message_id": msg.id,
        "lead_id": msg.lead_id,
        "error": type(exc).__name__,
        "source": "send_path",
    }
    if meaning in ("block", "restriction"):
        record_account_signal(session, account, meaning, clock=clock, payload=detail, campaign_id=campaign_id)
        return meaning
    from paralax.db.models import Event

    record_event(
        session,
        entity_type="sending_account",
        entity_id=account.id,
        type="account.send_failure",
        actor_type="system",
        actor_id="send_path",
        campaign_id=campaign_id,
        payload={"meaning": meaning, **detail},
        clock=clock,
    )
    session.flush()
    since = clock.now() - timedelta(hours=24)
    fails = session.scalar(
        select(func.count(Event.id)).where(
            Event.entity_type == "sending_account",
            Event.entity_id == account.id,
            Event.type == "account.send_failure",
            Event.occurred_at >= since,
        )
    )
    already = [
        e
        for e in session.scalars(
            select(Event).where(
                Event.entity_type == "sending_account",
                Event.entity_id == account.id,
                Event.type == SIGNAL_EVENT,
                Event.occurred_at >= since,
            )
        )
        if (e.payload or {}).get("source") == "send_path" and (e.payload or {}).get("kind") == "warning"
    ]
    if int(fails or 0) >= int(pacing("whatsapp")["undeliverable_warning_count_24h"]) and not already:
        record_account_signal(
            session,
            account,
            "warning",
            clock=clock,
            payload={**detail, "reason": f"{fails} undeliverable sends in 24 h"},
            campaign_id=campaign_id,
        )
        return "warning"
    return None
