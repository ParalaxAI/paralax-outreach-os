"""Send-only LinkedIn campaigns (owner, 10 Dec 2026): planning and the step right before each request.

Every request still goes through ``message.send``: all nine gates and the outbox. This module only adds the
campaign's own pace on top of the account's caps:

* **planner** (``send_planner.plan_sends`` calls ``PlannerState.admit``): the campaign's per-day (Dubai day),
  one person per company a day, the campaign's days and hours (D2), top order first, a running campaign only,
  nothing while the go-live hold is on (the health gate would block it for good). A company where someone
  accepted or replied is held: the rest of its people are not asked. Slots are spaced by the campaign's own
  random gap and still respect the account's own pacing and limits (``services.campaign_limits``). Days and
  hours are ``domain.send_only.settings_of``: the campaign's LinkedIn hours from its limits, else its own;
* **before the send** (``sends.handle_message_send`` calls ``before_send``): the same checks again at the
  slot, the gap since this campaign's previous request, then a paced profile read when we don't know the
  person's LinkedIn id yet: already connected or a request already waiting -> skipped; not found -> skipped;
  a LinkedIn warning or disconnect -> the account and the campaign stop and the owner gets an alert.
"""

from __future__ import annotations

import logging
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import (
    AccountAction,
    Campaign,
    CampaignCompany,
    ContactPoint,
    Lead,
    Message,
    SendingAccount,
)
from paralax.domain import send_only as so

log = logging.getLogger(__name__)

MSG_KEY = "send_only"
SENT = ("sending", "sent", "delivered", "bounced")
READ_AGENT = "send_only"
REPLIED_STATES = ("engaged", "replied", "warm", "meeting_booked", "proposal_sent", "won", "lost")


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _dubai_day(t: datetime) -> str:
    return t.astimezone(so.DUBAI).date().isoformat()


def _day_start(now: datetime) -> datetime:
    local = now.astimezone(so.DUBAI)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def _set_meta(msg: Message, **values: Any) -> None:
    gr = dict(msg.gate_results or {})
    cur = gr.get(MSG_KEY) if isinstance(gr.get(MSG_KEY), dict) else {}
    gr[MSG_KEY] = {**cur, **values}
    msg.gate_results = gr


def rank_of(msg: Message) -> float:
    meta = (msg.gate_results or {}).get(MSG_KEY)
    r = meta.get("rank") if isinstance(meta, dict) else None
    return float(r) if isinstance(r, int | float) else 1e12


def _campaign_notes(session: Session, campaign_id: str, statuses: tuple[str, ...]):  # type: ignore[no-untyped-def]
    return (
        select(Message, Lead)
        .join(Lead, Lead.id == Message.lead_id)
        .where(
            Lead.campaign_id == campaign_id,
            Message.channel == "linkedin",
            Message.direction == "out",
            Message.linkedin_kind == "connection_note",
            Message.status.in_(statuses),
        )
    )


def last_campaign_send(session: Session, campaign_id: str) -> datetime | None:
    t = session.scalar(
        select(func.max(Message.sent_at))
        .join(Lead, Lead.id == Message.lead_id)
        .where(
            Lead.campaign_id == campaign_id,
            Message.channel == "linkedin",
            Message.direction == "out",
            Message.linkedin_kind == "connection_note",
            Message.status.in_(SENT),
            Message.variant_id == "send_only",
        )
    )
    return _aware(t)


def company_hold(session: Session, lead: Lead) -> str | None:
    """Why the rest of this company is held: someone at the company accepted or replied (None = not held)."""
    cc = session.get(CampaignCompany, lead.campaign_company_id)
    if cc is not None and cc.company_lock_at is not None:
        return "someone at this company replied"
    others = list(
        session.scalars(
            select(Lead).where(Lead.campaign_company_id == lead.campaign_company_id, Lead.id != lead.id)
        )
    )
    if not others:
        return None
    if any(o.state in REPLIED_STATES for o in others):
        return "someone at this company replied"
    ids = [o.id for o in others]
    if session.scalars(
        select(Message.id).where(Message.lead_id.in_(ids), Message.direction == "in").limit(1)
    ).first():
        return "someone at this company replied"
    accepted = session.scalars(
        select(ContactPoint.id)
        .join(Lead, Lead.person_id == ContactPoint.person_id)
        .where(
            Lead.id.in_(ids),
            ContactPoint.channel == "linkedin",
            ContactPoint.linkedin_connected_at.isnot(None),
        )
        .limit(1)
    ).first()
    return "someone at this company accepted the connection request" if accepted else None


