"""SMTP sender for own SMTP, Google Workspace and pre-warmed inbox providers (Mailforge, Zapmail, Maildoso).

Account settings come from ``SendingAccount.config`` (no secrets)::

    {"host": "smtp.example.com", "port": 465, "security": "ssl" | "starttls",
     "username": "...", "timeout": 30}

``username`` defaults to the account address. The password is read at send time from
``os.environ[account.secret_ref]`` (the env var NAME is stored, never the value) and is never logged.

The message is plain text only (no HTML, no tracking pixel, no links added by us), RFC 5322, with a
deterministic ``Message-ID`` on the sender's domain (derived from the outbox idempotency key, so a
reconciliation can find it in the Sent folder), ``Date``, ``From`` with display name, ``To``, ``Subject``,
optional ``In-Reply-To``/``References`` for follow-ups, and a
``List-Unsubscribe: <mailto:...?subject=unsubscribe>`` header. With an HTTPS ``unsubscribe_url`` the header
also carries that address first, plus ``List-Unsubscribe-Post: List-Unsubscribe=One-Click`` (RFC 8058), which
Gmail and Yahoo expect. A non-ASCII body is quoted-printable (never base64 or undeclared 8-bit).

Error mapping (the orchestrator's taxonomy):
- auth failure, connection refused/reset, TLS failure, timeout, server gone (before DATA)
  -> ``ChannelProblem``
  (the account is paused; the job requeued without using an attempt)
- our sender address refused (5xx on MAIL FROM) -> ``ChannelProblem``
- recipient rejected (5xx on RCPT TO) -> ``Permanent``
- any 4xx (temporary) before the message is accepted -> ``Retryable``
- 5xx on DATA: policy / reputation / quota (5.7.x, "spam", "quota", "rate limit" ...) -> ``ChannelProblem``;
  other content rejections -> ``Permanent``
- connection dropped or timed out once DATA was sent -> ``OutcomeUnknown`` (never resent)
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import smtplib
import ssl
from collections.abc import Callable
from dataclasses import dataclass
from email import policy
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import format_datetime
from typing import Any

from paralax.adapters.capabilities.email_sender import OutboundEmail
from paralax.core.clock import Clock, SystemClock
from paralax.domain.normalize import email_domain, normalize_email
from paralax.orchestrator.errors import ChannelProblem, OutcomeUnknown, Permanent, Retryable

log = logging.getLogger(__name__)

SMTP_PROVIDERS = ("own_smtp", "mailforge", "zapmail", "maildoso", "google_workspace")
_PROTECTED_HEADERS = {
    "message-id",
    "date",
    "from",
    "to",
    "subject",
    "in-reply-to",
    "references",
    "list-unsubscribe",
    "list-unsubscribe-post",
    "cc",
    "bcc",
    "content-type",
    "content-transfer-encoding",
    "mime-version",
}
_CHANNEL_DATA_5XX = re.compile(
    r"\b5\.7\.\d+\b|spam|quota|sending limit|rate limit|reputation|blocked|blacklist|blocklist|policy", re.I
)
_MSGID = re.compile(r"^<[^<>\s@]+@[^<>\s@]+>$")


@dataclass(frozen=True)
class SmtpAccount:
    account_id: str
    address: str
    host: str
    port: int
    security: str  # ssl | starttls
    username: str
    secret_ref: str
    timeout: float = 30.0

    @classmethod
    def from_model(cls, acc: Any) -> SmtpAccount:
        cfg = dict(acc.config or {})
        host = str(cfg.get("host") or "").strip()
        security = str(cfg.get("security") or "ssl").lower()
        if not host or security not in ("ssl", "starttls"):
            raise ChannelProblem("SMTP config needs host and security ssl|starttls", account_id=acc.id)
        if not acc.secret_ref:
            raise ChannelProblem("SMTP account has no secret_ref (password env var name)", account_id=acc.id)
        return cls(
            account_id=acc.id,
            address=normalize_email(acc.address),
            host=host,
            port=int(cfg.get("port") or (465 if security == "ssl" else 587)),
            security=security,
            username=str(cfg.get("username") or acc.address),
            secret_ref=acc.secret_ref,
            timeout=float(cfg.get("timeout") or 30.0),
        )


Resolver = Callable[[OutboundEmail], SmtpAccount]


def resolve_from_db(email: OutboundEmail, factory: Any = None) -> SmtpAccount:
    """Find the SendingAccount by id (if given) or by (channel=email, address=from)."""
    from sqlalchemy import select

    from paralax.db.models import SendingAccount
    from paralax.db.session import session_factory

    f = factory or session_factory()
    with f() as s:
        if email.sending_account_id:
            acc = s.get(SendingAccount, email.sending_account_id)
        else:
            acc = s.scalars(
                select(SendingAccount).where(
                    SendingAccount.channel == "email",
                    SendingAccount.address == normalize_email(email.from_address),
                )
            ).first()
        if acc is None:
            raise Permanent("no email sending account matches this message's from address")
        return SmtpAccount.from_model(acc)


def message_id_for(email: OutboundEmail) -> str:
    domain = email_domain(email.from_address)
    if not domain:
        raise Permanent("from address has no domain")
    digest = hashlib.sha256(email.idempotency_key.encode()).hexdigest()[:32]
    return f"<{digest}@{domain}>"


def _clean_ids(ids: list[str]) -> list[str]:
    out: list[str] = []
    for i in ids:
        i = (i or "").strip()
        if i and not i.startswith("<"):
            i = f"<{i}>"
        if _MSGID.match(i) and i not in out:
            out.append(i)
    return out


def build_message(email: OutboundEmail, *, now: Any) -> tuple[EmailMessage, str]:
    """The RFC 5322 message and its Message-ID. Raises Permanent on unusable input (e.g. header injection)."""
    msgid = message_id_for(email)
    try:
        msg = EmailMessage(policy=policy.SMTP)
        local, _, domain = normalize_email(email.from_address).partition("@")
        msg["Message-ID"] = msgid
        msg["Date"] = format_datetime(now)
        msg["From"] = Address(display_name=email.from_name or "", username=local, domain=domain)
        msg["To"] = normalize_email(email.to_address)
        msg["Subject"] = email.subject
        refs = _clean_ids(list(email.references) + ([email.in_reply_to] if email.in_reply_to else []))
        if email.in_reply_to:
            irt = _clean_ids([email.in_reply_to])
            if irt:
                msg["In-Reply-To"] = irt[0]
        if refs:
            msg["References"] = " ".join(refs)
        unsub = normalize_email(email.unsubscribe_address or email.from_address)
        mailto = f"<mailto:{unsub}?subject=unsubscribe>"
        url = (email.unsubscribe_url or "").strip()
        if url.startswith("https://") and not any(c in url for c in "<>, \r\n"):
            # RFC 8058 one-click: the HTTPS address first, the mailto kept as a fallback.
            msg["List-Unsubscribe"] = f"<{url}>, {mailto}"
            msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
        else:
            msg["List-Unsubscribe"] = mailto
        for k, v in email.headers.items():
            if k.lower() in _PROTECTED_HEADERS:
                continue
            msg[k] = v
        # Plain ASCII goes as 7bit. Anything else (curly quotes, Arabic) as quoted-printable: it survives
        # every server, unlike undeclared 8-bit, and unlike base64 text it is not a spam signal.
        cte = None if email.body_text.isascii() else "quoted-printable"
        msg.set_content(email.body_text, subtype="plain", charset="utf-8", cte=cte)
    except (ValueError, TypeError) as exc:
        raise Permanent(f"cannot build email: {exc}") from exc
    return msg, msgid


def _code(exc: smtplib.SMTPResponseException) -> int:
    return int(getattr(exc, "smtp_code", 0) or 0)


class SmtpEmailSender:
    name = "smtp"

    def __init__(
        self,
        *,
        resolver: Resolver | None = None,
        clock: Clock | None = None,
        tls_context: ssl.SSLContext | None = None,
    ) -> None:
        self._resolve = resolver or resolve_from_db
        self.clock = clock or SystemClock()
        self._tls = tls_context

    def _context(self) -> ssl.SSLContext:
        return self._tls or ssl.create_default_context()

    def _connect(self, a: SmtpAccount, local_hostname: str) -> smtplib.SMTP:
        if a.security == "ssl":
            return smtplib.SMTP_SSL(
                a.host, a.port, local_hostname=local_hostname, timeout=a.timeout, context=self._context()
            )
        smtp = smtplib.SMTP(a.host, a.port, local_hostname=local_hostname, timeout=a.timeout)
        smtp.ehlo()
        smtp.starttls(context=self._context())  # never falls back to plain text
        smtp.ehlo()
        return smtp

    def send(self, email: OutboundEmail) -> dict[str, str]:
        acct = self._resolve(email)
        aid = acct.account_id
        password = os.environ.get(acct.secret_ref, "")
        if not password:
            raise ChannelProblem(f"SMTP password env var {acct.secret_ref} is not set", account_id=aid)
        if normalize_email(email.from_address) != acct.address:
            raise Permanent("from address does not match the sending account")
        msg, msgid = build_message(email, now=self.clock.now())
        payload = msg.as_bytes()
        to_addr = normalize_email(email.to_address)

        stage = "connect"
        smtp: smtplib.SMTP | None = None
        try:
            smtp = self._connect(acct, email_domain(acct.address) or "localhost")
            stage = "auth"
            smtp.login(acct.username, password)
            stage = "mail"
            code, resp = smtp.mail(acct.address)
            if code != 250:
                raise smtplib.SMTPSenderRefused(code, resp, acct.address)
            stage = "rcpt"
            code, resp = smtp.rcpt(to_addr)
            if code not in (250, 251):
                raise smtplib.SMTPRecipientsRefused({to_addr: (code, resp)})
            stage = "data"
            code, resp = smtp.data(payload)
            if code != 250:
                raise smtplib.SMTPDataError(code, resp)
        except Exception as exc:  # map everything; nothing unmapped escapes
            mapped = self._map(exc, stage, aid)
            if mapped is exc:
                raise
            raise mapped from exc
        finally:
            if smtp is not None:
                try:
                    smtp.quit()
                except Exception:  # noqa: S110 - the outcome is already decided
                    try:
                        smtp.close()
                    except Exception:  # noqa: S110
                        pass
        reply = resp.decode("utf-8", "replace") if isinstance(resp, bytes) else str(resp)
        log.info("smtp: sent %s via account %s", msgid, aid)
        return {"provider_message_id": msgid, "smtp_response": f"{code} {reply[:200]}"}

    @staticmethod
    def _map(exc: Exception, stage: str, aid: str) -> Exception:
        name = type(exc).__name__
        if isinstance(exc, (Permanent, Retryable, ChannelProblem, OutcomeUnknown)):
            return exc
        if isinstance(exc, smtplib.SMTPRecipientsRefused):
            codes = [c for c, _ in exc.recipients.values()]
            if codes and all(400 <= c < 500 for c in codes):
                return Retryable(f"recipient temporarily refused ({codes[0]})")
            return Permanent(f"recipient rejected ({codes[0] if codes else '?'})")
        if isinstance(exc, smtplib.SMTPAuthenticationError):
            if 400 <= _code(exc) < 500:
                return Retryable(f"SMTP auth temporarily unavailable ({_code(exc)})")
            return ChannelProblem(f"SMTP authentication failed ({_code(exc)})", account_id=aid)
        if isinstance(exc, smtplib.SMTPResponseException):
            code = _code(exc)
            if 400 <= code < 500:
                return Retryable(f"SMTP temporary failure at {stage} ({code})")
            if isinstance(exc, smtplib.SMTPSenderRefused) or stage in ("connect", "auth", "mail"):
                return ChannelProblem(f"SMTP refused at {stage} ({code})", account_id=aid)
            if stage == "data":
                text = exc.smtp_error.decode("utf-8", "replace") if isinstance(exc.smtp_error, bytes) else ""
                if _CHANNEL_DATA_5XX.search(text):
                    return ChannelProblem(f"SMTP policy/quota rejection at DATA ({code})", account_id=aid)
                return Permanent(f"message rejected at DATA ({code})")
            return Permanent(f"SMTP rejected at {stage} ({code})")
        if stage == "data":
            # The DATA command (and maybe the message) went out; we cannot know if it was accepted.
            return OutcomeUnknown(f"SMTP connection lost during DATA ({name})")
        if isinstance(exc, (smtplib.SMTPException, OSError, ssl.SSLError)):
            return ChannelProblem(f"SMTP {stage} failed ({name})", account_id=aid)
        return Retryable(f"SMTP {stage} failed unexpectedly ({name})")


def register_smtp_senders(sender: SmtpEmailSender | None = None) -> SmtpEmailSender:
    """Bind every SMTP-type provider name to one SmtpEmailSender in the orchestrator's send path."""
    from paralax.orchestrator.sends import register_sender

    sender = sender or SmtpEmailSender()
    for provider in SMTP_PROVIDERS:
        register_sender(provider, sender)
    return sender


def _factory(ctx: Any) -> SmtpEmailSender:
    return SmtpEmailSender(clock=ctx.clock)


def _fake_factory(ctx: Any) -> Any:
    from paralax.adapters.impl.email_fake import FakeEmailSender

    return FakeEmailSender(ctx.config.get("sink"))


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("email_sender", "smtp", _factory)
register_impl("email_sender", "fake", _fake_factory)
