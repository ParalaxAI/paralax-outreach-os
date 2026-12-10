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

from collections.abc import Callable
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
    provider_id: str = ""  # the LinkedIn member id (ACoAA...) when Unipile says it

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


def _provider_id(acc: dict[str, Any]) -> str:
    paths = (
        ("connection_params", "im", "id"),
        ("connection_params", "im", "provider_id"),
        ("provider_id",),
        ("metadata", "provider_id"),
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
                ref=str(acc["id"]),
                name=str(acc.get("name") or ""),
                status=_status(acc),
                handle=_handle(acc),
                provider_id=_provider_id(acc),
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
    old_ref_unreachable: Callable[[str], bool] | None = None,
) -> SendingAccount:
    """Store the picked Unipile LinkedIn account as a Paralax sending account. ``available`` is what Unipile
    listed just now: only an account Unipile actually has (and Paralax doesn't) can be added.

    Owner, 10 Dec 2026 (D3): the same LinkedIn profile (same handle or same LinkedIn member id) is never added
    twice. When Paralax already has it under an old Unipile id that no longer works (Unipile doesn't list it,
    or ``old_ref_unreachable`` says Unipile refuses it: 401/403/404), the old account is kept (history,
    warm-up start, counters, chats) and moved to the new id."""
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
    clash = same_profile(session, ref=ref, handle=handle, provider_id=picked.provider_id)
    if clash is not None:
        listed = {a.ref for a in available}
        old_ref = clash.provider_account_ref or ""
        if old_ref != ref and (
            old_ref not in listed or (old_ref_unreachable is not None and old_ref_unreachable(old_ref))
        ):
            return _relink(session, clash, ref=ref, clock=clock, user_id=user_id, picked=picked)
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
        config={"roles": list(ROLES[role])}
        | ({"linkedin_provider_id": picked.provider_id} if picked.provider_id else {}),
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


def same_profile(
    session: Session, *, ref: str = "", handle: str = "", provider_id: str = "", exclude_id: str = ""
) -> SendingAccount | None:
    """A LinkedIn account Paralax already has for this Unipile id, handle or LinkedIn member id."""
    for acc in session.scalars(
        select(SendingAccount).where(SendingAccount.channel == "linkedin").order_by(SendingAccount.created_at)
    ):
        if acc.id == exclude_id or acc.status == "retired":
            continue
        pid = str((acc.config or {}).get("linkedin_provider_id") or "")
        if (
            (ref and acc.provider_account_ref == ref)
            or (handle and acc.address.casefold() == handle.casefold())
            or (provider_id and pid == provider_id)
        ):
            return acc
    return None


def unreachable_probe(client: Any) -> Callable[[str], bool]:
    """True when Unipile refuses the old id for an account reason (401/403, or the account is gone: 404)."""
    from paralax.orchestrator.errors import ChannelProblem

    def probe(old_ref: str) -> bool:
        if not old_ref or not callable(getattr(client, "get_account", None)):
            return False
        try:
            client.get_account(old_ref)
        except ChannelProblem:
            return True
        except Exception:  # noqa: BLE001 - unknown: don't move anything
            return False
        return False

    return probe


def resolve_stale_alerts(session: Session, account: SendingAccount, *, old_ref: str, clock: Clock) -> int:
    """The old Unipile id's "disconnected" / "sending paused" alerts no longer apply."""
    from paralax.alerts.service import resolve_open

    keys = {f"sending_paused:{account.id}", f"account:{account.id}:status", f"account:{account.id}:check"}
    if old_ref:
        keys.add(f"sending_paused:{old_ref}")
    return sum(resolve_open(session, k, clock=clock) for k in sorted(keys))


def _relink(
    session: Session,
    account: SendingAccount,
    *,
    ref: str,
    clock: Clock,
    user_id: str,
    picked: UnipileAccount | None = None,
) -> SendingAccount:
    """Owner, 8 Dec 2026 (Unipile bought on a different account): the same LinkedIn profile, linked again in a
    new Unipile workspace, keeps its Paralax account (warm-up, counters, status, history) under the new id.
    Only when Unipile no longer lists the old id, or (owner, 10 Dec 2026, D3) refuses it (401/403/404). The
    chats on the new link get new ids, so the first-connect snapshot runs again: everything already there is
    recorded as not ours before anything is read. Stale alerts about the old id are resolved, and an account
    Paralax paused because the old link broke is active again (a pause by the owner stays)."""
    old = account.provider_account_ref
    account.provider_account_ref = ref
    health = {k: v for k, v in (account.health or {}).items() if k != "foreign_snapshot_at"}
    reactivated = False
    owner_paused = bool(health.get("paused_by_owner"))
    if account.status == "paused" and not owner_paused and (picked is None or picked.healthy):
        account.status = "active"
        health.pop("reason", None)
        reactivated = True
    account.health = health
    if picked is not None and picked.provider_id:
        account.config = {**(account.config or {}), "linkedin_provider_id": picked.provider_id}
    session.flush()
    resolved = resolve_stale_alerts(session, account, old_ref=old, clock=clock)
    record_event(
        session,
        entity_type="sending_account",
        entity_id=account.id,
        type="account.relinked",
        actor_type="user",
        actor_id=user_id,
        payload={
            "channel": "linkedin",
            "provider": "unipile",
            "old_ref": old,
            "new_ref": ref,
            "reactivated": reactivated,
            "alerts_resolved": resolved,
        },
        clock=clock,
    )
    return account