def mark_held(session: Session, msg: Message, why: str, clock: Clock | None, now: datetime) -> None:
    from paralax.orchestrator.send_planner import PLAN_KEY

    gr = dict(msg.gate_results or {})
    gr.pop(PLAN_KEY, None)
    msg.gate_results = gr
    msg.status = "blocked"
    _set_meta(msg, outcome="held", why=why, at=now.astimezone(UTC).isoformat())
    lead = session.get(Lead, msg.lead_id)
    record_event(
        session,
        entity_type="message",
        entity_id=msg.id,
        type="send_only.held",
        actor_type="system",
        actor_id="send_only",
        campaign_id=lead.campaign_id if lead is not None else None,
        payload={"why": why, "lead_id": msg.lead_id},
        clock=clock or _Fixed(now),
    )


def hold_company_now(session: Session, lead: Lead, clock: Clock) -> int:
    """Someone at ``lead``'s company accepted or replied: hold every request to the rest of that company that
    hasn't gone yet, now (the planner and the step before a send apply the same rule later anyway). Only
    send-only connection requests are touched. Returns how many were held."""
    others = list(
        session.scalars(
            select(Message)
            .join(Lead, Lead.id == Message.lead_id)
            .where(
                Lead.campaign_company_id == lead.campaign_company_id,
                Lead.id != lead.id,
                Message.channel == "linkedin",
                Message.direction == "out",
                Message.linkedin_kind == "connection_note",
                Message.status.in_(("draft", "approved", "scheduled")),
            )
        )
    )
    n = 0
    for msg in others:
        other = session.get(Lead, msg.lead_id)
        why = company_hold(session, other) if other is not None else None
        if why is None or MSG_KEY not in (msg.gate_results or {}):
            continue
        mark_held(session, msg, why, clock, clock.now())
        n += 1
    return n


def mark_skipped(session: Session, msg: Message, why: str, clock: Clock, *, detail: str = "") -> None:
    from paralax.orchestrator.send_planner import PLAN_KEY

    gr = dict(msg.gate_results or {})
    gr.pop(PLAN_KEY, None)
    msg.gate_results = gr
    msg.status = "blocked"
    _set_meta(msg, outcome="skipped", why=why, at=clock.now().astimezone(UTC).isoformat())
    lead = session.get(Lead, msg.lead_id)
    record_event(
        session,
        entity_type="message",
        entity_id=msg.id,
        type="send_only.skipped",
        actor_type="system",
        actor_id="send_only",
        campaign_id=lead.campaign_id if lead is not None else None,
        payload={"why": why, "detail": detail[:300], "lead_id": msg.lead_id},
        clock=clock,
    )


class _Fixed:
    def __init__(self, t: datetime) -> None:
        self.t = t

    def now(self) -> datetime:
        return self.t


# ------------------------------------------------------------------------------------------ planner


class Window:
    """The campaign's allowed-time predicate for the planner, with its own gaps (seconds)."""

    send_only = True

    def __init__(self, campaign: Campaign, settings: so.Settings, earliest: datetime | None) -> None:
        self.campaign_id = campaign.id
        self.settings = settings
        self.gap = (float(settings.gap_min) * 60.0, float(settings.gap_max) * 60.0)
        self.earliest = earliest

    def __call__(self, t: datetime) -> bool:
        from paralax.orchestrator import sandbox

        if sandbox.DEMO_ANYTIME:
            return True
        return so.allowed_at(self.settings, t)


@dataclass
class _CampaignDay:
    settings: so.Settings
    window: Window
    used: int  # sent today + planned for today (Dubai day)
    companies: set[str] = field(default_factory=set)  # campaign_company ids sent / planned today


