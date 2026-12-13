"""Connecting an email inbox Paralax sends cold email from (e.g. a Google Workspace inbox from Mailpool).

An inbox is one ``SendingAccount`` (channel ``email``) on one ``SendingDomain``, in the email pool. Paralax
sends through it itself over SMTP and reads replies over IMAP; nothing else sends cold email from it.

The password never touches the database or the page: the inbox stores the NAME of an environment variable
(e.g. ``INBOX_ALI_PASSWORD``) and the value lives only in the server's ``.env`` (for Google Workspace, an app
password, which needs 2-Step Verification on the account).

New inboxes start slow and hold until warm-up is done (CO-024, CO-025):
- ``cold_sends_from`` (in ``config``): no email at all leaves the inbox before this date. Warm-up (a separate
  service, e.g. Mailpool's add-on) runs on its own meanwhile. Default: 14 days after the inbox is added.
- the inbox starts at 50 a day; how many emails actually go out is the campaign's "Emails a week" (weekly / 7,
  ``orchestrator.pools.campaign_email_room``; owner, 29 Nov 2026, which replaced the start-at-5 ramp).
- Owner, 12 Dec 2026: the inbox's emails a day are its own account setting (``services.campaign_limits``
  ``email_per_inbox_per_day``, default its daily volume). 50 is no longer a ceiling: above it the form saves
  with a warning. Full sending (the account's ``mode``) skips the warm-up date. Once any inbox on a domain
  has its own figure, the domain's cap is the sum of its inboxes' figures (:func:`domain_cap`).
"""

from __future__ import annotations

import imaplib
import os
import re
import smtplib
import ssl
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import AccountPool, SendingAccount, SendingDomain
from paralax.domain.normalize import email_domain, normalize_email

PRESETS: dict[str, dict[str, Any]] = {
    "google_workspace": {
        "label": "Google Workspace (e.g. bought from Mailpool)",
        "provider": "google_workspace",
        "host": "smtp.gmail.com",
        "port": 465,
        "security": "ssl",
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
    },
    "microsoft365": {
        "label": "Microsoft 365",
        "provider": "own_smtp",
        "host": "smtp.office365.com",
        "port": 587,
        "security": "starttls",
        "imap_host": "outlook.office365.com",
        "imap_port": 993,
    },
    "custom": {"label": "Other (enter the mail servers)", "provider": "own_smtp"},
}
INBOX_CEILING = 50  # the default inbox volume (owner, 29 Nov 2026); above it = a warning since 12 Dec 2026
# Owner, 29 Nov 2026: the inbox form no longer asks for volumes; the campaign's "Emails a week" decides.
# The CLI may still set other numbers.
DEFAULT_START = INBOX_CEILING
DEFAULT_TARGET = INBOX_CEILING
DEFAULT_WARMUP_DAYS = 14  # CO-024: 14-21 days; Mailpool warm-up set to 14 (27 Nov 2026)
POOL_NAME = "Email inboxes"
_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")
_HOST = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_ENV_NAME_HELP = "Enter the NAME of the password setting, in capitals, e.g. INBOX_ALI_PASSWORD."


def secret_is_set(secret_ref: str) -> bool:
    """Whether the password env var exists on THIS machine (never its value)."""
    return bool(secret_ref) and bool(os.environ.get(secret_ref, ""))


def cold_sends_from(account: SendingAccount) -> date | None:
    raw = (account.config or {}).get("cold_sends_from")
    try:
        return date.fromisoformat(str(raw)) if raw else None
    except ValueError:
        return None


def warming_until(account: SendingAccount, now: datetime) -> date | None:
    """The date cold email may start, while that is still in the future (in the inbox's time zone)."""
    start = cold_sends_from(account)
    if start is None:
        return None
    try:
        today = now.astimezone(ZoneInfo(account.timezone or "Asia/Dubai")).date()
    except Exception:  # noqa: BLE001 - a bad zone is caught by the health gate itself
        today = now.date()
    return start if today < start else None


