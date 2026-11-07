"""IMAP reader for our sending inboxes (read-only: ``SELECT ... readonly``, ``BODY.PEEK[]`` so nothing is
marked \\Seen and nothing is moved or deleted).

Account settings in ``SendingAccount.config`` (no secrets)::

    {"imap_host": "imap.example.com", "imap_port": 993, "imap_security": "ssl" | "starttls",
     "imap_username": "...", "imap_secret_ref": "INBOX_1_IMAP_PASSWORD"}

``imap_username`` defaults to ``username`` then the address; the password env var defaults to the account's
``secret_ref`` (same mailbox password as SMTP).

Errors: login refused -> ChannelProblem (the account needs attention); network errors/timeouts -> Retryable.
"""

from __future__ import annotations

import imaplib
import os
import re
import ssl
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from paralax.adapters.capabilities.inbox import InboundEmail, parse_inbound
from paralax.core.clock import Clock, SystemClock
from paralax.orchestrator.errors import ChannelProblem, Retryable

_UIDVALIDITY = re.compile(rb"UIDVALIDITY (\d+)")


def _internaldate(meta: bytes) -> datetime | None:
    t = imaplib.Internaldate2tuple(meta)
    if t is None:
        return None
    return datetime.fromtimestamp(time.mktime(t), UTC)


class ImapInbox:
    name = "imap"

    def __init__(
        self,
        *,
        imap_factory: Callable[..., Any] | None = None,
        clock: Clock | None = None,
        mailbox: str = "INBOX",
        max_messages: int = 500,
        timeout: float = 30.0,
    ) -> None:
        self._factory = imap_factory
        self.clock = clock or SystemClock()
        self.mailbox, self.max_messages, self.timeout = mailbox, max_messages, timeout

    def _connect(self, host: str, port: int, security: str) -> Any:
        if self._factory is not None:
            return self._factory(host, port, security)
        ctx = ssl.create_default_context()
        if security == "starttls":
            conn = imaplib.IMAP4(host, port, timeout=self.timeout)
            conn.starttls(ssl_context=ctx)
            return conn
        return imaplib.IMAP4_SSL(host, port, ssl_context=ctx, timeout=self.timeout)

    def fetch_since(self, account: Any, last_uid: int) -> list[InboundEmail]:
        cfg = dict(account.config or {})
        host = str(cfg.get("imap_host") or "").strip()
        if not host:
            raise ChannelProblem("IMAP config needs imap_host", account_id=account.id)
        security = str(cfg.get("imap_security") or "ssl").lower()
        port = int(cfg.get("imap_port") or (993 if security == "ssl" else 143))
        user = str(cfg.get("imap_username") or cfg.get("username") or account.address)
        secret_ref = str(cfg.get("imap_secret_ref") or account.secret_ref or "")
        password = os.environ.get(secret_ref, "") if secret_ref else ""
        if not password:
            raise ChannelProblem(
                f"IMAP password env var {secret_ref or '(none)'} is not set", account_id=account.id
            )

        conn = None
        try:
            conn = self._connect(host, port, security)
            try:
                conn.login(user, password)
            except imaplib.IMAP4.error as exc:
                raise ChannelProblem("IMAP login refused", account_id=account.id) from exc
            typ, data = conn.select(self.mailbox, readonly=True)
            if typ != "OK":
                raise ChannelProblem(f"IMAP cannot open {self.mailbox}", account_id=account.id)
            uid_validity = None
            for chunk in conn.response("UIDVALIDITY")[1] or []:
                if chunk:
                    try:
                        uid_validity = int(chunk)
                    except (TypeError, ValueError):
                        m = _UIDVALIDITY.search(chunk if isinstance(chunk, bytes) else str(chunk).encode())
                        uid_validity = int(m.group(1)) if m else None
                    break
            typ, data = conn.uid("SEARCH", None, f"UID {int(last_uid) + 1}:*")
            if typ != "OK":
                raise Retryable("IMAP UID SEARCH failed")
            uids = sorted({int(u) for u in (data[0] or b"").split() if int(u) > last_uid})[
                : self.max_messages
            ]
            out: list[InboundEmail] = []
            for uid in uids:
                typ, parts = conn.uid("FETCH", str(uid), "(UID INTERNALDATE BODY.PEEK[])")
                if typ != "OK":
                    continue
                for item in parts or []:
                    if isinstance(item, tuple) and len(item) >= 2:
                        meta, raw = item[0], item[1]
                        out.append(
                            parse_inbound(
                                raw,
                                uid=uid,
                                uid_validity=uid_validity,
                                internaldate=_internaldate(meta),
                                now=self.clock.now(),
                            )
                        )
                        break
            return out
        except (ChannelProblem, Retryable):
            raise
        except imaplib.IMAP4.error as exc:
            raise Retryable(f"IMAP protocol error ({type(exc).__name__})") from exc
        except (OSError, ssl.SSLError) as exc:
            raise Retryable(f"IMAP network error ({type(exc).__name__})") from exc
        finally:
            if conn is not None:
                try:
                    conn.logout()
                except Exception:  # noqa: S110
                    pass


def _factory(ctx: Any) -> ImapInbox:
    return ImapInbox(clock=ctx.clock)


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("inbox", "imap", _factory)