@dataclass
class PlannerState:
    """One planner run's view of the send-only campaigns (built lazily per campaign)."""

    session: Session
    now: datetime
    held_by_hold: bool | None = None
    days: dict[str, _CampaignDay] = field(default_factory=dict)

    def _held(self) -> bool:
        if self.held_by_hold is None:
            from paralax.services.ops import is_held

            self.held_by_hold = is_held(self.session)
        return self.held_by_hold

    def _day(self, campaign: Campaign) -> _CampaignDay:
        from paralax.orchestrator.send_planner import PLAN_KEY

        d = self.days.get(campaign.id)
        if d is not None:
            return d
        s = so.settings_of(campaign)
        today = _dubai_day(self.now)
        start = _day_start(self.now)
        used = 0
        companies: set[str] = set()
        last: datetime | None = last_campaign_send(self.session, campaign.id)
        for m, lead in self.session.execute(_campaign_notes(self.session, campaign.id, SENT)):
            t = _aware(m.sent_at)
            if t is not None and t >= start:
                used += 1
                companies.add(lead.campaign_company_id)
        for m, lead in self.session.execute(_campaign_notes(self.session, campaign.id, ("scheduled",))):
            plan = (m.gate_results or {}).get(PLAN_KEY) or {}
            slot = _aware(datetime.fromisoformat(plan["slot"])) if plan.get("slot") else None
            if plan.get("day") == today or (slot is not None and _dubai_day(slot) == today):
                used += 1
                companies.add(lead.campaign_company_id)
                if slot is not None and (last is None or slot > last):
                    last = slot
        earliest = last + timedelta(minutes=s.gap_min) if last is not None else None
        d = _CampaignDay(settings=s, window=Window(campaign, s, earliest), used=used, companies=companies)
        self.days[campaign.id] = d
        return d

    def admit(self, msg: Message, lead: Lead, cc: CampaignCompany, campaign: Campaign) -> str | None:
        """None = plan it now; else why it waits (it stays ``approved``). A held company's message is marked
        held here (status ``blocked``) and the reason returned."""
        if campaign.status != "active" or not campaign.approved_brief_id:
            return "send-only campaign not running (paused or not started)"
        if self._held():
            return "testing mode is on: LinkedIn requests wait for GO LIVE"
        why = company_hold(self.session, lead)
        if why:
            mark_held(self.session, msg, why, None, self.now)
            return "company held: " + why
        d = self._day(campaign)
        if msg.sending_account_id != d.settings.account_id:
            if not d.settings.account_id:
                return "send-only campaign has no LinkedIn account chosen"
            msg.sending_account_id = d.settings.account_id
        if d.used >= d.settings.per_day:
            return "send-only campaign's per-day reached: the rest go on its next sending day"
        if cc.id in d.companies:
            return "one person per company a day (send-only campaign)"
        d.used += 1
        d.companies.add(cc.id)
        return None

    def window(self, campaign: Campaign) -> Window:
        return self._day(campaign).window


def order_candidates(session: Session, cands: list[Message]) -> list[Message]:
    """Send-only requests in their list order (top order first), in the places the planner gave them."""
    idx = [i for i, m in enumerate(cands) if (m.variant_id or "") == "send_only"]
    if len(idx) < 2:
        return cands
    ordered = sorted((cands[i] for i in idx), key=lambda m: (rank_of(m), m.created_at, m.id))
    out = list(cands)
    for i, m in zip(idx, ordered, strict=True):
        out[i] = m
    return out


def slot_times(
    window: Window,
    count: int,
    start: datetime,
    end: datetime,
    rng: random.Random,
) -> list[datetime]:
    """``count`` times from ``start`` (or the campaign's earliest), each a random gap_min..gap_max after the
    previous one, inside the campaign's window (minute resolution). Fewer when the day runs out."""
    from paralax.orchestrator.send_planner import next_allowed

    lo, hi = window.gap
    t = start
    if window.earliest is not None and window.earliest > t:
        t = window.earliest
    else:
        t = t + timedelta(seconds=rng.uniform(0, min(lo, 600.0)))
    out: list[datetime] = []
    for _ in range(count):
        nxt = next_allowed(window, t, end)
        if nxt is None:
            break
        out.append(nxt)
        t = nxt + timedelta(seconds=rng.uniform(lo, hi))
    return out


