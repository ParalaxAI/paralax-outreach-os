"""Accounts: the sending accounts and pools on email, WhatsApp and LinkedIn. Read-only.

Shows, in plain words, each account's state, how much of today's limit it has used and its health. For
LinkedIn the one daily budget covers sends AND profile reads (owner decision 2026-11-09), with the separate
50-reads-a-day cap shown alongside.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.db.models import AccountPool, SendingAccount, SendingDomain, User
from paralax.orchestrator import linkedin_budget as lb
from paralax.orchestrator.pools import sent_today
from paralax.web.auth import require_admin, require_user
from paralax.web.deps import get_db
from paralax.web.render import flash, redirect, render

router = APIRouter()

CHANNEL_NAMES = {"email": "Email", "whatsapp": "WhatsApp", "linkedin": "LinkedIn"}
CHANNEL_ORDER = {"email": 0, "whatsapp": 1, "linkedin": 2}
STATUS_WORDS = {
    "active": ("Active", "ok"),
    "warming": ("Warming up", "warn"),
    "resting": ("Resting", "warn"),
    "paused": ("Paused", "warn"),
    "suspended": ("Suspended by the provider", "crit"),
    "banned": ("Banned", "crit"),
    "retired": ("Retired", "muted"),
    "connecting": ("Connecting (QR code not scanned yet)", "warn"),
}
# health keys we can put in plain words; anything else stays behind "Details"
HEALTH_WORDS = {
    "bounces": lambda v: f"{v} bounced email{'s' if v != 1 else ''} in total",
    "inbox_poll_failures": lambda v: (
        f"Replies could not be read ({v} tr{'ies' if v != 1 else 'y'} in a row): check the password setting "
        "and run Test sign-in"
    ),
    "complaints": lambda v: f"{v} spam complaint{'s' if v != 1 else ''}",
    "foreign_snapshot_count": lambda v: f"{v} existing chat{'s' if v != 1 else ''} left alone (not ours)",
}


@dataclass
class AccountRow:
    account: SendingAccount
    channel_name: str
    state: str
    state_tone: str
    state_until: datetime | None
    state_note: str
    used: int
    limit: int
    usage_label: str
    reads: int | None = None
    read_cap: int | None = None
    roles_label: str = ""
    warmup: Any = None  # orchestrator.warmup.WarmupStage for WhatsApp sending numbers
    inmail: dict[str, Any] | None = None
    warming_up: bool = False  # LinkedIn: still inside its warm-up weeks (the owner may skip it)
    domain: SendingDomain | None = None
    pool: AccountPool | None = None
    notes: list[str] = field(default_factory=list)
    other_health: dict[str, Any] = field(default_factory=dict)


def _state(acc: SendingAccount, now: datetime) -> tuple[str, str, datetime | None, str]:
    """(words, tone, until, note). A rest date in the future wins over the stored status."""
    health = acc.health or {}
    reason = str(health.get("reason") or health.get("ban_reason") or "").strip()
    if acc.rested_until is not None and acc.rested_until > now and acc.status not in ("banned", "retired"):
        return "Resting until", "warn", acc.rested_until, reason
    words, tone = STATUS_WORDS.get(acc.status, (str(acc.status).replace("_", " ").capitalize(), "muted"))
    if acc.subscription_status and acc.subscription_status != "active" and acc.status == "active":
        return "Subscription not active", "crit", None, ""
    return words, tone, None, reason if acc.status in ("banned", "suspended", "paused") else ""


def _health_notes(health: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    notes: list[str] = []
    other: dict[str, Any] = {}
    for key, val in (health or {}).items():
        if key in ("reason", "ban_reason", "inbox_poll_error", "inbox_poll_failed_at"):
            continue
        if key in ("notes", "warnings", "issues"):
            items = val if isinstance(val, list) else [val]
            notes.extend(str(x) for x in items if x)
        elif key in HEALTH_WORDS and isinstance(val, int):
            if val:
                notes.append(HEALTH_WORDS[key](val))
        else:
            other[key] = val
    return notes, other


def _bounce_note(db: Session, acc: SendingAccount, now: datetime) -> str:
    """The bounce rate the account's health rules act on (CO-030: throttle at 2%, pause at 5%), over the
    same window. Empty when nothing was sent in it."""
    from datetime import timedelta

    from sqlalchemy import func, select

    from paralax.db.models import Message
    from paralax.orchestrator.account_health import _sent_count, setting

    days = int(setting("measurement.bounce_window_days"))
    since = now - timedelta(days=days)
    sent = _sent_count(db, acc.id, since)
    bounced = int(
        db.scalar(
            select(func.count(Message.id)).where(
                Message.sending_account_id == acc.id,
                Message.direction == "out",
                Message.status == "bounced",
                Message.sent_at >= since,
            )
        )
        or 0
    )
    if not (sent or bounced):
        return ""
    slow, pause = float(setting("email.throttle.bounce_rate")), float(setting("email.pause.bounce_rate"))
    rate = f" ({bounced / sent:.1%}; slows at {slow:.0%}, pauses at {pause:.0%})" if sent else ""
    return f"Last {days} days: {bounced} bounced, {sent} sent{rate}"


def _row(db: Session, acc: SendingAccount, now: datetime) -> AccountRow:
    state, tone, until, note = _state(acc, now)
    notes, other = _health_notes(acc.health or {})
    limit = int(acc.current_daily_volume or 0)
    row = AccountRow(
        account=acc,
        channel_name=CHANNEL_NAMES.get(acc.channel, acc.channel.capitalize()),
        state=state,
        state_tone=tone,
        state_until=until,
        state_note=note,
        used=0,
        limit=limit,
        usage_label="sent today",
        notes=notes,
        other_health=other,
        pool=db.get(AccountPool, acc.pool_id),
    )
    if acc.channel == "linkedin":
        row.used = lb.activity_today(db, acc, now)
        row.usage_label = "messages and profile reads today"
        row.limit = lb.daily_cap(acc, now)
        row.warming_up = lb.in_warmup(acc, now)
        if row.limit < int(acc.current_daily_volume or 0):
            row.notes = [
                f"Warming up: at most {row.limit} actions a day for now, rising to "
                f"{int(acc.current_daily_volume or 0)} after three weeks",
                *row.notes,
            ]
        row.reads = lb.reads_today(db, acc, now)
        row.read_cap = lb.PROFILE_READ_DAILY_CAP
        roles = lb.account_roles(acc)
        row.roles_label = (
            "Sends and reads"
            if {"send", "read"} <= roles
            else "Reads only"
            if "read" in roles
            else "Sends only"
        )
        row.inmail = lb.inmail_credits(acc)
    else:
        row.used = sent_today(db, acc, now)
        if acc.channel == "email":
            rate = _bounce_note(db, acc, now)
            if rate:
                row.notes.insert(0, rate)
        if acc.channel == "whatsapp":
            roles = (acc.config or {}).get("roles")
            if isinstance(roles, list | tuple) and roles and "send" not in roles:
                row.roles_label = "Only checks numbers"
                row.usage_label = "sent today (never sends)"
            else:
                from paralax.orchestrator.warmup import warmup_stage

                row.warmup = warmup_stage(db, acc, now)
    if acc.domain_id:
        row.domain = db.get(SendingDomain, acc.domain_id)
    return row


def accounts_overview(db: Session, now: datetime) -> dict[str, Any]:
    accounts = db.scalars(select(SendingAccount)).all()
    rows = sorted(
        (_row(db, a, now) for a in accounts),
        key=lambda r: (CHANNEL_ORDER.get(r.account.channel, 9), r.account.address),
    )
    counts: dict[str, int] = {
        pool_id: int(n)
        for pool_id, n in db.execute(
            select(SendingAccount.pool_id, func.count(SendingAccount.id)).group_by(SendingAccount.pool_id)
        )
    }
    pools = sorted(
        db.scalars(select(AccountPool)).all(), key=lambda p: (CHANNEL_ORDER.get(p.channel, 9), p.name)
    )
    return {
        "read_cap": lb.PROFILE_READ_DAILY_CAP,
        "rows": rows,
        "pools": [
            (p, CHANNEL_NAMES.get(p.channel, p.channel.capitalize()), counts.get(p.id, 0)) for p in pools
        ],
    }


@router.get("/accounts")
async def accounts_page(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    return render(request, db, "accounts.html", _accounts_ctx(request, db))


def _accounts_ctx(request: Request, db: Session, **extra: Any) -> dict[str, Any]:
    from paralax.services.email_inboxes import PRESETS, inbox_rows

    now = request.app.state.clock.now()
    return {
        **accounts_overview(db, now),
        "email_domains": _email_domains(db),
        "email_inboxes": inbox_rows(db, now),
        "inbox_presets": PRESETS,
        "inbox_values": {},
        "inbox_errors": {},
        **extra,
    }


@router.post("/accounts/email-inboxes")
async def email_inbox_add(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """Connect an email inbox Paralax sends from (the password stays in the server's .env, by name only)."""
    from paralax.orchestrator.account_health import PoolPausedForReview
    from paralax.services.email_auth import refresh_domains
    from paralax.services.email_inboxes import add_inbox, check_form

    clock = request.app.state.clock
    form = check_form(await request.form(), today=clock.now().date())
    if form.ok:
        try:
            acc = add_inbox(db, form, clock=clock, user_id=user.id)
        except ValueError as exc:
            form.errors["address"] = str(exc).capitalize() + "."
        except PoolPausedForReview:
            form.errors["address"] = "The email pool is paused for review after complaints: no new inbox."
    if not form.ok:
        ctx = _accounts_ctx(request, db, inbox_values=form.values, inbox_errors=form.errors, inbox_open=True)
        return render(request, db, "accounts.html", ctx, status_code=422)
    refresh_domains(db, clock=clock, domain_ids=[acc.domain_id] if acc.domain_id else None)
    db.commit()
    flash(
        request,
        f"{acc.address} connected. It sends nothing before {form.values['cold_sends_from']:%d %b %Y}; after "
        f"that each campaign's \"Emails a week\" decides, at most {acc.current_daily_volume} a day.",
        "info",
    )
    for warning in form.warnings:  # danger lines save anyway (owner, 12 Dec 2026)
        flash(request, warning, "warning")
    return redirect("/accounts#email-inboxes")


@router.post("/accounts/email-inboxes/test")
async def email_inbox_test(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """Sign in to the inbox's SMTP and IMAP servers and sign out: proves the password works. Sends nothing."""
    from paralax.services.email_inboxes import try_sign_in

    address = str((await request.form()).get("address") or "").strip().lower()
    acc = db.scalars(
        select(SendingAccount).where(SendingAccount.channel == "email", SendingAccount.address == address)
    ).first()
    if acc is None:
        raise HTTPException(status_code=404, detail="Inbox not found.")
    res = try_sign_in(acc)
    h = dict(acc.health or {})
    h["sign_in"] = {"smtp": res.smtp, "imap": res.imap, "at": request.app.state.clock.now().isoformat()}
    acc.health = h
    db.commit()
    if res.ok:
        flash(request, f"{acc.address}: signed in to sending and reading. Nothing was sent.", "info")
    else:
        problem = res.smtp if res.smtp != "ok" else res.imap
        flash(request, f"{acc.address}: {problem}", "error")
    return redirect("/accounts#email-inboxes")


def _email_domains(db: Session) -> list[dict]:
    """Each sending domain with its SPF/DKIM/DMARC result in plain words (``services.email_auth``)."""
    from paralax.services.email_auth import problem_words

    out = []
    for d in db.scalars(select(SendingDomain).order_by(SendingDomain.domain)):
        info = dict((d.reputation or {}).get("dns_auth") or {})
        out.append(
            {
                "domain": d,
                "problems": [problem_words(c) for c in info.get("problems") or []],
                "checked_at": info.get("checked_at") or "",
                "found_selector": info.get("dkim_selector") or "",
                "policy": info.get("dmarc_policy") or "",
                "error": info.get("last_error") or "",
            }
        )
    return out


@router.post("/accounts/email-domains/check")
async def email_domains_check(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """Look up SPF, DKIM and DMARC for every sending domain now (the scheduler also does it daily)."""
    from paralax.services.email_auth import refresh_domains

    res = refresh_domains(db, clock=request.app.state.clock)
    db.commit()
    if res["dns_unavailable"]:
        flash(request, "DNS could not be reached for: " + ", ".join(res["dns_unavailable"]) + ".", "error")
    elif res["failing"]:
        flash(request, "Not ready to send email: " + ", ".join(res["failing"]) + ". See below.", "error")
    else:
        flash(request, f"Checked {res['checked']} domain(s): SPF, DKIM and DMARC all set up.", "info")
    return redirect("/accounts#email-domains")


@router.post("/accounts/email-domains/selector")
async def email_domain_selector(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """Set the DKIM selector the domain's mail provider signs with, then re-check that domain."""
    import re

    from paralax.services.email_auth import refresh_domains

    form = await request.form()
    name = str(form.get("domain") or "").strip().lower()
    dom = db.scalars(select(SendingDomain).where(SendingDomain.domain == name)).first() if name else None
    if dom is None:
        raise HTTPException(status_code=404, detail="Domain not found.")
    selector = str(form.get("selector") or "").strip().lower()
    if selector and not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,62}", selector):
        flash(request, "A DKIM selector is letters, numbers, dots, dashes or underscores.", "error")
        return redirect("/accounts#email-domains")
    dom.dkim_selector = selector
    refresh_domains(db, clock=request.app.state.clock, domain_ids=[dom.id])
    db.commit()
    flash(request, f"DKIM selector for {dom.domain} saved and checked.", "info")
    return redirect("/accounts#email-domains")



def _account_from_form(db: Session, form: Any) -> SendingAccount:
    channel = str(form.get("channel") or "").strip().lower()
    address = str(form.get("address") or "").strip()
    acc = db.scalars(
        select(SendingAccount).where(SendingAccount.channel == channel, SendingAccount.address == address)
    ).first()
    if acc is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    return acc


# ------------------------------------------------------------------ merge two LinkedIn rows (D3)


def _linkedin_account(db: Session, account_id: str) -> SendingAccount:
    acc = db.get(SendingAccount, account_id)
    if acc is None or acc.channel != "linkedin":
        raise HTTPException(status_code=404, detail="LinkedIn account not found.")
    return acc


@router.get("/accounts/merge")
async def account_merge_by_address(
    request: Request,
    address: str = "",
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """The Accounts list links here by LinkedIn handle (ids stay behind Details on that page)."""
    acc = db.scalars(
        select(SendingAccount).where(
            SendingAccount.channel == "linkedin",
            SendingAccount.address == address.strip(),
            SendingAccount.status != "retired",
        )
    ).first()
    if acc is None:
        raise HTTPException(status_code=404, detail="LinkedIn account not found.")
    return redirect(f"/accounts/{acc.id}/merge")


@router.get("/accounts/{account_id}/merge")
async def account_merge_form(
    account_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """Owner, 10 Dec 2026 (D3): one LinkedIn profile showing as two accounts. Pick the row to keep; the page
    asks to confirm before anything moves."""
    from paralax.services.linkedin_connect import merge_candidates

    acc = _linkedin_account(db, account_id)
    if acc.status == "retired":
        flash(request, "This account is retired; it can't be merged.", "error")
        return redirect("/accounts")
    return render(
        request, db, "accounts_merge.html", {"account": acc, "candidates": merge_candidates(db, acc)}
    )


@router.post("/accounts/{account_id}/merge")
async def account_merge(
    account_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    from paralax.services.linkedin_connect import MergeRefused, merge_accounts

    form = await request.form()
    drop = _linkedin_account(db, account_id)
    keep = _linkedin_account(db, str(form.get("into") or ""))
    if str(form.get("confirm") or "").strip().upper() != "MERGE":
        flash(request, "Type MERGE to confirm.", "error")
        return redirect(f"/accounts/{drop.id}/merge")
    try:
        moved = merge_accounts(db, keep=keep, drop=drop, clock=request.app.state.clock, user_id=user.id)
    except MergeRefused as exc:
        db.rollback()
        flash(request, str(exc), "error")
        return redirect(f"/accounts/{drop.id}/merge")
    db.commit()
    flash(
        request,
        f"Merged: {keep.address} now uses the working Unipile link and keeps its history and warm-up "
        f"({moved.get('messages', 0)} message(s) moved). The duplicate row is retired.",
        "info",
    )
    return redirect("/accounts")


@router.post("/accounts/pause")
async def account_pause(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """Owner pause (sticky): no sends, no reads, no inbox checks until the owner resumes it."""
    from paralax.services.account_controls import ControlRefused, pause_by_owner

    acc = _account_from_form(db, await request.form())
    try:
        pause_by_owner(db, acc, user_id=user.id, clock=request.app.state.clock, reason="paused on Accounts")
    except ControlRefused as exc:
        flash(request, str(exc), "error")
        return redirect("/accounts")
    db.commit()
    flash(request, f"{acc.address} paused: it sends nothing, reads nothing and isn't checked.", "info")
    return redirect("/accounts")


@router.post("/accounts/resume")
async def account_resume(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    from paralax.services.account_controls import ControlRefused, resume_by_owner

    acc = _account_from_form(db, await request.form())
    try:
        resume_by_owner(db, acc, user_id=user.id, clock=request.app.state.clock)
    except ControlRefused as exc:
        flash(request, str(exc), "error")
        return redirect("/accounts")
    db.commit()
    flash(request, f"{acc.address} resumed.", "info")
    return redirect("/accounts")


@router.post("/accounts/linkedin-warmed-up")
async def account_linkedin_warmed_up(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """Owner (12 Dec 2026): this LinkedIn account is already in use, so skip its warm-up."""
    from paralax.services.account_controls import ControlRefused, mark_linkedin_warmed_up

    form = await request.form()
    acc = _account_from_form(db, form)
    try:
        daily = int(str(form.get("daily_actions") or "").strip())
    except ValueError:
        flash(request, "Daily actions must be a whole number.", "error")
        return redirect("/accounts")
    try:
        mark_linkedin_warmed_up(
            db, acc, user_id=user.id, daily_actions=daily, clock=request.app.state.clock
        )
    except ControlRefused as exc:
        flash(request, str(exc), "error")
        return redirect("/accounts")
    db.commit()
    flash(request, f"{acc.address}: warm-up skipped, up to {daily} LinkedIn actions a day.", "info")
    return redirect("/accounts")
