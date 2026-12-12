"""LinkedIn account budget: one Sales Navigator account sends AND reads (owner decision 2026-11-09).

This replaces Channel Operator rule CO-057 ("sender accounts send only"). The account is a single point of
failure, so every action on it is counted against ONE daily activity budget, enforced here in code:

- **One budget.** The account's ``current_daily_volume`` is its whole daily activity budget for LinkedIn:
  messages, invitations and InMails (counted from ``messages``) plus profile reads and Sales Navigator
  searches (counted from ``account_actions``). The send-side health gate and the pool count reads too.
  Raising the budget is a Gate 4 decision like any volume raise.
- **Profile-read cap (hard).** At most ``PROFILE_READ_DAILY_CAP`` (50) full-profile reads per account per
  day (account's time zone), shared by the Buyer Mapper, Contact Finder and Person Profiler, and counted
  inside the budget. When no account has room the read is refused and logged as ``deferred``: the agent
  waits for the next day. It never switches to Apify on its own.
- **Sales Navigator first.** A full-profile read needs a stated ``sn_gap`` (what Sales Navigator search and
  lead data could not tell us) and is only for a lead on the approved target list who will be messaged
  (campaign switch on, company approved, lead may receive outreach, nobody suppressed, no kill switch).
- **24-hour rule.** If a campaign's reads have been deferred for more than 24 hours without a read going
  through, the system raises one Gate 4 proposal to use the Apify fallback for that campaign. The adapter
  registry refuses Apify profile readers unless such a decision is approved.
- **InMail.** Only for Priority 1 people where a connection request isn't suitable, and only while the
  adapter-reported monthly credit balance (``platform_limit["inmail_credits"]``) has credits left. Unknown
  balance = no InMail (fail closed).
- **Not reads.** A search engine's preview of a LinkedIn profile uses no account of ours and is never counted
  here (owner decision G2). The one account may be the founder's own; reads through it are allowed (G1).
- **A second account later.** Accounts carry ``config["roles"]`` (default ``["send", "read"]``). A real team
  member's account set to ``["read"]`` is preferred for reads, so reads move to it; read-only accounts are
  never chosen for sending. No fake or dummy accounts, ever: every account is a real person's.

Callers own the transaction: nothing here commits.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import (
    AccountAction,
    AccountPool,
    Campaign,
    CampaignCompany,
    Decision,
    KillSwitch,
    Lead,
    Person,
    SendingAccount,
)

if TYPE_CHECKING:
    from paralax.services.campaign_limits import AccountLimits

PROFILE_READ_DAILY_CAP = 50  # owner decision 2026-11-09: per account per day, shared by three agents
READING_AGENTS = frozenset({"buyer_mapper", "contact_finder", "person_profiler"})
APIFY_FALLBACK_KEY = "linkedin_profile.apify_fallback"
BLOCKED_HOURS_BEFORE_PROPOSAL = 24
PROPOSING_AGENT = "channel_operator"  # owns account health and budgets
DEFAULT_ROLES = ("send", "read")
USABLE_STATUSES = frozenset({"active", "warming"})
BUDGET_KINDS = ("profile_read", "sn_search")


class ProfileReadRefused(Exception):
    """A profile read (or Sales Navigator search) was refused. ``reason`` is a stable code."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


# ------------------------------------------------------------------------------------------- counting


def account_roles(account: SendingAccount) -> frozenset[str]:
    roles = (account.config or {}).get("roles")
    if not isinstance(roles, list | tuple) or not roles:
        return frozenset(DEFAULT_ROLES)
    return frozenset(str(r) for r in roles)


def _window(account: SendingAccount, now: datetime) -> tuple[datetime, datetime]:
    from paralax.orchestrator.gates.health import day_window_utc

    return day_window_utc(now, account.timezone or "Asia/Dubai")


def actions_today(
    session: Session, account: SendingAccount, now: datetime, kinds: tuple[str, ...] = BUDGET_KINDS
) -> int:
    start, end = _window(account, now)
    return int(
        session.scalar(
            select(func.count(AccountAction.id)).where(
                AccountAction.sending_account_id == account.id,
                AccountAction.status == "done",
                AccountAction.kind.in_(kinds),
                AccountAction.occurred_at >= start,
                AccountAction.occurred_at < end,
            )
        )
        or 0
    )