# ------------------------------------------------------------------------------------------ before the send


@dataclass(frozen=True)
class Step:
    action: str  # stop | wait
    until: datetime | None = None
    result: dict[str, Any] = field(default_factory=dict)


def _back(session: Session, msg: Message, why: str) -> Step:
    """Not now: back to ``approved`` for the planner (nothing lost, nothing blocked)."""
    from paralax.orchestrator.send_planner import PLAN_KEY

    gr = dict(msg.gate_results or {})
    gr.pop(PLAN_KEY, None)
    msg.gate_results = gr
    if msg.status == "scheduled":
        msg.status = "approved"
    session.commit()
    return Step("stop", None, {"send_only_waiting": why})


def _reads_room(session: Session, acc: SendingAccount, lead: Lead, now: datetime) -> str | None:
    """Why a profile read can't happen now (None = it can). The account's profile reads a day (default 50),
    its people per company a day (default 3, counted across campaigns), and room in the one daily budget for
    the read AND the request after it."""
    from paralax.orchestrator import linkedin_budget as lb
    from paralax.orchestrator.gates.health import day_window_utc, sent_count
    from paralax.services.campaign_limits import account_limits

    limits = account_limits(acc, now)
    if lb.reads_today(session, acc, now) >= limits.profile_reads_per_day:
        return f"the account's {limits.profile_reads_per_day} profile reads for today are used"
    if lb._company_reads_today(session, lead, now) >= limits.reads_per_company_per_day:
        return f"{limits.reads_per_company_per_day} people at this company already read today"
    start, end = day_window_utc(now, acc.timezone or "Asia/Dubai")
    used = sent_count(session, start=start, end=end, account_id=acc.id) + lb.actions_today(session, acc, now)
    if used + 2 > lb.daily_cap(acc, now):
        return "the account's daily activity budget has no room for a read and a request"
    return None


def _send_room(session: Session, acc: SendingAccount, now: datetime) -> str | None:
    from paralax.orchestrator import linkedin_budget as lb
    from paralax.orchestrator.gates.health import day_window_utc, sent_count

    if lb.invites_left(session, acc, now) <= 0:
        return "the account's connection-request limit is reached (day, week or waiting for an answer)"
    start, end = day_window_utc(now, acc.timezone or "Asia/Dubai")
    used = sent_count(session, start=start, end=end, account_id=acc.id) + lb.actions_today(session, acc, now)
    if used + 1 > lb.daily_cap(acc, now):
        return "the account's daily activity budget is used"
    return None


def _lookup(account: SendingAccount) -> Callable[[str, str], dict[str, Any]]:
    """How to look one person up through the account (one call: no posts, no notification)."""
    from paralax.orchestrator.chat_sends import chat_sender_for

    sender = chat_sender_for(account)
    fn = getattr(sender, "lookup_user", None)
    if callable(fn):
        return fn  # type: ignore[no-any-return]
    client = getattr(sender, "client", None)
    if client is not None and callable(getattr(client, "get_user", None)):
        from paralax.adapters.impl.unipile import profile_identifier

        return lambda ident, ref: client.get_user(profile_identifier(ident), ref)
    from paralax.orchestrator.errors import Permanent

    raise Permanent(f"no LinkedIn profile lookup for provider {account.provider!r}")


def relation(user: dict[str, Any]) -> str:
    """'connected' | 'pending' | 'none' from a looked-up profile."""
    from paralax.orchestrator.linkedin_owner_test import is_connected

    if is_connected(user) is True:
        return "connected"
    for key in ("invitation", "relation_request", "pending_invitation"):
        inv = user.get(key)
        if isinstance(inv, dict):
            status = str(inv.get("status") or inv.get("state") or "").lower()
            kind = str(inv.get("type") or "").lower()
            if status in ("", "pending", "sent") or kind in ("sent", "pending"):
                return "pending"
        elif inv is True or (isinstance(inv, str) and inv.lower() in ("pending", "sent")):
            return "pending"
    return "none"


