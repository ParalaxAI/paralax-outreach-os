"""Pause / resume a sending account from the dashboard (owner, 2 Dec 2026: "pause LinkedIn until it is safe").

A paused account sends nothing (pools, health gate), reads nothing (``linkedin_budget``: only active/warming
accounts read) and, when the OWNER paused it, is not polled at all (``chat_poll``). An owner pause is sticky:
only the owner's Resume clears it; no health check or provider webhook resumes it (those only undo their own
pauses, marked differently).
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import SendingAccount

OWNER_PAUSE_KEY = "paused_by_owner"  # in SendingAccount.health: {"at", "by", "reason"}
NOT_PAUSABLE = ("banned", "retired")


class ControlRefused(ValueError):
    pass


def owner_paused(account: SendingAccount) -> bool:
    return account.status == "paused" and bool((account.health or {}).get(OWNER_PAUSE_KEY))


def pause_by_owner(
    session: Session, account: SendingAccount, *, user_id: str, clock: Clock, reason: str = ""
) -> None:
    if account.status in NOT_PAUSABLE:
        raise ControlRefused(f"This account is {account.status}; it can't be paused.")
    if owner_paused(account):
        return
    previous = account.status
    account.status = "paused"
    account.health = {
        **(account.health or {}),
        OWNER_PAUSE_KEY: {
            "at": clock.now().isoformat(timespec="seconds"),
            "by": user_id,
            "reason": reason.strip()[:200],
            "was": previous,
        },
    }
    record_event(
        session,
        entity_type="sending_account",
        entity_id=account.id,
        type="sending_account.paused",
        actor_type="user",
        actor_id=user_id,
        payload={"from": previous, "reason": reason.strip()[:200] or "paused by the owner", "by_owner": True},
        clock=clock,
    )


def resume_by_owner(session: Session, account: SendingAccount, *, user_id: str, clock: Clock) -> None:
    """The owner resumes a paused account: one they paused, or one Paralax paused after a platform warning
    (after checking the account on the platform itself)."""
    if account.status != "paused":
        raise ControlRefused("This account isn't paused.")
    h = dict(account.health or {})
    was = (h.pop(OWNER_PAUSE_KEY, None) or {}).get("was") or "active"
    account.health = h
    # back to what it was, but never straight back into a state that needs a human (e.g. a restriction rest)
    account.status = was if was in ("active", "warming") else "active"
    if account.channel == "linkedin" and not h.get("linkedin_warmup_from"):
        # an account connected before the warm-up existed starts it on its first resume (2 Dec 2026)
        h["linkedin_warmup_from"] = clock.now().isoformat(timespec="seconds")
        account.health = h
    record_event(
        session,
        entity_type="sending_account",
        entity_id=account.id,
        type="sending_account.resumed",
        actor_type="user",
        actor_id=user_id,
        payload={"to": account.status, "by_owner": True},
        clock=clock,
    )


MAX_LINKEDIN_DAILY_ACTIONS = 50  # 25 requests (the locked daily invite cap) + a profile read before each


def mark_linkedin_warmed_up(
    session: Session, account: SendingAccount, *, user_id: str, daily_actions: int, clock: Clock
) -> None:
    """The owner says this LinkedIn account is not new (owner, 12 Dec 2026): skip the warm-up and set its
    daily budget (messages, requests and profile reads together). The invite caps (25 a day, 80 in 7 days, 150
    waiting), the 50 reads a day, the pacing and the pause-on-warning rule all still apply."""
    from paralax.orchestrator.linkedin_budget import WARMUP_WAIVED_KEY

    if account.channel != "linkedin":
        raise ControlRefused("Only a LinkedIn account has a warm-up to skip.")
    if account.status in NOT_PAUSABLE:
        raise ControlRefused(f"This account is {account.status}.")
    if not 1 <= daily_actions <= MAX_LINKEDIN_DAILY_ACTIONS:
        raise ControlRefused(f"Daily actions must be 1 to {MAX_LINKEDIN_DAILY_ACTIONS}.")
    before = int(account.current_daily_volume or 0)
    account.current_daily_volume = daily_actions
    account.health = {
        **(account.health or {}),
        WARMUP_WAIVED_KEY: {
            "at": clock.now().isoformat(timespec="seconds"),
            "by": user_id,
            "reason": "the owner says the account is already warmed up",
        },
    }
    record_event(
        session,
        entity_type="sending_account",
        entity_id=account.id,
        type="sending_account.warmup_waived",
        actor_type="user",
        actor_id=user_id,
        payload={"daily_actions_from": before, "daily_actions_to": daily_actions},
        clock=clock,
    )


def pause_for_platform_problem(
    session: Session, account: SendingAccount, *, reason: str, clock: Clock, actor_id: str
) -> None:
    """The platform warned, limited or refused the account (e.g. LinkedIn 401/403/422/429 through Unipile):
    pause it at once and alert the owner. A human resumes it (owner, 2 Dec 2026: the LinkedIn account is
    permanent; one warning stops everything on it)."""
    from paralax.alerts.service import raise_alert

    if account.status in ("paused", "banned", "suspended", "retired"):
        return
    previous = account.status
    account.status = "paused"
    record_event(
        session,
        entity_type="sending_account",
        entity_id=account.id,
        type="sending_account.paused",
        actor_type="system",
        actor_id=actor_id,
        payload={"from": previous, "reason": reason[:300], "platform_problem": True},
        clock=clock,
    )
    raise_alert(
        session,
        severity="critical",
        kind="sending_paused",
        dedupe_key=f"sending_paused:{account.id}",
        subject=f"Paused: {account.channel} {account.address}",
        message=f"The platform refused or limited the account, so Paralax stopped using it: {reason[:300]}",
        clock=clock,
    )