def reads_today(session: Session, account: SendingAccount, now: datetime) -> int:
    return actions_today(session, account, now, ("profile_read",))


def activity_today(session: Session, account: SendingAccount, now: datetime) -> int:
    """Sends (messages, invitations, InMails) plus reads and searches: the one budget's usage."""
    from paralax.orchestrator.gates.health import sent_count

    start, end = _window(account, now)
    return sent_count(session, start=start, end=end, account_id=account.id) + actions_today(
        session, account, now
    )


@dataclass(frozen=True)
class AccountRoom:
    account: SendingAccount
    reads_left: int
    budget_left: int
    read_cap: int = PROFILE_READ_DAILY_CAP  # the account's profile reads a day

    @property
    def room(self) -> int:
        return min(self.reads_left, self.budget_left)


def _usable(session: Session, account: SendingAccount, now: datetime) -> bool:
    if account.status not in USABLE_STATUSES or (account.subscription_status or "") != "active":
        return False
    if account.rested_until is not None and account.rested_until > now:
        return False
    pool = session.get(AccountPool, account.pool_id)
    return pool is not None and pool.status == "active"


def _kill_switched(session: Session, account: SendingAccount, campaign_id: str | None) -> bool:
    for ks in session.scalars(select(KillSwitch).where(KillSwitch.engaged.is_(True))):
        scope, ref = (ks.scope or "").lower(), ks.scope_ref or ""
        if (
            scope == "global"
            or (scope == "channel" and ref == "linkedin")
            or (scope == "account" and ref == account.id)
            or (scope == "pool" and ref == account.pool_id)
            or (scope == "campaign" and campaign_id and ref == campaign_id)
        ):
            return True
    return False


# Owner, 2 Dec 2026 (LOCKED: the account is permanent): a LinkedIn account new to Paralax ramps up. Days since
# ``health[WARMUP_KEY]`` (set by Connect LinkedIn, or by the owner's first Resume) -> most actions a day
# (messages, invitations and profile reads together). From day 21 the account's own daily volume applies.
WARMUP_KEY = "linkedin_warmup_from"
WARMUP_STEPS: tuple[tuple[int, int], ...] = ((7, 10), (14, 20), (21, 35))
# Owner, 12 Dec 2026: an account that is NOT new (already in daily use on LinkedIn, e.g. Harman's) can be
# marked "already warmed up" by an admin on Accounts. Then no warm-up step applies; every other cap still
# does.
WARMUP_WAIVED_KEY = "linkedin_warmup_waived"  # in health: {"at", "by", "reason"}


def warmup_waived(account: SendingAccount) -> bool:
    return isinstance((account.health or {}).get(WARMUP_WAIVED_KEY), dict)


def _ramp_step(account: SendingAccount, now: datetime) -> int | None:
    """The warm-up step's most actions a day for a LinkedIn account inside its warm-up weeks (counted from
    ``health[WARMUP_KEY]``), else None. An unreadable start date is the strictest step."""
    if account.channel != "linkedin":
        return None
    raw = (account.health or {}).get(WARMUP_KEY)
    if not raw:
        return None
    try:
        since = datetime.fromisoformat(str(raw))
    except ValueError:
        return WARMUP_STEPS[0][1]
    days = (now - since).days
    for until_day, cap in WARMUP_STEPS:
        if days < until_day:
            return cap
    return None


def ramp_running(account: SendingAccount, now: datetime) -> bool:
    """A LinkedIn account inside its warm-up weeks and not marked already warmed up: the account's default
    mode (``campaign_limits``) is "warmup" while this holds."""
    return not warmup_waived(account) and _ramp_step(account, now) is not None