@dataclass
class InboxForm:
    values: dict[str, Any] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)  # saves anyway (danger lines, owner 12 Dec 2026)

    @property
    def ok(self) -> bool:
        return not self.errors


def _int(raw: Any, default: int) -> int | None:
    s = str(raw if raw is not None else "").strip()
    if not s:
        return default
    try:
        return int(s)
    except ValueError:
        return None


def check_form(form: Mapping[str, Any], *, today: date) -> InboxForm:
    """Validate the 'Connect an email inbox' form (or the CLI's arguments)."""
    from paralax.domain.never_send import is_never_send_email

    f = InboxForm()
    v, e = f.values, f.errors
    address = normalize_email(str(form.get("address") or ""))
    v["address"] = address
    if not _EMAIL.match(address):
        e["address"] = "Enter the inbox's full email address, e.g. ali@paralax.si."
    elif is_never_send_email(address):
        e["address"] = (
            "Cold email never goes out from the company's main domain. Use an outreach domain such as "
            "paralax.si."
        )
    v["sender_name"] = " ".join(str(form.get("sender_name") or "").split())
    if len(v["sender_name"]) < 2:
        e["sender_name"] = "Enter the name people see, e.g. Aliasger Bhanpurawala."
    preset_key = str(form.get("preset") or "google_workspace")
    if preset_key not in PRESETS:
        preset_key = "google_workspace"
    v["preset"] = preset_key
    preset = PRESETS[preset_key]
    for key, default in (("host", ""), ("imap_host", "")):
        raw = str(form.get(key) or "").strip().lower() or str(preset.get(key, default))
        v[key] = raw
        if not _HOST.match(raw):
            e[key] = "Enter the mail server's host name, e.g. smtp.example.com."
    for key, default in (("port", preset.get("port", 465)), ("imap_port", preset.get("imap_port", 993))):
        n = _int(form.get(key), int(default))
        v[key] = n if n is not None else str(form.get(key))
        if n is None or not 1 <= n <= 65535:
            e[key] = "Enter a port number, e.g. 465."
    security = str(form.get("security") or preset.get("security") or "ssl").lower()
    v["security"] = security
    if security not in ("ssl", "starttls"):
        e["security"] = "Choose SSL or STARTTLS."
    secret_ref = str(form.get("secret_ref") or "").strip().upper()
    v["secret_ref"] = secret_ref
    if not _ENV_NAME.match(secret_ref):
        e["secret_ref"] = _ENV_NAME_HELP
    start = _int(form.get("start_per_day"), DEFAULT_START)
    target = _int(form.get("max_per_day"), DEFAULT_TARGET)
    v["start_per_day"], v["max_per_day"] = start, target
    if start is None or start < 1:
        e["start_per_day"] = "Start at 1 a day or more."
    if target is None or target < 1:
        e["max_per_day"] = "Enter the most per day: 1 or more."
    elif start is not None and target < start:
        e["max_per_day"] = "The most per day can't be lower than the starting number."
    from paralax.services.campaign_limits import EMAIL_PER_INBOX_DANGER

    top = max((n for n in (start, target) if n is not None), default=0)
    if top > EMAIL_PER_INBOX_DANGER:
        f.warnings.append(
            f"{top} emails a day from one inbox is above {EMAIL_PER_INBOX_DANGER}; inbox providers start "
            "sending more of it to spam. Saved anyway."
        )
    raw_from = str(form.get("cold_sends_from") or "").strip()
    try:
        v["cold_sends_from"] = (
            date.fromisoformat(raw_from) if raw_from else today + timedelta(days=DEFAULT_WARMUP_DAYS)
        )
    except ValueError:
        v["cold_sends_from"] = raw_from
        e["cold_sends_from"] = "Pick the date warm-up ends."
    return f


def platform_daily(account: SendingAccount) -> int | None:
    """The account's ``platform_limit["daily"]`` as a hard cap. For an email inbox that figure is our own
    form's "most per day" (:func:`add_inbox`), not a provider's, so it gives way once the owner sets the
    inbox's emails per inbox a day or daily actions (owner, 12 Dec 2026: no hidden ceiling). Unset: it applies
    as today. Other channels' figures come from the provider and always apply."""
    raw = (account.platform_limit or {}).get("daily")
    if not isinstance(raw, int | float) or isinstance(raw, bool):
        return None
    if account.channel == "email":
        from paralax.services.campaign_limits import account_sets

        if account_sets(account, "email_per_inbox_per_day") or account_sets(account, "daily_actions"):
            return None
    return int(raw)


