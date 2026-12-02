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
    if not owner_paused(account):
        raise ControlRefused("Only an account you paused yourself can be resumed here.")
    h = dict(account.health or {})
    was = (h.pop(OWNER_PAUSE_KEY, None) or {}).get("was") or "active"
    account.health = h
    # back to what it was, but never straight back into a state that needs a human (e.g. a restriction rest)
    account.status = was if was in ("active", "warming") else "active"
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
