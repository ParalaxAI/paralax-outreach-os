"""A scriptable stand-in for smtplib.SMTP / SMTP_SSL (monkeypatched in), for SMTP sender tests."""

from __future__ import annotations

import smtplib
from typing import Any

from paralax.adapters.impl.email_smtp import SmtpAccount

ACCOUNT = SmtpAccount(
    account_id="acct-1",
    address="ronit@paralax-mail.com",
    host="smtp.paralax-mail.com",
    port=465,
    security="ssl",
    username="ronit@paralax-mail.com",
    secret_ref="INBOX_1_SMTP_PASSWORD",  # noqa: S106 - env var name / test value
)


class FakeSMTPServer:
    """Script with ``fail = {"connect"|"login"|"mail"|"rcpt"|"data"|"starttls": exc_or_(code, msg)}``."""

    def __init__(self) -> None:
        self.fail: dict[str, Any] = {}
        self.sessions: list[FakeSMTP] = []
        self.delivered: list[tuple[str, str, bytes]] = []

    def factory(self, ssl: bool):
        server = self

        def make(host: str, port: int, *args: Any, **kw: Any) -> FakeSMTP:
            s = FakeSMTP(server, host, port, ssl=ssl, kw=kw)
            server.sessions.append(s)
            if "connect" in server.fail:
                raise server.fail["connect"]
            return s

        return make

    def install(self, monkeypatch) -> FakeSMTPServer:
        monkeypatch.setattr(smtplib, "SMTP_SSL", self.factory(True))
        monkeypatch.setattr(smtplib, "SMTP", self.factory(False))
        return self


class FakeSMTP:
    def __init__(self, server: FakeSMTPServer, host: str, port: int, *, ssl: bool, kw: dict) -> None:
        self.server, self.host, self.port, self.ssl, self.kw = server, host, port, ssl, kw
        self.calls: list[str] = []
        self.login_args: tuple[str, str] | None = None
        self._from = ""
        self._to = ""

    def _maybe(self, stage: str, ok: tuple[int, bytes]) -> tuple[int, bytes]:
        f = self.server.fail.get(stage)
        if f is None:
            return ok
        if isinstance(f, BaseException):
            raise f
        return f  # (code, message) reply

    def ehlo(self, name: str = "") -> tuple[int, bytes]:
        self.calls.append("ehlo")
        return 250, b"ok"

    def starttls(self, context: Any = None) -> tuple[int, bytes]:
        self.calls.append("starttls")
        f = self.server.fail.get("starttls")
        if f is not None:
            raise f
        return 220, b"ready"

    def login(self, user: str, password: str) -> tuple[int, bytes]:
        self.calls.append("login")
        self.login_args = (user, password)
        f = self.server.fail.get("login")
        if f is not None:
            raise f
        return 235, b"ok"

    def mail(self, sender: str, options: Any = ()) -> tuple[int, bytes]:
        self.calls.append("mail")
        self._from = sender
        return self._maybe("mail", (250, b"ok"))

    def rcpt(self, recip: str, options: Any = ()) -> tuple[int, bytes]:
        self.calls.append("rcpt")
        self._to = recip
        return self._maybe("rcpt", (250, b"ok"))

    def data(self, msg: bytes) -> tuple[int, bytes]:
        self.calls.append("data")
        f = self.server.fail.get("data")
        if isinstance(f, BaseException):
            raise f
        if isinstance(f, tuple):
            raise smtplib.SMTPDataError(f[0], f[1])
        self.server.delivered.append((self._from, self._to, msg))
        return 250, b"2.0.0 OK queued as ABC123"

    def quit(self) -> tuple[int, bytes]:
        self.calls.append("quit")
        return 221, b"bye"

    def close(self) -> None:
        self.calls.append("close")
