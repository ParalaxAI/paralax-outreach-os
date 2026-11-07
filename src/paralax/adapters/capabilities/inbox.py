"""Inbox capability: read replies arriving in OUR sending inboxes, and match them to OUR threads only.

``parse_inbound`` turns raw RFC 5322 bytes into an ``InboundEmail`` (shared by every implementation):
- the plain-text body, with quoted earlier messages stripped conservatively (``text_body``; ``raw_text`` keeps
  everything)
- bounce / DSN detection (RFC 3464 ``multipart/report; report-type=delivery-status``, plus the usual
  MAILER-DAEMON / postmaster subjects), with the failed recipient and the original Message-ID
- auto-reply detection (``Auto-Submitted`` other than ``no``, ``X-Autoreply``/``X-Autorespond``,
  ``Precedence: auto_reply|bulk|junk``, common out-of-office subjects in English and Arabic)

``match_inbound`` is the "our own threads only" rule: a message is matched ONLY when
1. ``In-Reply-To``/``References`` (or a bounce's original Message-ID) contains a Message-ID we sent
   (``messages.provider_message_id`` of an outbound message), or
2. the from-address (for a bounce: the failed recipient) equals one of our leads' email contact points AND we
   have sent to that contact point before.
Anything else returns None and must be ignored (not stored).
"""

from __future__ import annotations

import email
import re
from datetime import UTC, datetime
from email import policy
from email.message import EmailMessage, Message
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from paralax.domain.normalize import normalize_email


class InboundEmail(BaseModel):
    uid: int
    uid_validity: int | None = None
    message_id: str = ""
    in_reply_to: str | None = None
    references: list[str] = Field(default_factory=list)
    from_address: str = ""
    to_address: str = ""
    subject: str = ""
    text_body: str = ""
    raw_text: str = ""
    received_at: datetime
    auto_submitted: bool = False
    bounce: bool = False
    bounce_recipient: str | None = None
    bounce_status: str | None = None  # e.g. "5.1.1"
    original_message_id: str | None = None  # from a DSN's attached headers


@runtime_checkable
class InboxReader(Protocol):
    def fetch_since(self, account: Any, last_uid: int) -> list[InboundEmail]:
        """Messages with UID > last_uid in the account's inbox, oldest first. Read-only (no \\Seen flag)."""
        ...


# ---------------------------------------------------------------- parsing

_MSGID_RE = re.compile(r"<[^<>\s]+>")
_OOO_SUBJECT = re.compile(
    r"(out of (the )?office|automatic reply|auto[- ]?reply|autoreply|auto[- ]?response|"
    r"away from (the )?office|"
    r"on (annual )?leave|on vacation|abwesenheit|absence|réponse automatique|رد تلقائي|خارج المكتب)",
    re.I,
)
_BOUNCE_SUBJECT = re.compile(
    r"(undeliverable|undelivered mail|delivery status notification \(failure\)|mail delivery failed|"
    r"returned mail|delivery has failed|failure notice|message not delivered|could not be delivered)",
    re.I,
)
_BOUNCE_SENDERS = ("mailer-daemon", "postmaster")
_QUOTE_STARTS = (
    re.compile(r"^On\s.{1,300}?\bwrote:[ \t]*$", re.M | re.S),
    re.compile(r"^في\s.{1,300}?كتب.{0,40}:[ \t]*$", re.M | re.S),
    re.compile(r"^-{2,}\s*Original Message\s*-{2,}", re.M | re.I),
    re.compile(r"^_{8,}\s*\n\s*From:", re.M),
    re.compile(r"^From:\s.+\n(?:.+\n){0,3}?(?:Sent|Date):\s", re.M),
)
_EMAIL_IN_TEXT = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def _ids(value: str | None) -> list[str]:
    return _MSGID_RE.findall(value or "")


