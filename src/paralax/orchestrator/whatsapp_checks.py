"""The WhatsApp "is this number on WhatsApp?" check: checker account, pacing, daily cap and cache.

Owner decision of 10 Nov 2026 (Contact Finder CHANGELOG v1.4, CF-022 and CF-026), enforced here in code:

- **Its own budget, separate from sending.** Checks are counted in ``whatsapp_number_checks``, never in
  ``messages``: at most ``checker.max_checks_per_checker_per_day`` (50) per checker number per day (the
  account's time zone), with a random gap of ``gap_seconds_min``..``gap_seconds_max`` (20-60 s) between two
  checks on the same number.
- **A separate checker number.** A WhatsApp ``SendingAccount`` whose ``config.roles`` is ``["check"]`` (check
  only; the pool never sends from it) is preferred, then one with both ``check`` and ``send``. A plain sending
  number is used only when NO account has the ``check`` role, and then within the same cap. Accounts must be
  usable (active or warming, not rested, subscription active) and connected >= ``min_account_age_hours`` (24).
- **Never twice.** Answers are cached by the salted phone hash (``domain.suppression.hash_value``) with
  ``checked_at`` and the checking account. A cached "live" or "not on WhatsApp" is reused until
  ``checker.cache_days`` (90) have passed; errors are never cached as answers (they still count against the
  cap, because a lookup was made).
- **Waiting, not working round.** At the cap or inside a gap the check raises ``WhatsAppCheckDeferred`` with
  the time to try again; the Contact Finder re-queues itself for then. It never switches to a sending number
  to get round a checker's cap.

Callers own the transaction: rows are added and flushed, nothing commits.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.adapters.capabilities.whatsapp_check import WhatsAppCheck
from paralax.adapters.impl._common import AdapterNotConfigured
from paralax.core.clock import Clock, SystemClock
from paralax.db.models import AccountPool, SendingAccount, WhatsAppNumberCheck
from paralax.domain.normalize import normalize_phone
from paralax.domain.suppression import hash_value

USABLE_STATUSES = frozenset({"active", "warming"})
FALLBACK = {
    "max_checks_per_checker_per_day": 50,
    "gap_seconds_min": 20,
    "gap_seconds_max": 60,
    "prefer_check_only_account": True,
    "fallback_to_sending_number": True,
    "cache_days": 90,
    "min_account_age_hours": 24,
}


class WhatsAppCheckDeferred(Exception):
    """No checker may check right now. ``reason``: cap_reached | gap | no_checker_account."""

    def __init__(self, reason: str, retry_at: datetime | None = None) -> None:
        super().__init__(f"{reason} (retry at {retry_at.isoformat() if retry_at else 'unknown'})")
        self.reason = reason
        self.retry_at = retry_at


@dataclass(frozen=True)
class CheckerConfig:
    cap: int
    gap_min: float
    gap_max: float
    prefer_check_only: bool
    fallback_to_sending: bool
    cache_days: int
    min_age_hours: float

    @classmethod
    def from_mapping(cls, d: dict[str, Any]) -> CheckerConfig:
        m = {**FALLBACK, **{k: v for k, v in (d or {}).items() if v is not None}}
        lo, hi = float(m["gap_seconds_min"]), float(m["gap_seconds_max"])
        return cls(
            cap=int(m["max_checks_per_checker_per_day"]),
            gap_min=min(lo, hi),
            gap_max=max(lo, hi),
            prefer_check_only=bool(m["prefer_check_only_account"]),
            fallback_to_sending=bool(m["fallback_to_sending_number"]),
            cache_days=int(m["cache_days"]),
            min_age_hours=float(m["min_account_age_hours"]),
        )


@lru_cache(maxsize=1)
def checker_config() -> CheckerConfig:
    """From the Contact Finder's defaults.yaml (``whatsapp_lookup.checker`` + ``min_account_age_hours``)."""
    try:
        from paralax.agents.knowledge import KnowledgeBase

        wl = dict(KnowledgeBase.load("contact_finder").defaults.get("whatsapp_lookup") or {})
    except Exception:  # noqa: BLE001 - the fallbacks are the owner's numbers too
        wl = {}
    return CheckerConfig.from_mapping(
        {**dict(wl.get("checker") or {}), "min_account_age_hours": wl.get("min_account_age_hours")}
    )