def in_warmup(account: SendingAccount, now: datetime) -> bool:
    """A LinkedIn account still inside its warm-up weeks, with its mode set (or defaulting) to warm-up and
    not marked already warmed up by the owner."""
    from paralax.services.campaign_limits import account_limits

    return ramp_running(account, now) and account_limits(account, now).mode == "warmup"


def daily_cap(account: SendingAccount, now: datetime, *, limits: AccountLimits | None = None) -> int:
    """Most actions today: the account's daily actions (owner-set; default its daily volume), held to the
    warm-up step while it warms up, and never above its daily volume while throttled or resting. Every
    channel's daily volume (the health gate, ``pools.headroom``). An email inbox: the lower of its daily
    actions and its emails per inbox a day, of those the owner set (neither set: both are its daily volume,
    so today's figure). ``limits``: already resolved for ``now``."""
    from paralax.services.campaign_limits import account_limits, account_sets

    limits = limits if limits is not None else account_limits(account, now)
    cap = limits.daily_actions
    if account.channel == "email" and account_sets(account, "email_per_inbox_per_day"):
        cap = (
            min(cap, limits.email_per_inbox_per_day)
            if account_sets(account, "daily_actions")
            else limits.email_per_inbox_per_day
        )
    if limits.mode == "warmup" and not warmup_waived(account):
        step = _ramp_step(account, now)
        if step is not None:
            cap = min(cap, step)
    if limits.throttled:
        cap = min(cap, int(account.current_daily_volume or 0))
    return cap


def invites_left(session: Session, account: SendingAccount, now: datetime) -> int:
    """How many more connection requests this account may send now: the lowest of what is left today, this
    week and under the waiting-for-an-answer cap (the account's own settings, default the UAE pack's figures,
    or LinkedIn's own figure when lower). The send planner keeps the rest ``approved`` so they roll to the
    next day; the compliance gate checks the caps again at send time."""
    from paralax.compliance.base import get_pack
    from paralax.orchestrator.gates.runner import _linkedin_invite_counts, _linkedin_pending_invites
    from paralax.services.campaign_limits import account_limits

    pack = get_pack("AE")
    rules = dict(((pack.rules if pack is not None else None) or {}).get("linkedin") or {})
    own = account_limits(account, now)
    limits = account.platform_limit or {}
    today, week = _linkedin_invite_counts(session, account, now)
    room: list[int] = []
    remaining = limits.get("remaining_invites")
    if isinstance(remaining, int | float):
        room.append(int(remaining))
    for keys, owner_cap, used in (
        (("daily_invites", "invites_per_day"), own.invites_per_day, today),
        (("weekly_invites", "invites_per_week"), own.invites_per_week, week),
    ):
        caps = [c for c in (*(limits.get(k) for k in keys), owner_cap) if isinstance(c, int | float)]
        room.append(int(min(caps)) - used)
    days = int(rules.get("pending_window_days") or 21)
    room.append(own.pending_max - _linkedin_pending_invites(session, account, now, days))
    return max(0, min(room))


def account_room(session: Session, account: SendingAccount, now: datetime) -> AccountRoom:
    from paralax.services.campaign_limits import account_limits

    budget = daily_cap(account, now)
    read_cap = account_limits(account, now).profile_reads_per_day
    return AccountRoom(
        account=account,
        reads_left=max(0, read_cap - reads_today(session, account, now)),
        budget_left=max(0, budget - activity_today(session, account, now)),
        read_cap=read_cap,
    )


def _reading_accounts(session: Session, now: datetime, campaign_id: str | None) -> list[AccountRoom]:
    """Every usable LinkedIn account allowed to read, with its room today (may be zero)."""
    rooms: list[AccountRoom] = []
    for acc in session.scalars(select(SendingAccount).where(SendingAccount.channel == "linkedin")):
        if "read" not in account_roles(acc) or not _usable(session, acc, now):
            continue
        if _kill_switched(session, acc, campaign_id):
            continue
        rooms.append(account_room(session, acc, now))
    # a dedicated reader (a real team member's account without the send role) takes reads first
    rooms.sort(key=lambda r: ("send" in account_roles(r.account), -r.room, r.account.id))
    return rooms


# ------------------------------------------------------------------------------------------- reads


