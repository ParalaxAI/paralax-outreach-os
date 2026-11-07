"""Raw RFC 5322 samples (reply, out-of-office, DSN bounce) and a scriptable fake IMAP server."""

from __future__ import annotations

import imaplib
from typing import Any

OUR = "ronit@paralax-mail.com"
LEAD = "feras@acmemotors.ae"
SENT_ID = "<4f1c2a9e@paralax-mail.com>"


def reply(
    *,
    frm: str = LEAD,
    to: str = OUR,
    in_reply_to: str | None = SENT_ID,
    references: str | None = SENT_ID,
    subject: str = "Re: Acme Motors: WhatsApp reply time",
    body: str = "Yes, happy to talk next week.",
    msgid: str = "<CAF00reply@mail.gmail.com>",
    extra: str = "",
) -> bytes:
    hdr = [
        f"From: Feras Haddad <{frm}>",
        f"To: {to}",
        f"Subject: {subject}",
        "Date: Mon, 09 Nov 2026 12:30:00 +0400",
        f"Message-ID: {msgid}",
    ]
    if in_reply_to:
        hdr.append(f"In-Reply-To: {in_reply_to}")
    if references:
        hdr.append(f"References: {references}")
    if extra:
        hdr.append(extra)
    hdr += [
        "MIME-Version: 1.0",
        'Content-Type: text/plain; charset="utf-8"',
        "Content-Transfer-Encoding: 8bit",
    ]
    quoted = (
        "\n\nOn Mon, 9 Nov 2026 at 12:00, Ronit Pahuja <ronit@paralax-mail.com>\nwrote:\n"
        "> Hi Feras, a quick question.\n> Reply STOP to opt out.\n"
    )
    return ("\r\n".join(hdr) + "\r\n\r\n" + body + quoted).encode("utf-8")


def dsn(
    *, failed: str = LEAD, original_id: str = SENT_ID, action: str = "failed", status: str = "5.1.1"
) -> bytes:
    b = "BOUNDARY42"
    return (
        "From: Mail Delivery Subsystem <mailer-daemon@googlemail.com>\r\n"
        f"To: {OUR}\r\n"
        "Subject: Delivery Status Notification (Failure)\r\n"
        "Date: Mon, 09 Nov 2026 08:05:00 +0000\r\n"
        "Message-ID: <dsn-1@mx.google.com>\r\n"
        "Auto-Submitted: auto-replied\r\n"
        "MIME-Version: 1.0\r\n"
        f'Content-Type: multipart/report; report-type=delivery-status; boundary="{b}"\r\n\r\n'
        f"--{b}\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n"
        f"Address not found. Your message wasn't delivered to {failed}.\r\n\r\n"
        f"--{b}\r\nContent-Type: message/delivery-status\r\n\r\n"
        "Reporting-MTA: dns; googlemail.com\r\n\r\n"
        f"Final-Recipient: rfc822; {failed}\r\nAction: {action}\r\nStatus: {status}\r\n\r\n"
        f"--{b}\r\nContent-Type: message/rfc822\r\n\r\n"
        f"From: {OUR}\r\nTo: {failed}\r\nSubject: Acme Motors\r\nMessage-ID: {original_id}\r\n\r\nHi\r\n\r\n"
        f"--{b}--\r\n"
    ).encode()


def ooo() -> bytes:
    return reply(
        subject="Automatic reply: Acme Motors: WhatsApp reply time",
        body="I am out of the office until 15 November.",
        extra="Auto-Submitted: auto-replied\r\nX-Autoreply: yes",
        msgid="<ooo-1@acmemotors.ae>",
    )


class FakeIMAP:
    """Just enough of imaplib.IMAP4 for ImapInbox: login, select, response, uid SEARCH/FETCH, logout."""

    def __init__(self, messages: dict[int, bytes], *, password: str = "pw", uidvalidity: int = 42) -> None:  # noqa: S107 - env var name / test value
        self.messages, self.password, self.uidvalidity = messages, password, uidvalidity
        self.calls: list[Any] = []
        self.readonly: bool | None = None

    def factory(self, host: str, port: int, security: str) -> FakeIMAP:
        self.calls.append(("connect", host, port, security))
        return self

    def login(self, user: str, password: str) -> tuple[str, list[bytes]]:
        self.calls.append(("login", user))
        if password != self.password:
            raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")
        return "OK", [b"Logged in"]

    def select(self, mailbox: str = "INBOX", readonly: bool = False) -> tuple[str, list[bytes]]:
        self.readonly = readonly
        return "OK", [str(len(self.messages)).encode()]

    def response(self, code: str) -> tuple[str, list[bytes]]:
        return code, [str(self.uidvalidity).encode()]

    def uid(self, command: str, *args: Any) -> tuple[str, list[Any]]:
        self.calls.append(("uid", command, args))
        if command == "SEARCH":
            crit = args[1]
            start = int(crit.split()[1].split(":")[0])
            uids = sorted(u for u in self.messages if u >= start)
            if not uids and self.messages:  # RFC 3501: "n:*" always includes the highest UID
                uids = [max(self.messages)]
            return "OK", [" ".join(map(str, uids)).encode()]
        if command == "FETCH":
            u = int(args[0])
            assert "BODY.PEEK[]" in args[1], "must not set \\Seen"
            raw = self.messages[u]
            meta = f'{u} (UID {u} INTERNALDATE "09-Nov-2026 08:31:00 +0000" BODY[] {{{len(raw)}}}'.encode()
            return "OK", [(meta, raw), b")"]
        raise AssertionError(command)

    def logout(self) -> tuple[str, list[bytes]]:
        self.calls.append(("logout",))
        return "BYE", [b""]