# ------------------------------------------------------------------------------------------- accounts


def account_roles(account: SendingAccount) -> frozenset[str]:
    roles = (account.config or {}).get("roles")
    if not isinstance(roles, list | tuple) or not roles:
        return frozenset({"send"})
    return frozenset(str(r) for r in roles)


def _day_window(account: SendingAccount, now: datetime) -> tuple[datetime, datetime]:
    from paralax.orchestrator.gates.health import day_window_utc

    return day_window_utc(now, account.timezone or "Asia/Dubai")


def checks_today(session: Session, account: SendingAccount, now: datetime) -> int:
    start, end = _day_window(account, now)
    return int(
        session.scalar(
            select(func.count(WhatsAppNumberCheck.id)).where(
                WhatsAppNumberCheck.sending_account_id == account.id,
                WhatsAppNumberCheck.checked_at >= start,
                WhatsAppNumberCheck.checked_at < end,
            )
        )
        or 0
    )


def next_allowed_at(session: Session, account: SendingAccount) -> datetime | None:
    return session.scalar(
        select(func.max(WhatsAppNumberCheck.next_allowed_at)).where(
            WhatsAppNumberCheck.sending_account_id == account.id
        )
    )


def _usable(session: Session, account: SendingAccount, now: datetime, cfg: CheckerConfig) -> bool:
    if account.status not in USABLE_STATUSES or account.subscription_status not in ("active", ""):
        return False
    if account.rested_until is not None and account.rested_until > now:
        return False
    created = getattr(account, "created_at", None)
    if created is not None and created > now - timedelta(hours=cfg.min_age_hours):
        return False  # CF-026: never a freshly connected account
    pool = session.get(AccountPool, account.pool_id)
    return pool is None or pool.status == "active"


def checker_candidates(session: Session, now: datetime, cfg: CheckerConfig) -> list[SendingAccount]:
    """Usable WhatsApp accounts allowed to check, in preference order (check-only, then check+send, then a
    sending number only when no account at all has the ``check`` role)."""
    from paralax.domain.mystery_shop import is_mystery_shop_account

    all_rows = list(session.scalars(select(SendingAccount).where(SendingAccount.channel == "whatsapp")))
    rows = [
        a
        for a in all_rows
        if not is_mystery_shop_account(a)  # the mystery-shop number is used for its enquiries only (M1)
    ]
    if not rows:
        # testing mode with a single number (owner, 10 Nov): checking whether a number is on WhatsApp sends
        # nothing, so the mystery-shop number may do it when it is the only WhatsApp number there is
        from paralax.orchestrator import sandbox

        if sandbox.active_number(session):
            return [a for a in all_rows if _usable(session, a, now, cfg)]
    any_checker = any("check" in account_roles(a) for a in rows)
    usable = [a for a in rows if _usable(session, a, now, cfg)]
    check_only = [a for a in usable if "check" in account_roles(a) and "send" not in account_roles(a)]
    dual = [a for a in usable if "check" in account_roles(a) and "send" in account_roles(a)]
    out = (check_only + dual) if cfg.prefer_check_only else (dual + check_only)
    if not any_checker and cfg.fallback_to_sending:
        out += [a for a in usable if "send" in account_roles(a)]
    return out