def _check_lead(session: Session, *, campaign_id: str, lead_id: str) -> Lead:
    from paralax.domain.lead_states import may_receive_outreach
    from paralax.domain.suppression import is_suppressed
    from paralax.services.campaign_options import option

    campaign = session.get(Campaign, campaign_id)
    if campaign is None:
        raise ProfileReadRefused("campaign_missing")
    if not option(campaign, "linkedin_profile_reading"):
        raise ProfileReadRefused("linkedin_profile_reading_off")
    lead = session.get(Lead, lead_id) if lead_id else None
    if lead is None or lead.campaign_id != campaign_id:
        raise ProfileReadRefused("lead_not_in_campaign")
    cc = session.get(CampaignCompany, lead.campaign_company_id)
    if cc is None or cc.campaign_id != campaign_id or not cc.in_approved_target_list:
        raise ProfileReadRefused("company_not_in_approved_target_list")
    try:
        reachable = may_receive_outreach(lead.state)
    except ValueError:
        reachable = False
    if not reachable:
        raise ProfileReadRefused("lead_will_not_be_messaged", lead.state)
    person = session.get(Person, lead.person_id)
    if person is None or person.erased_at is not None:
        raise ProfileReadRefused("person_missing_or_erased")
    hits = is_suppressed(session, person_id=person.id, company_id=cc.company_id)
    if hits:
        raise ProfileReadRefused("suppressed", ", ".join(hits))
    return lead


# Owner, 2 Dec 2026. Profile reads look like a person browsing. Since 12 Dec 2026 (campaign-limits design)
# these are the defaults: the account's settings (reads a day, per company) and the campaign's (read days,
# hours, gap) override them through ``services/campaign_limits``.
READ_DAYS = frozenset({0, 1, 2, 3, 4})  # Monday-Friday, Dubai time
READ_HOURS = (9, 18)  # 09:00-18:00 Dubai
READS_PER_COMPANY_PER_DAY = 3  # never a sweep of one company's staff
READ_GAP_SECONDS = (30.0, 90.0)  # a random pause between two reads on the same account
READS_IN_TESTING_KEY = "linkedin_reads_in_testing"  # campaign option; off: no reads before GO LIVE


def _sleep(seconds: float) -> None:  # tests replace this
    import os
    import time as _time

    if os.environ.get("PARALAX_ENV", "") != "test":
        _time.sleep(seconds)


def _reading_window_ok(now: datetime, days: frozenset[int], hours: tuple[time, time]) -> bool:
    """Inside the read days and hours (Dubai time; start inclusive, end exclusive)."""
    from zoneinfo import ZoneInfo

    local = now.astimezone(ZoneInfo("Asia/Dubai"))
    return local.weekday() in days and hours[0] <= local.time().replace(tzinfo=None) < hours[1]


def _window_text(days: frozenset[int], hours: tuple[time, time]) -> str:
    names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    which = ", ".join(names[d] for d in sorted(days)) or "no day"
    return f"{which} {hours[0].strftime('%H:%M')}-{hours[1].strftime('%H:%M')} Dubai time"


def _dubai_day_start(now: datetime) -> datetime:
    from zoneinfo import ZoneInfo

    local = now.astimezone(ZoneInfo("Asia/Dubai"))
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def _company_reads_today(session: Session, lead: Lead, now: datetime) -> int:
    """Profile reads today (Dubai day) of people at the lead's company, through any campaign (owner, 12 Dec
    2026: counts are shared across campaigns)."""
    start = _dubai_day_start(now)
    cc = session.get(CampaignCompany, lead.campaign_company_id)
    if cc is None:
        same_company = select(Lead.id).where(Lead.campaign_company_id == lead.campaign_company_id)
    else:
        same_company = (
            select(Lead.id)
            .join(CampaignCompany, CampaignCompany.id == Lead.campaign_company_id)
            .where(CampaignCompany.company_id == cc.company_id)
        )
    return int(
        session.scalar(
            select(func.count(AccountAction.id)).where(
                AccountAction.kind == "profile_read",
                AccountAction.status == "done",
                AccountAction.occurred_at >= start,
                AccountAction.lead_id.in_(same_company),
            )
        )
        or 0
    )