def before_send(
    factory: sessionmaker[Session], message_id: str, clock: Clock, *, rng: random.Random | None = None
) -> Step | None:
    """The send-only checks right before a connection request. None = not a send-only request, or go on to
    the account step, the pacing step and the nine gates."""
    from paralax.orchestrator import sandbox
    from paralax.orchestrator.gates.runner import stored_linkedin_kind

    rng = rng or random.Random()  # noqa: S311 - pacing jitter, not security
    with factory() as s:
        msg = s.get(Message, message_id)
        if msg is None or msg.channel != "linkedin" or msg.direction != "out":
            return None
        if stored_linkedin_kind(msg) != "connection_note":
            return None
        lead = s.get_one(Lead, msg.lead_id)
        campaign = s.get(Campaign, lead.campaign_id)
        if not so.is_send_only(campaign):
            return None
        assert campaign is not None  # noqa: S101 - is_send_only(None) is False
        if msg.status not in ("approved", "scheduled"):
            return Step("stop", None, {"send_only_not_waiting": msg.status})
        now = clock.now()
        settings = so.settings_of(campaign)
        if campaign.status != "active" or not campaign.approved_brief_id:
            return _back(s, msg, "campaign paused")
        from paralax.services.ops import is_held

        if is_held(s):
            return _back(s, msg, "testing mode is on")
        acc = s.get(SendingAccount, settings.account_id) if settings.account_id else None
        if acc is None:
            return _back(s, msg, "no LinkedIn account chosen")
        if msg.sending_account_id != acc.id:
            msg.sending_account_id = acc.id
        from paralax.orchestrator.sends import _unusable_reason

        unusable = _unusable_reason(acc, now)
        if unusable:
            return _back(s, msg, f"the LinkedIn account can't send ({unusable})")
        if not sandbox.DEMO_ANYTIME and not so.allowed_at(settings, now):
            return _back(s, msg, "outside the campaign's days and hours")
        why = company_hold(s, lead)
        if why:
            mark_held(s, msg, why, clock, now)
            s.commit()
            return Step("stop", None, {"send_only_held": why})
        start = _day_start(now)
        sent_today = 0
        companies: set[str] = set()
        for m, other in s.execute(_campaign_notes(s, campaign.id, SENT)):
            t = _aware(m.sent_at)
            if t is not None and t >= start:
                sent_today += 1
                companies.add(other.campaign_company_id)
        if sent_today >= settings.per_day:
            return _back(s, msg, "per day reached")
        if lead.campaign_company_id in companies:
            return _back(s, msg, "one person per company a day")
        last = last_campaign_send(s, campaign.id)
        gap = timedelta(minutes=settings.gap_min)
        if last is not None and now - last < gap:
            until = last + gap + timedelta(seconds=rng.uniform(5, 90))
            s.commit()
            return Step("wait", until, {"send_only_gap_until": until.isoformat()})
        room = _send_room(s, acc, now)
        if room:
            return _back(s, msg, room)
        cp = s.get(ContactPoint, msg.contact_point_id) if msg.contact_point_id else None
        if cp is None:
            s.commit()
            return None  # the target gate records the block
        if (cp.provider_ref or "").strip():
            s.commit()
            return None
        from paralax.services.campaign_options import campaign_options

        if not campaign_options(campaign).get("linkedin_profile_reading", True):
            return _back(s, msg, "LinkedIn profile reading is switched off for this campaign")
        refused = _reads_room(s, acc, lead, now)
        if refused:
            return _back(s, msg, refused)
        s.add(
            AccountAction(
                sending_account_id=acc.id,
                kind="profile_read",
                status="done",
                agent=READ_AGENT,
                campaign_id=campaign.id,
                lead_id=lead.id,
                reason="send_only: check the person before the connection request (connected or waiting?)",
                occurred_at=now,
            )
        )
        record_event(
            s,
            entity_type="lead",
            entity_id=lead.id,
            type="linkedin.profile_read",
            actor_type="system",
            actor_id=READ_AGENT,
            campaign_id=campaign.id,
            payload={"sending_account_id": acc.id, "reason": "send_only"},
            clock=clock,
        )
        s.commit()
        ident, acc_ref, acc_id, cp_id = cp.value_normalized, acc.provider_account_ref or acc.id, acc.id, cp.id

    from paralax.orchestrator.errors import ChannelProblem, Permanent

    try:
        user = _lookup_for(acc_id, factory)(ident, acc_ref)
    except ChannelProblem as exc:
        stop_for_channel_problem(factory, message_id, exc, clock, during="profile read")
        return Step("stop", None, {"send_only_channel_problem": str(exc)[:300]})
    except Permanent as exc:
        with factory() as s:
            msg = s.get_one(Message, message_id)
            mark_skipped(s, msg, "profile not found", clock, detail=str(exc))
            s.commit()
        return Step("stop", None, {"send_only_skipped": "profile not found"})
    except Exception as exc:  # noqa: BLE001 - a passing failure: try again on the next plan
        log.warning("send-only profile read failed for message %s: %s", message_id, type(exc).__name__)
        with factory() as s:
            return _back(
                s, s.get_one(Message, message_id), "the profile could not be read; tried again later"
            )

    with factory() as s:
        msg = s.get_one(Message, message_id)
        cp = s.get_one(ContactPoint, cp_id)
        rel = relation(user or {})
        pid = str((user or {}).get("provider_id") or "").strip()
        if rel == "connected":
            mark_skipped(s, msg, "already connected", clock)
            s.commit()
            return Step("stop", None, {"send_only_skipped": "already connected"})
        if rel == "pending":
            mark_skipped(s, msg, "a connection request is already waiting", clock)
            s.commit()
            return Step("stop", None, {"send_only_skipped": "request already waiting"})
        if not pid:
            mark_skipped(s, msg, "profile not found", clock)
            s.commit()
            return Step("stop", None, {"send_only_skipped": "profile not found"})
        cp.provider_ref = pid
        s.commit()
    return None