def strip_quoted(text: str) -> str:
    """Cut at the earliest reply-quote marker. Conservative: if nothing would remain, keep everything."""
    t = text.replace("\r\n", "\n")
    cuts = [m.start() for p in _QUOTE_STARTS if (m := p.search(t))]
    lines = t.split("\n")
    # a trailing block of ">" lines (blank lines allowed) is quoted text
    i = len(lines)
    while i > 0 and (lines[i - 1].startswith(">") or not lines[i - 1].strip()):
        i -= 1
    if i < len(lines) and any(ln.startswith(">") for ln in lines[i:]):
        cuts.append(len("\n".join(lines[:i])))
    if not cuts:
        return t.strip()
    head = t[: min(cuts)].strip()
    return head if head else t.strip()


def _text_of(msg: Message) -> str:
    if isinstance(msg, EmailMessage):
        part = msg.get_body(preferencelist=("plain", "html"))
        if part is not None:
            content = part.get_content()
            if part.get_content_subtype() == "html":
                from paralax.adapters.capabilities.web_fetch import html_to_text

                return html_to_text(content)
            return str(content)
    payload = msg.get_payload(decode=True)
    if isinstance(payload, bytes):
        return payload.decode(msg.get_content_charset() or "utf-8", "replace")
    return ""


def _dsn(msg: Message) -> tuple[str | None, str | None, str | None, str | None]:
    """(final recipient, status, action, original message id) from a delivery-status report."""
    rcpt = status = action = orig = None
    for part in msg.walk():
        ctype = part.get_content_type()
        if ctype == "message/delivery-status":
            blocks = part.get_payload()
            for block in blocks if isinstance(blocks, list) else []:
                fr = block.get("Final-Recipient") or block.get("Original-Recipient")
                if fr and rcpt is None:
                    rcpt = normalize_email(str(fr).split(";", 1)[-1]) or None
                if block.get("Status") and status is None:
                    status = str(block.get("Status")).strip()
                if block.get("Action") and action is None:
                    action = str(block.get("Action")).strip().lower()
        elif ctype in ("message/rfc822", "text/rfc822-headers") and orig is None:
            inner = part.get_payload()
            if isinstance(inner, list) and inner:
                orig = (_ids(str(inner[0].get("Message-ID", ""))) or [None])[0]
            else:
                raw = part.get_payload(decode=True) or b""
                text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(inner)
                m = re.search(r"^Message-ID:\s*(<[^>]+>)", text, re.M | re.I)
                orig = m.group(1) if m else None
    return rcpt, status, action, orig


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def parse_inbound(
    raw: bytes,
    *,
    uid: int,
    uid_validity: int | None = None,
    internaldate: datetime | None = None,
    now: datetime | None = None,
) -> InboundEmail:
    msg = email.message_from_bytes(raw, policy=policy.default)
    subject = str(msg.get("Subject", "") or "")
    from_addr = normalize_email(parseaddr(str(msg.get("From", "")))[1])
    tos = getaddresses([str(v) for v in msg.get_all("To", []) or []])
    to_addr = normalize_email(tos[0][1]) if tos else normalize_email(str(msg.get("Delivered-To", "")))

    received: datetime | None = _as_utc(internaldate) if internaldate else None
    if received is None and msg.get("Date"):
        try:
            received = _as_utc(parsedate_to_datetime(str(msg["Date"])))
        except (TypeError, ValueError):
            received = None
    received = received or now or datetime.now(UTC)

    raw_text = _text_of(msg)
    refs = _ids(str(msg.get("References", "") or ""))
    irt = (_ids(str(msg.get("In-Reply-To", "") or "")) or [None])[0]

    auto = str(msg.get("Auto-Submitted", "") or "").strip().lower()
    precedence = str(msg.get("Precedence", "") or "").strip().lower()
    auto_submitted = (
        (auto not in ("", "no"))
        or msg.get("X-Autoreply") is not None
        or msg.get("X-Autorespond") is not None
        or precedence in ("auto_reply", "bulk", "junk")
        or bool(_OOO_SUBJECT.search(subject))
    )

    bounce = False
    rcpt = status = orig = None
    is_report = msg.get_content_type() == "multipart/report" and (
        str(msg.get_param("report-type", "") or "").lower() == "delivery-status"
    )
    if is_report:
        rcpt, status, action, orig = _dsn(msg)
        bounce = action in (None, "failed")
        auto_submitted = True
    elif from_addr.split("@")[0] in _BOUNCE_SENDERS or _BOUNCE_SUBJECT.search(subject):
        bounce = bool(_BOUNCE_SUBJECT.search(subject)) or from_addr.split("@")[0] in _BOUNCE_SENDERS
        m = re.search(r"(?:Final|Original)-Recipient:\s*rfc822;\s*(\S+@\S+)", raw_text, re.I)
        if m:
            rcpt = normalize_email(m.group(1).strip("<>"))
        else:
            for line in raw_text.splitlines():
                if re.search(
                    r"\b(55\d|5\.\d\.\d+|does not exist|not found|undeliverable|could(?:n't| not) be "
                    r"delivered|wasn't delivered|user unknown)\b",
                    line,
                    re.I,
                ):
                    em = _EMAIL_IN_TEXT.search(line)
                    if em:
                        rcpt = normalize_email(em.group(0))
                        break
        mo = re.search(r"^Message-ID:\s*(<[^>]+>)", raw_text, re.M | re.I)
        orig = mo.group(1) if mo else None
        auto_submitted = True
    if orig and orig not in refs:
        refs.append(orig)

    return InboundEmail(
        uid=uid,
        uid_validity=uid_validity,
        message_id=(_ids(str(msg.get("Message-ID", "") or "")) or [""])[0],
        in_reply_to=irt,
        references=refs,
        from_address=from_addr,
        to_address=to_addr,
        subject=subject,
        text_body="" if bounce else strip_quoted(raw_text),
        raw_text=raw_text,
        received_at=received,
        auto_submitted=auto_submitted,
        bounce=bounce,
        bounce_recipient=rcpt if bounce else None,
        bounce_status=status if bounce else None,
        original_message_id=orig,
    )