def _pace_reads(
    session: Session, account: SendingAccount, now: datetime, gap_seconds: tuple[float, float]
) -> None:
    """Wait out a random gap (the campaign's read gap, default 30-90 s) since this account's previous read
    (never two reads back to back)."""
    import random

    last = session.scalar(
        select(func.max(AccountAction.occurred_at)).where(
            AccountAction.sending_account_id == account.id,
            AccountAction.kind == "profile_read",
            AccountAction.status == "done",
        )
    )
    if last is None:
        return
    if last.tzinfo is None:
        from datetime import UTC

        last = last.replace(tzinfo=UTC)
    gap = random.uniform(*gap_seconds)  # noqa: S311 - pacing jitter, not security
    wait = gap - (now - last).total_seconds()
    if wait > 0:
        _sleep(wait)


def reserve_profile_read(
    session: Session,
    *,
    agent: str,
    campaign_id: str,
    lead_id: str,
    sn_gap: str,
    clock: Clock,
    job_id: str | None = None,
) -> SendingAccount:
    """Count one full-profile read and return the account to read with, or raise ``ProfileReadRefused``.

    Every call that reads a LinkedIn profile through one of our accounts goes through here first (the
    adapter registry wraps account-based profile readers so they can't skip it).
    """
    now = clock.now()
    if agent not in READING_AGENTS:
        raise ProfileReadRefused("agent_may_not_read_profiles", agent)
    gap = (sn_gap or "").strip()
    if not gap:
        raise ProfileReadRefused(
            "sales_navigator_first", "say what Sales Navigator search and lead data could not tell us"
        )
    lead = _check_lead(session, campaign_id=campaign_id, lead_id=lead_id)
    from paralax.services import ops
    from paralax.services.campaign_limits import account_limits, campaign_limits

    campaign = session.get(Campaign, campaign_id)
    reads_in_testing = (getattr(campaign, "options", None) or {}).get(READS_IN_TESTING_KEY) is True
    if ops.is_held(session) and not reads_in_testing:
        raise ProfileReadRefused("testing_mode_no_reads", "LinkedIn profiles are read only after GO LIVE")
    camp_limits = campaign_limits(campaign)
    if not _reading_window_ok(now, camp_limits.read_days, camp_limits.read_hours):
        raise ProfileReadRefused(
            "outside_reading_hours", _window_text(camp_limits.read_days, camp_limits.read_hours)
        )
    usable = _reading_accounts(session, now, campaign_id)
    # the account the read would use decides how many people per company a day (none usable: the default)
    preferred = next((r for r in usable if r.room > 0), usable[0] if usable else None)
    per_company = (
        account_limits(preferred.account, now).reads_per_company_per_day
        if preferred is not None
        else READS_PER_COMPANY_PER_DAY
    )
    if _company_reads_today(session, lead, now) >= per_company:
        raise ProfileReadRefused("company_daily_read_cap", f"at most {per_company} people per company a day")

    if not usable:
        # resting, banned, paused, kill-switched or no account at all: not a cap wait, so no deferral
        raise ProfileReadRefused("no_usable_reading_account")
    rooms = [r for r in usable if r.room > 0]
    if not rooms:
        session.add(
            AccountAction(
                kind="profile_read",
                status="deferred",
                agent=agent,
                campaign_id=campaign_id,
                lead_id=lead.id,
                reason=gap[:1000],
                occurred_at=now,
            )
        )
        session.flush()
        record_event(
            session,
            entity_type="lead",
            entity_id=lead.id,
            type="linkedin.profile_read_deferred",
            actor_type="system",
            actor_id=agent,
            campaign_id=campaign_id,
            payload={
                "cap": max(r.read_cap for r in usable),
                "why": "every reading account is at its cap or budget",
            },
            job_id=job_id,
            clock=clock,
        )
        review_blocked_reads(session, campaign_id=campaign_id, clock=clock)
        at_read_cap = all(r.reads_left == 0 for r in usable)
        raise ProfileReadRefused(
            "daily_read_cap_reached" if at_read_cap else "daily_activity_budget_reached",
            f"{max(r.read_cap for r in usable)} reads a day per account, inside one daily budget; "
            "wait for tomorrow",
        )

    chosen = rooms[0].account
    _pace_reads(session, chosen, now, camp_limits.read_gap_seconds)
    session.add(
        AccountAction(
            sending_account_id=chosen.id,
            kind="profile_read",
            status="done",
            agent=agent,
            campaign_id=campaign_id,
            lead_id=lead.id,
            reason=gap[:1000],
            occurred_at=now,
        )
    )
    session.flush()
    record_event(
        session,
        entity_type="lead",
        entity_id=lead.id,
        type="linkedin.profile_read",
        actor_type="agent",
        actor_id=agent,
        campaign_id=campaign_id,
        payload={"sending_account_id": chosen.id, "sn_gap": gap[:300]},
        job_id=job_id,
        clock=clock,
    )
    return chosen