def domain_cap(session: Session, domain: SendingDomain, now: datetime) -> int:
    """The domain's emails a day. Unset (no inbox on it has its own emails per inbox a day): the domain's
    current volume, as before 12 Dec 2026. Otherwise the sum of its inboxes' figures (owner, 12 Dec 2026),
    so a domain never holds an inbox below what the owner set for it."""
    from paralax.services.campaign_limits import account_limits, account_sets

    inboxes = list(
        session.scalars(
            select(SendingAccount).where(
                SendingAccount.channel == "email", SendingAccount.domain_id == domain.id
            )
        )
    )
    if not any(account_sets(a, "email_per_inbox_per_day") for a in inboxes):
        return int(domain.current_daily_volume or 0)
    return sum(account_limits(a, now).email_per_inbox_per_day for a in inboxes)


def _pool(session: Session) -> AccountPool:
    from paralax.orchestrator.account_health import ensure_pool_accepts_accounts

    pool = session.scalars(
        select(AccountPool).where(AccountPool.channel == "email", AccountPool.name != "Seed pool (local)")
    ).first()
    if pool is None:
        pool = AccountPool(channel="email", name=POOL_NAME, status="active")
        session.add(pool)
        session.flush()
    ensure_pool_accepts_accounts(session, pool.id)  # locked: a complaint spike never gets more accounts
    return pool


def add_inbox(session: Session, form: InboxForm, *, clock: Clock, user_id: str = "") -> SendingAccount:
    """Create the inbox (and its domain if new). Raises ValueError when it already exists."""
    v = form.values
    if not form.ok:
        raise ValueError("the form has errors")
    address = v["address"]
    if session.scalars(
        select(SendingAccount).where(SendingAccount.channel == "email", SendingAccount.address == address)
    ).first():
        raise ValueError(f"{address} is already connected")
    pool = _pool(session)
    name = email_domain(address)
    dom = session.scalars(select(SendingDomain).where(SendingDomain.domain == name)).first()
    if dom is None:
        dom = SendingDomain(domain=name, pool_id=pool.id, provider=PRESETS[v["preset"]]["provider"])
        session.add(dom)
        session.flush()
    acc = SendingAccount(
        pool_id=pool.id,
        domain_id=dom.id,
        channel="email",
        provider=PRESETS[v["preset"]]["provider"],
        address=address,
        display_name=v["sender_name"],
        secret_ref=v["secret_ref"],
        config={
            "host": v["host"],
            "port": v["port"],
            "security": v["security"],
            "username": address,
            "imap_host": v["imap_host"],
            "imap_port": v["imap_port"],
            "imap_security": "ssl",
            "cold_sends_from": v["cold_sends_from"].isoformat(),
            "roles": ["send"],
        },
        status="active",
        default_daily_volume=v["max_per_day"],
        current_daily_volume=v["start_per_day"],
        platform_limit={"daily": v["max_per_day"]},
        timezone="Asia/Dubai",
    )
    session.add(acc)
    session.flush()
    # the domain's daily cap grows with its inboxes (owner, 29 Nov 2026): never lower than its inboxes' sum
    inbox_sum = int(
        sum(
            a.default_daily_volume
            for a in session.scalars(
                select(SendingAccount).where(
                    SendingAccount.channel == "email", SendingAccount.domain_id == dom.id
                )
            )
        )
    )
    dom.default_daily_volume = max(int(dom.default_daily_volume or 0), inbox_sum)
    dom.current_daily_volume = max(int(dom.current_daily_volume or 0), inbox_sum)
    record_event(
        session,
        entity_type="sending_account",
        entity_id=acc.id,
        type="account.connected",
        actor_type="user",
        actor_id=user_id,
        payload={
            "channel": "email",
            "address": address,
            "domain": name,
            "start_per_day": v["start_per_day"],
            "max_per_day": v["max_per_day"],
            "cold_sends_from": v["cold_sends_from"].isoformat(),
        },
        clock=clock,
    )
    return acc