def choose_checker(session: Session, now: datetime, cfg: CheckerConfig | None = None) -> SendingAccount:
    """The first preferred account with room and outside its gap; else ``WhatsAppCheckDeferred``."""
    cfg = cfg or checker_config()
    cands = checker_candidates(session, now, cfg)
    if not cands:
        raise WhatsAppCheckDeferred("no_checker_account")
    waits: list[tuple[datetime, str]] = []
    for a in cands:
        if checks_today(session, a, now) >= cfg.cap:
            waits.append((_day_window(a, now)[1], "cap_reached"))
            continue
        nxt = next_allowed_at(session, a)
        if nxt is not None and now < nxt:
            waits.append((nxt, "gap"))
            continue
        return a
    retry_at, reason = min(waits)
    raise WhatsAppCheckDeferred(reason, retry_at)


# ------------------------------------------------------------------------------------------- cache


def cached_check(
    session: Session, number_e164: str, now: datetime, cfg: CheckerConfig | None = None
) -> WhatsAppNumberCheck | None:
    """The newest live / not-live answer for this number within the cache period (errors never count)."""
    cfg = cfg or checker_config()
    h = hash_value("phone", number_e164)
    return session.scalars(
        select(WhatsAppNumberCheck)
        .where(
            WhatsAppNumberCheck.number_hash == h,
            WhatsAppNumberCheck.status.in_(("live", "not_live")),
            WhatsAppNumberCheck.checked_at >= now - timedelta(days=cfg.cache_days),
        )
        .order_by(WhatsAppNumberCheck.checked_at.desc())
        .limit(1)
    ).first()


def _as_check(row: WhatsAppNumberCheck, number: str) -> WhatsAppCheck:
    return WhatsAppCheck(
        number=number,
        live=row.status == "live",
        name=row.profile_name or "",
        is_business=bool(row.is_business),
        provider=row.provider,
        checked_at=row.checked_at,
        cached=True,
        account_id=row.sending_account_id or "",
    )


class PacedWhatsAppChecker:
    """The only way callers get a WhatsApp checker when a database is available (the registry wraps)."""

    def __init__(
        self,
        inner: Any,
        *,
        implementation: str,
        session: Session,
        campaign_id: str | None = None,
        clock: Clock | None = None,
        agent: str = "contact_finder",
        config: CheckerConfig | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.inner = inner
        self.name = implementation
        self.session = session
        self.campaign_id = campaign_id
        self.clock = clock or SystemClock()
        self.agent = agent
        self.cfg = config or checker_config()
        self.rng = rng or random.SystemRandom()

    def check(self, number_e164: str, *, account: Any = None) -> WhatsAppCheck:
        num = normalize_phone(number_e164) or number_e164
        now = self.clock.now()
        hit = cached_check(self.session, num, now, self.cfg)
        if hit is not None:
            return _as_check(hit, num)
        checker = choose_checker(self.session, now, self.cfg)  # raises WhatsAppCheckDeferred
        row = WhatsAppNumberCheck(
            number_hash=hash_value("phone", num),
            status="error",
            sending_account_id=checker.id,
            provider=self.name,
            agent=self.agent,
            campaign_id=self.campaign_id,
            checked_at=now,
            next_allowed_at=now + timedelta(seconds=self.rng.uniform(self.cfg.gap_min, self.cfg.gap_max)),
        )
        try:
            res = self.inner.check(num, account=checker)
        except AdapterNotConfigured:
            raise  # no lookup was made: nothing to count
        except Exception as exc:  # noqa: BLE001 - fail closed: an error is never "live"
            row.error = type(exc).__name__[:64]
            self.session.add(row)
            self.session.flush()
            return WhatsAppCheck(
                number=num,
                live=None,
                provider=self.name,
                error=row.error,
                checked_at=now,
                account_id=checker.id,
            )
        row.status = {True: "live", False: "not_live"}.get(res.live, "error")
        row.profile_name = (res.name or "")[:200]
        row.is_business = bool(res.is_business)
        row.error = (res.error or "")[:64]
        self.session.add(row)
        self.session.flush()
        return res.model_copy(update={"account_id": checker.id, "cached": False})