def reserve_sn_search(
    session: Session, *, agent: str, campaign_id: str | None, clock: Clock, note: str = ""
) -> SendingAccount:
    """Count one Sales Navigator search (inside the budget, not the read cap) and return the account."""
    now = clock.now()
    if agent not in READING_AGENTS:
        raise ProfileReadRefused("agent_may_not_search", agent)
    if campaign_id:
        from paralax.services.campaign_options import option

        campaign = session.get(Campaign, campaign_id)
        if campaign is None or not option(campaign, "linkedin_profile_reading"):
            raise ProfileReadRefused("linkedin_profile_reading_off")
    rooms = [r for r in _reading_accounts(session, now, campaign_id) if r.budget_left > 0]
    if not rooms:
        raise ProfileReadRefused("daily_activity_budget_reached", "wait for tomorrow")
    rooms.sort(key=lambda r: ("send" in account_roles(r.account), -r.budget_left, r.account.id))
    chosen = rooms[0].account
    session.add(
        AccountAction(
            sending_account_id=chosen.id,
            kind="sn_search",
            status="done",
            agent=agent,
            campaign_id=campaign_id,
            reason=(note or "")[:1000],
            occurred_at=now,
        )
    )
    session.flush()
    return chosen


# ------------------------------------------------------------------------------------------- 24-hour rule


def blocked_since(session: Session, campaign_id: str) -> datetime | None:
    """When this campaign's reads started waiting: the first deferral after its last successful read."""
    last_done = session.scalar(
        select(func.max(AccountAction.occurred_at)).where(
            AccountAction.campaign_id == campaign_id,
            AccountAction.kind == "profile_read",
            AccountAction.status == "done",
        )
    )
    q = select(func.min(AccountAction.occurred_at)).where(
        AccountAction.campaign_id == campaign_id,
        AccountAction.kind == "profile_read",
        AccountAction.status == "deferred",
    )
    if last_done is not None:
        q = q.where(AccountAction.occurred_at >= last_done)
    return session.scalar(q)


def apify_fallback_decision(session: Session, campaign_id: str, statuses: tuple[str, ...]) -> Decision | None:
    return session.scalars(
        select(Decision)
        .where(
            Decision.campaign_id == campaign_id,
            Decision.default_key == APIFY_FALLBACK_KEY,
            Decision.status.in_(statuses),
        )
        .order_by(Decision.created_at.desc())
    ).first()


def apify_fallback_approved(session: Session, campaign_id: str | None) -> bool:
    if not campaign_id:
        return False
    return apify_fallback_decision(session, campaign_id, ("approved",)) is not None


