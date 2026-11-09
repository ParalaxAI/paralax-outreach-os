"""Seed mailbox: a local, file-based email provider for testing the whole email loop without any keys.

Sending (`provider="seed"` on a SendingAccount) writes a real RFC 5322 `.eml` file to
`var/seed_mail/sent/<recipient>/...eml`. Replies are `.eml` files placed in
`var/seed_mail/inbox/<our account address>/` (use `paralax seed-reply`); the seed inbox reader returns them
in order, exactly like an IMAP inbox would. Nothing ever leaves the machine.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import format_datetime, formataddr, make_msgid
from pathlib import Path
from typing import Any

from paralax.adapters.capabilities.email_sender import OutboundEmail
from paralax.adapters.capabilities.inbox import InboundEmail, parse_inbound
from paralax.adapters.registry import register_impl

DEFAULT_ROOT = Path("var/seed_mail")
_SAFE = re.compile(r"[^A-Za-z0-9@._+-]")


def _dir(root: Path, *parts: str) -> Path:
    p = root.joinpath(*[_SAFE.sub("_", x) for x in parts])
    p.mkdir(parents=True, exist_ok=True)
    return p


def _stamp(now: datetime) -> str:
    return now.strftime("%Y%m%dT%H%M%S%f")


class SeedEmailSender:
    def __init__(self, root: Path | str = DEFAULT_ROOT, clock: Any = None) -> None:
        self.root = Path(root)
        self.clock = clock

    def _now(self) -> datetime:
        return self.clock.now() if self.clock else datetime.now(UTC)

    def send(self, email: OutboundEmail) -> dict[str, str]:
        domain = email.from_address.split("@", 1)[-1] or "seed.local"
        msg_id = make_msgid(idstring=email.idempotency_key.replace(":", "-")[:40], domain=domain)
        m = EmailMessage()
        m["Message-ID"] = msg_id
        m["Date"] = format_datetime(self._now())
        m["From"] = formataddr((email.from_name, email.from_address))
        m["To"] = email.to_address
        m["Subject"] = email.subject
        if email.in_reply_to:
            m["In-Reply-To"] = email.in_reply_to
        if email.references:
            m["References"] = " ".join(email.references)
        m["List-Unsubscribe"] = (
            f"<mailto:{email.unsubscribe_address or email.from_address}?subject=unsubscribe>"
        )
        for k, v in (email.headers or {}).items():
            m[k] = v
        m.set_content(email.body_text)
        path = _dir(self.root, "sent", email.to_address) / f"{_stamp(self._now())}.eml"
        path.write_bytes(bytes(m))
        return {"provider_message_id": msg_id, "seed_path": str(path)}


def write_reply(
    *,
    to_account: str,
    from_address: str,
    in_reply_to: str,
    subject: str,
    text: str,
    root: Path | str = DEFAULT_ROOT,
    now: datetime | None = None,
    auto_reply: bool = False,
) -> Path:
    """Simulate a prospect's reply landing in our account's inbox."""
    now = now or datetime.now(UTC)
    m = EmailMessage()
    m["Message-ID"] = make_msgid(domain=from_address.split("@", 1)[-1] or "prospect.local")
    m["Date"] = format_datetime(now)
    m["From"] = from_address
    m["To"] = to_account
    m["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    m["In-Reply-To"] = in_reply_to
    m["References"] = in_reply_to
    if auto_reply:
        m["Auto-Submitted"] = "auto-replied"
    m.set_content(text)
    path = _dir(Path(root), "inbox", to_account) / f"{_stamp(now)}.eml"
    path.write_bytes(bytes(m))
    return path


class SeedInbox:
    """Reads replies for an account from var/seed_mail/inbox/<address>/; the UID is the file's position."""

    def __init__(self, root: Path | str = DEFAULT_ROOT, clock: Any = None) -> None:
        self.root = Path(root)
        self.clock = clock

    def fetch_since(self, account: Any, last_uid: int) -> list[InboundEmail]:
        folder = _dir(self.root, "inbox", account.address)
        files = sorted(folder.glob("*.eml"))
        out = []
        for uid, path in enumerate(files, start=1):
            if uid <= last_uid:
                continue
            now = self.clock.now() if self.clock else datetime.now(UTC)
            out.append(parse_inbound(path.read_bytes(), uid=uid, now=now))
        return out


register_impl(
    "email_sender", "seed", lambda ctx: SeedEmailSender(ctx.config.get("root", DEFAULT_ROOT), ctx.clock)
)
register_impl("inbox", "seed", lambda ctx: SeedInbox(ctx.config.get("root", DEFAULT_ROOT), ctx.clock))


def register_seed_sender() -> None:
    from paralax.orchestrator.sends import register_sender

    register_sender("seed", SeedEmailSender())