def _lookup_for(account_id: str, factory: sessionmaker[Session]) -> Callable[[str, str], dict[str, Any]]:
    with factory() as s:
        acc = s.get_one(SendingAccount, account_id)
        s.expunge(acc)
    return _lookup(acc)


def stop_for_channel_problem(
    factory: sessionmaker[Session], message_id: str, exc: BaseException, clock: Clock, *, during: str
) -> None:
    """A LinkedIn warning, limit or disconnect during a send-only step: pause the account (one warning stops
    everything on it) and the campaign, and alert the owner. Never masks the original error."""
    from paralax.alerts.service import raise_alert
    from paralax.services.account_controls import pause_for_platform_problem

    try:
        with factory() as s:
            msg = s.get_one(Message, message_id)
            lead = s.get_one(Lead, msg.lead_id)
            campaign = s.get_one(Campaign, lead.campaign_id)
            acc = s.get(SendingAccount, msg.sending_account_id) if msg.sending_account_id else None
            if acc is not None and acc.status not in ("paused", "banned", "suspended", "retired"):
                pause_for_platform_problem(s, acc, reason=str(exc)[:300], clock=clock, actor_id="send_only")
            if msg.status == "scheduled":
                msg.status = "approved"
            if campaign.status == "active":
                from paralax.services.send_only import pause

                pause(
                    s,
                    campaign,
                    actor_id="send_only",
                    actor_type="system",
                    clock=clock,
                    reason=f"LinkedIn problem during a {during}: {exc}",
                )
            raise_alert(
                s,
                severity="critical",
                kind="send_only_stopped",
                dedupe_key=f"send_only_stopped:{campaign.id}",
                subject=f"Send-only campaign stopped: {campaign.name}",
                message=(
                    f"LinkedIn reported a problem during a {during} ({str(exc)[:200]}). The account and the "
                    "campaign are paused. Check the account on LinkedIn, then resume the account (Accounts) "
                    "and the campaign."
                ),
                clock=clock,
            )
            s.commit()
    except Exception:  # noqa: BLE001
        log.exception("could not stop send-only campaign after a channel problem (message %s)", message_id)