def review_blocked_reads(session: Session, *, campaign_id: str, clock: Clock) -> Decision | None:
    """Raise the Apify-fallback proposal once a campaign's reads have waited more than 24 hours."""
    since = blocked_since(session, campaign_id)
    if since is None or clock.now() - since <= timedelta(hours=BLOCKED_HOURS_BEFORE_PROPOSAL):
        return None
    if apify_fallback_decision(session, campaign_id, ("pending", "approved")) is not None:
        return None
    from paralax.agents.base import ProposedDecision
    from paralax.services.decisions import propose

    waiting = int(
        session.scalar(
            select(func.count(func.distinct(AccountAction.lead_id))).where(
                AccountAction.campaign_id == campaign_id,
                AccountAction.kind == "profile_read",
                AccountAction.status == "deferred",
                AccountAction.occurred_at >= since,
            )
        )
        or 0
    )
    hours = int((clock.now() - since).total_seconds() // 3600)
    proposal = ProposedDecision(
        default_key=APIFY_FALLBACK_KEY,
        proposed_value={"use": "apify", "for": "linkedin_profile", "scope": "this campaign"},
        scope_type="campaign",
        scope_ref={"campaign_id": campaign_id},
        reasoning=(
            f"LinkedIn profile reads for this campaign have waited {hours} hours: our account is at its "
            f"{PROFILE_READ_DAILY_CAP}-a-day read cap. {waiting} people are waiting for a profile read. "
            "Approving lets the readers use the Apify fallback for this campaign; rejecting keeps them "
            "waiting for the account's daily cap to free up."
        ),
        expected_effect="Waiting profile reads go through Apify instead of our account; the campaign moves.",
        cost_estimate="Apify usage per profile read (metered)",
        risk=(
            "Apify scrapes public LinkedIn data outside our account; it does not touch our account's "
            "budget, but it is a third-party scraper."
        ),
        confidence=0.6,
    )
    return propose(session, agent=PROPOSING_AGENT, proposal=proposal, campaign_id=campaign_id, clock=clock)


def review_all_blocked_reads(session: Session, clock: Clock) -> int:
    """Scheduler hook: check every campaign that has deferred reads. Returns proposals raised."""
    ids = session.scalars(
        select(AccountAction.campaign_id)
        .where(AccountAction.status == "deferred", AccountAction.campaign_id.is_not(None))
        .distinct()
    )
    raised = 0
    for cid in list(ids):
        if review_blocked_reads(session, campaign_id=cid, clock=clock) is not None:
            raised += 1
    return raised


# ------------------------------------------------------------------------------------------- InMail


def inmail_credits(account: SendingAccount) -> dict[str, Any] | None:
    """The adapter-reported credit record: {"balance", "monthly_allowance", "renews_at", "reported_at"}."""
    rec = (account.platform_limit or {}).get("inmail_credits")
    if not isinstance(rec, dict) or not isinstance(rec.get("balance"), int):
        return None
    return rec


def inmail_reasons(
    *, priority: int | None, account: SendingAccount, connection_request_suitable: bool
) -> list[str]:
    """Reasons an InMail may not be sent (empty = allowed): Priority 1 only, only where a connection
    request isn't suitable, only with adapter-reported credits left (unknown balance = no)."""
    r: list[str] = []
    if priority != 1:
        r.append("inmail:priority_1_only")
    if connection_request_suitable:
        r.append("inmail:connection_request_suitable")
    credits = inmail_credits(account)
    if credits is None:
        r.append("inmail:credit_balance_unknown")
    elif credits["balance"] <= 0:
        r.append("inmail:no_credits_left")
    return r


def inmail_blocks(
    session: Session, *, account: SendingAccount, lead: Lead, connection_request_suitable: bool
) -> list[str]:
    cc = session.get(CampaignCompany, lead.campaign_company_id)
    return inmail_reasons(
        priority=cc.priority if cc is not None else None,
        account=account,
        connection_request_suitable=connection_request_suitable,
    )


def inmail_plan(account: SendingAccount, needed: int) -> dict[str, Any]:
    """How many of ``needed`` InMails this month's balance covers, for planning (no balance = none)."""
    credits = inmail_credits(account) or {}
    balance = int(credits.get("balance", 0) or 0)
    return {
        "balance": balance,
        "monthly_allowance": credits.get("monthly_allowance"),
        "renews_at": credits.get("renews_at"),
        "can_send": min(max(0, needed), balance),
        "short_by": max(0, needed - balance),
    }