# ---- sign-in test (sends nothing) ------------------------------------------------------------------------


@dataclass
class SignInResult:
    smtp: str  # "ok" or the problem in plain words
    imap: str

    @property
    def ok(self) -> bool:
        return self.smtp == "ok" and self.imap == "ok"


SmtpFactory = Callable[[str, int, str, float], Any]
ImapFactory = Callable[[str, int, str, float], Any]


def _smtp(host: str, port: int, security: str, timeout: float) -> Any:
    ctx = ssl.create_default_context()
    if security == "ssl":
        return smtplib.SMTP_SSL(host, port, timeout=timeout, context=ctx)
    conn = smtplib.SMTP(host, port, timeout=timeout)
    conn.ehlo()
    conn.starttls(context=ctx)
    conn.ehlo()
    return conn


def _imap(host: str, port: int, security: str, timeout: float) -> Any:
    ctx = ssl.create_default_context()
    if security == "ssl":
        return imaplib.IMAP4_SSL(host, port, ssl_context=ctx, timeout=timeout)
    conn = imaplib.IMAP4(host, port, timeout=timeout)
    conn.starttls(ssl_context=ctx)
    return conn


def try_sign_in(
    account: SendingAccount,
    *,
    smtp_factory: SmtpFactory | None = None,
    imap_factory: ImapFactory | None = None,
    timeout: float = 20.0,
) -> SignInResult:
    """Log in to the inbox's SMTP and IMAP servers with the stored password setting, then log out. No email is
    sent and nothing is read. Messages never include the password."""
    cfg = dict(account.config or {})
    password = os.environ.get(account.secret_ref or "", "")
    if not password:
        missing = f"The password setting {account.secret_ref or '(none)'} is not set on this server."
        return SignInResult(missing, missing)
    user = str(cfg.get("username") or account.address)

    def attempt(kind: str) -> str:
        try:
            if kind == "smtp":
                conn = (smtp_factory or _smtp)(
                    str(cfg.get("host")),
                    int(cfg.get("port") or 465),
                    str(cfg.get("security") or "ssl"),
                    timeout,
                )
                try:
                    conn.login(user, password)
                finally:
                    try:
                        conn.quit()
                    except Exception:  # noqa: S110 - the result is already known
                        pass
            else:
                conn = (imap_factory or _imap)(
                    str(cfg.get("imap_host")),
                    int(cfg.get("imap_port") or 993),
                    str(cfg.get("imap_security") or "ssl"),
                    timeout,
                )
                try:
                    conn.login(cfg.get("imap_username") or user, password)
                finally:
                    try:
                        conn.logout()
                    except Exception:  # noqa: S110
                        pass
            return "ok"
        except (smtplib.SMTPAuthenticationError, imaplib.IMAP4.error):
            return "The server refused the sign-in. Check the app password and that IMAP/SMTP is allowed."
        except (OSError, smtplib.SMTPException, ssl.SSLError) as exc:
            return f"Could not reach the mail server ({type(exc).__name__})."

    return SignInResult(attempt("smtp"), attempt("imap"))


def inbox_rows(session: Session, now: datetime) -> list[dict[str, Any]]:
    """The email inboxes for the Accounts page: sender, warm-up date, ramp and whether the password is set."""
    rows = []
    for acc in session.scalars(
        select(SendingAccount)
        .where(SendingAccount.channel == "email", SendingAccount.provider.notin_(("fake", "seed")))
        .order_by(SendingAccount.address)
    ):
        rows.append(
            {
                "account": acc,
                "cold_sends_from": cold_sends_from(acc),
                "warming": warming_until(acc, now) is not None,
                "secret_set": secret_is_set(acc.secret_ref),
                "sign_in": dict((acc.health or {}).get("sign_in") or {}),
            }
        )
    return rows