class MergeRefused(ValueError):
    """Shown to the admin in plain words."""


def merge_candidates(session: Session, account: SendingAccount) -> list[SendingAccount]:
    """Other LinkedIn accounts this one could be merged into (not retired)."""
    return [
        a
        for a in session.scalars(
            select(SendingAccount)
            .where(SendingAccount.channel == "linkedin", SendingAccount.id != account.id)
            .order_by(SendingAccount.created_at)
        )
        if a.status != "retired"
    ]


def merge_accounts(
    session: Session, *, keep: SendingAccount, drop: SendingAccount, clock: Clock, user_id: str
) -> dict[str, int]:
    """Owner, 10 Dec 2026 (D3): the same LinkedIn profile ended up as two accounts.

    Everything on ``drop`` (the newer row) moves to ``keep`` (the older row): messages, chats, profile reads,
    accepted connections and the send-only campaigns that use it. ``keep`` takes ``drop``'s Unipile id (the
    one that works), handle, state and LinkedIn limits, and keeps its OWN warm-up start date, so the caps
    count both rows' history. ``drop`` is retired (kept, never deleted). Alerts about ``keep``'s old id are
    resolved. Returns counts of what moved."""
    from sqlalchemy import update

    from paralax.db.models import AccountAction, Campaign, ContactPoint, Message, Thread, WhatsAppNumberCheck
    from paralax.domain.send_only import SETTINGS_KEY

    if keep.id == drop.id:
        raise MergeRefused("Pick a different account to merge into.")
    if keep.channel != "linkedin" or drop.channel != "linkedin":
        raise MergeRefused("Only LinkedIn accounts can be merged.")
    if "retired" in (keep.status, drop.status):
        raise MergeRefused("A retired account can't be merged.")
    moved: dict[str, int] = {}
    for model in (Message, Thread, AccountAction, WhatsAppNumberCheck):
        res = session.execute(
            update(model).where(model.sending_account_id == drop.id).values(sending_account_id=keep.id)
        )
        moved[model.__tablename__] = int(getattr(res, "rowcount", 0) or 0)
    res = session.execute(
        update(ContactPoint)
        .where(ContactPoint.linkedin_connected_account_id == drop.id)
        .values(linkedin_connected_account_id=keep.id)
    )
    moved["accepted_connections"] = int(getattr(res, "rowcount", 0) or 0)
    n_campaigns = 0
    for c in session.scalars(select(Campaign)):
        so_settings = (c.options or {}).get(SETTINGS_KEY)
        if isinstance(so_settings, dict) and so_settings.get("account_id") == drop.id:
            c.options = {**(c.options or {}), SETTINGS_KEY: {**so_settings, "account_id": keep.id}}
            n_campaigns += 1
    moved["send_only_campaigns"] = n_campaigns

    old_ref, old_address = keep.provider_account_ref, keep.address
    new_ref, new_address = drop.provider_account_ref, drop.address
    drop_status, drop_health = drop.status, dict(drop.health or {})
    drop.address = f"{drop.address}#merged-{drop.id[:8]}"[:254]
    drop.provider_account_ref = ""
    drop.status = "retired"
    stamp = clock.now().isoformat(timespec="seconds")
    drop.health = {**drop_health, "merged_into": keep.id, "merged_at": stamp}
    session.flush()

    keep.provider_account_ref = new_ref or old_ref
    if new_address and new_address.casefold() != old_address.casefold():
        keep.address = new_address
    if not (keep.display_name or "").strip():
        keep.display_name = drop.display_name
    health = dict(keep.health or {})  # keep's own warm-up start date stays
    if drop_health.get("foreign_snapshot_at"):
        health["foreign_snapshot_at"] = drop_health["foreign_snapshot_at"]
    else:
        health.pop("foreign_snapshot_at", None)
    if not health.get("paused_by_owner"):
        keep.status = drop_status
        if drop_status != "paused":
            health.pop("reason", None)
    keep.health = health
    if drop.subscription_status:
        keep.subscription_status = drop.subscription_status
    if drop.platform_limit:
        keep.platform_limit = drop.platform_limit
    pid = (drop.config or {}).get("linkedin_provider_id")
    if pid:
        keep.config = {**(keep.config or {}), "linkedin_provider_id": pid}
    session.flush()
    moved["alerts_resolved"] = resolve_stale_alerts(session, keep, old_ref=old_ref, clock=clock)
    payload = {"kept": keep.id, "retired": drop.id, "old_ref": old_ref, "new_ref": new_ref, "moved": moved}
    for acc in (keep, drop):
        record_event(
            session,
            entity_type="sending_account",
            entity_id=acc.id,
            type="account.merged",
            actor_type="user",
            actor_id=user_id,
            payload=payload,
            clock=clock,
        )
    return moved
