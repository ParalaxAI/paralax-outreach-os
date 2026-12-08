"""Accounts → "Connect LinkedIn" (owner, 30 Nov 2026): register the Sales Navigator account the owner linked
in Unipile, from the dashboard (before this it was ``paralax add-chat-account`` on the server).

1. The LinkedIn account is linked in Unipile's own dashboard (the password never reaches Paralax).
2. This page lists the LinkedIn accounts in the Unipile workspace (with ``UNIPILE_API_KEY``) that Paralax
   doesn't have yet; the admin picks one and says whose it is.
3. A ``SendingAccount`` (channel linkedin, provider unipile, roles send+read, 60 actions a day: messages,
   invitations and InMails PLUS profile reads, reads capped at 50; CO-057) is stored in the LinkedIn pool.
   The chat poller records every chat already on the account as foreign before reading anything (never
   adopted), as for WhatsApp.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import AccountPool, SendingAccount

LINKEDIN_POOL = "LinkedIn pool"
LINKEDIN_DAILY = 60  # same as `paralax add-chat-account` (cli.CHAT_DEFAULT_DAILY["linkedin"])
ROLES = {"send_read": ["send", "read"], "read": ["read"]}


@dataclass(frozen=True)
class UnipileAccount:
    ref: str  # Unipile account id (v2: acc_...)
    name: str  # the name Unipile shows (the LinkedIn user's name)
    status: str  # running / disconnected / ... (v2) or OK / CREDENTIALS / ... (v1)
    handle: str  # public identifier when Unipile says it, else ""

    @property
    def healthy(self) -> bool:
        return self.status.lower() in ("running", "ok")


def _is_linkedin(acc: dict[str, Any]) -> bool:
    return str(acc.get("provider") or acc.get("type") or "").lower() == "linkedin"


def _status(acc: dict[str, Any]) -> str:
    if acc.get("status"):
        return str(acc["status"])
    sources = acc.get("sources") or []
    return str((sources[0] or {}).get("status") or "") if sources else ""


def _handle(acc: dict[str, Any]) -> str:
    paths = (
        ("public_identifier",),
        ("metadata", "public_identifier"),
        ("connection_params", "im", "publicIdentifier"),
    )
    for path in paths:
        v: Any = acc
        for k in path:
            v = v.get(k) if isinstance(v, dict) else None
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def unipile_linkedin_accounts(client: Any) -> list[UnipileAccount]:
    """The LinkedIn accounts in the Unipile workspace (v1 or v2 client)."""
    out = []
    for acc in client.list_accounts() or []:
        if not isinstance(acc, dict) or not _is_linkedin(acc) or not acc.get("id"):
            continue
        out.append(
            UnipileAccount(
                ref=str(acc["id"]), name=str(acc.get("name") or ""), status=_status(acc), handle=_handle(acc)
            )
        )
    return out


def not_yet_connected(session: Session, accounts: list[UnipileAccount]) -> list[UnipileAccount]:
    known = set(
        session.scalars(
            select(SendingAccount.provider_account_ref).where(SendingAccount.channel == "linkedin")
        )
    )
    return [a for a in accounts if a.ref not in known]


def clean_handle(raw: str) -> str:
    """A LinkedIn profile link or handle -> the handle (``linkedin.com/in/<handle>``)."""
    from paralax.adapters.impl.unipile import profile_identifier

    return profile_identifier((raw or "").strip()).strip().strip("/")


class ConnectRefused(ValueError):
    """Shown to the admin in plain words."""


def register_linkedin_account(
    session: Session,
    *,
    ref: str,
    handle: str,
    name: str,
    role: str,
    clock: Clock,
    user_id: str,
    available: list[UnipileAccount],
) -> SendingAccount:
    """Store the picked Unipile LinkedIn account as a Paralax sending account. ``available`` is what Unipile
    listed just now: only an account Unipile actually has (and Paralax doesn't) can be added."""
    from paralax.orchestrator.account_health import PoolPausedForReview, ensure_pool_accepts_accounts

    picked = next((a for a in available if a.ref == ref), None)
    if picked is None:
        raise ConnectRefused("Pick one of the LinkedIn accounts listed from Unipile.")
    name = " ".join((name or "").split())
    if len(name) < 2:
        raise ConnectRefused("Say whose LinkedIn account this is, e.g. the founder's name.")
    handle = clean_handle(handle) or picked.handle
    if not handle:
        raise ConnectRefused("Enter the LinkedIn profile link, e.g. linkedin.com/in/your-name.")
    if role not in ROLES:
        raise ConnectRefused("Choose what the account is for.")
    clash = session.scalars(
        select(SendingAccount).where(
            SendingAccount.channel == "linkedin",
            (SendingAccount.provider_account_ref == ref) | (SendingAccount.address == handle),
        )
    ).first()
    if clash is not None:
        listed = {a.ref for a in available}
        if clash.address == handle and clash.provider_account_ref not in listed:
            return _relink(session, clash, ref=ref, clock=clock, user_id=user_id)
        raise ConnectRefused("This LinkedIn account is already connected.")
    pool = session.scalars(
        select(AccountPool).where(AccountPool.name == LINKEDIN_POOL, AccountPool.channel == "linkedin")
    ).first()
    if pool is None:
        pool = AccountPool(channel="linkedin", name=LINKEDIN_POOL)
        session.add(pool)
        session.flush()
    if "send" in ROLES[role]:
        try:
            ensure_pool_accepts_accounts(session, pool.id)  # locked: a complaint spike never gets accounts
        except PoolPausedForReview as exc:
            raise ConnectRefused(
                "The LinkedIn pool is paused for review after a complaint spike; no account can be added."
            ) from exc
    account = SendingAccount(
        pool_id=pool.id,
        channel="linkedin",
        provider="unipile",
        address=handle,
        display_name=name,
        provider_account_ref=ref,
        config={"roles": list(ROLES[role])},
        # the warm-up starts now: 10 actions a day in week 1, 20, then 35, full volume from day 21
        health={"linkedin_warmup_from": clock.now().isoformat(timespec="seconds")},
        status="active",
        timezone="Asia/Dubai",
        default_daily_volume=LINKEDIN_DAILY,
        current_daily_volume=LINKEDIN_DAILY,
    )
    session.add(account)
    session.flush()
    record_event(
        session,
        entity_type="sending_account",
        entity_id=account.id,
        type="account.connected",
        actor_type="user",
        actor_id=user_id,
        payload={"channel": "linkedin", "provider": "unipile", "roles": list(ROLES[role])},
        clock=clock,
    )
    return account


def _relink(
    session: Session, account: SendingAccount, *, ref: str, clock: Clock, user_id: str
) -> SendingAccount:
    """Owner, 8 Dec 2026 (Unipile bought on a different account): the same LinkedIn profile, linked again in a
    new Unipile workspace, keeps its Paralax account (warm-up, counters, status, history) under the new id.
    Only when Unipile no longer lists the old id. The chats on the new link get new ids, so the first-connect
    snapshot runs again: everything already there is recorded as not ours before anything is read."""
    old = account.provider_account_ref
    account.provider_account_ref = ref
    account.health = {k: v for k, v in (account.health or {}).items() if k != "foreign_snapshot_at"}
    session.flush()
    record_event(
        session,
        entity_type="sending_account",
        entity_id=account.id,
        type="account.relinked",
        actor_type="user",
        actor_id=user_id,
        payload={"channel": "linkedin", "provider": "unipile", "old_ref": old, "new_ref": ref},
        clock=clock,
    )
    return account