# ---------------------------------------------------------------- the "our own threads only" rule


def _thread_for(session: Any, lead_id: str, msg_thread_id: str | None) -> str | None:
    if msg_thread_id:
        return msg_thread_id
    from sqlalchemy import select

    from paralax.db.models import Thread

    t = session.scalars(
        select(Thread).where(Thread.lead_id == lead_id, Thread.channel == "email").order_by(Thread.created_at)
    ).first()
    return t.id if t else None


def match_inbound(session: Any, inbound: InboundEmail) -> tuple[str, str | None] | None:
    """(lead_id, thread_id) if this message belongs to one of OUR email threads, else None (ignore it)."""
    from sqlalchemy import select

    from paralax.db.models import ContactPoint, Message

    ids = [i for i in [inbound.in_reply_to, *inbound.references, inbound.original_message_id] if i]
    if ids:
        m = session.scalars(
            select(Message)
            .where(
                Message.provider_message_id.in_(ids),
                Message.direction == "out",
                Message.channel == "email",
                Message.provider_message_id != "",
            )
            .order_by(Message.sent_at.desc())
        ).first()
        if m is not None:
            return m.lead_id, _thread_for(session, m.lead_id, m.thread_id)

    who = inbound.bounce_recipient if inbound.bounce else inbound.from_address
    who = normalize_email(who)
    if not who:
        return None
    cps = list(
        session.scalars(
            select(ContactPoint).where(
                ContactPoint.channel == "email",
                ContactPoint.value_normalized == who,
                ContactPoint.erased_at.is_(None),
            )
        )
    )
    if not cps:
        return None
    m = session.scalars(
        select(Message)
        .where(
            Message.contact_point_id.in_([c.id for c in cps]),
            Message.direction == "out",
            Message.channel == "email",
            Message.sent_at.is_not(None),
        )
        .order_by(Message.sent_at.desc())
    ).first()
    if m is None:
        return None  # a lead's address, but we never wrote to it: not our thread
    return m.lead_id, _thread_for(session, m.lead_id, m.thread_id)
