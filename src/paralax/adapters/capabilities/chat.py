"""Chat capabilities (WhatsApp, LinkedIn) and the shared-account rule.

Capabilities: ``whatsapp_sender``, ``linkedin_sender`` and ``chat_inbox``
(one Unipile account can carry both).

**Shared-account rule** (decision: the Unipile account and WhatsApp number also carry DubiCars dealer chats):
- ``snapshot_foreign_threads`` runs on first connect: every chat already on the account that is not one of our
  threads is recorded in ``foreign_threads``, so it can never be adopted later.
- ``filter_inbound`` keeps a chat ONLY if
  1. its chat id is in our ``threads`` table for that channel, or
  2. its (1:1) attendee equals one of our leads' contact points AND we have sent to that contact point on this
     channel (from this provider account, when the chat says which) - i.e. we started it.
  A chat recorded as foreign is dropped even if its attendee later becomes a lead. Group chats are dropped.
  Everything else is dropped: not stored, not classified, never answered.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field, field_validator

from paralax.domain.normalize import normalize_linkedin, normalize_phone

ChatChannel = Literal["whatsapp", "linkedin"]
WA_SUFFIX = "@s.whatsapp.net"


class ChatSent(BaseModel):
    chat_id: str
    message_id: str | None = None


class InvitationSent(BaseModel):
    invitation_id: str
    usage_percent: float | None = None  # Unipile reports provider-limit usage at 50/75/90/95 %


class ChatSummary(BaseModel):
    chat_id: str
    account_id: str = ""  # provider account ref (SendingAccount.provider_account_ref)
    channel: ChatChannel
    attendee_provider_id: str | None = None
    attendee_handle: str | None = None  # LinkedIn public identifier, if known
    is_group: bool = False
    name: str | None = None
    last_activity_at: datetime | None = None
    unread_count: int = 0

    @property
    def attendee_phone(self) -> str | None:
        if self.channel != "whatsapp" or not self.attendee_provider_id:
            return None
        digits = "".join(ch for ch in self.attendee_provider_id.split("@")[0] if ch.isdigit())
        return normalize_phone("+" + digits) if digits else None


class ChatPage(BaseModel):
    items: list[ChatSummary] = Field(default_factory=list)
    cursor: str | None = None


class ChatMessage(BaseModel):
    message_id: str
    chat_id: str
    sender_id: str | None = None
    text: str = ""
    sent_at: datetime
    is_from_us: bool = False

    @field_validator("sent_at")
    @classmethod
    def _utc(cls, v: datetime) -> datetime:
        return v.replace(tzinfo=UTC) if v.tzinfo is None else v.astimezone(UTC)


AccountStatus = Literal[
    "ok", "connecting", "needs_reconnect", "permissions", "stopped", "error", "disconnected", "not_found"
]


REACHOUT_TIMELOCK = "reachout_timelock"  # WhatsApp restricts NEW contacts; existing chats still work (WAHA)


class AccountHealth(BaseModel):
    status: AccountStatus
    reason: str = ""
    # when the reason is time-bound (e.g. REACHOUT_TIMELOCK): when it ends, if the provider says
    until: datetime | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"


@runtime_checkable
class WhatsAppSender(Protocol):
    def start_chat(self, account_id: str, phone: str, text: str) -> ChatSent: ...
    def send_in_chat(self, chat_id: str, text: str, *, account_id: str | None = None) -> ChatSent: ...
    def account_status(self, account_id: str) -> AccountHealth: ...
    def platform_limit(self) -> dict[str, Any]: ...


@runtime_checkable
class LinkedInSender(Protocol):
    def start_chat(self, account_id: str, attendee_id: str, text: str) -> ChatSent: ...
    def send_in_chat(self, chat_id: str, text: str, *, account_id: str | None = None) -> ChatSent: ...
    def send_invitation(self, account_id: str, provider_id: str, note: str = "") -> InvitationSent: ...
    def send_inmail(self, account_id: str, attendee_id: str, text: str, *, subject: str = "") -> ChatSent:
        """Sales Navigator InMail to a non-connection (starts a new conversation)."""
        ...

    def account_status(self, account_id: str) -> AccountHealth: ...
    def platform_limit(self) -> dict[str, Any]: ...
    def account_limits(self, account_id: str) -> dict[str, Any]:
        """What is knowable about THIS account: ``{"sales_navigator": bool | None, "premium_features": [...],
        "inmail_credits": {"balance": int, "reported_at": iso} | None}``. None = unknown (fail closed)."""
        ...


class SentInvitation(BaseModel):
    """A connection request from our account still waiting for an answer (owner, 12 Dec 2026)."""

    invitation_id: str
    provider_id: str = ""  # the invited person's LinkedIn member id (ACoAA...)
    public_identifier: str = ""  # their profile slug, lower-case
    message: str = ""
    created_at: datetime | None = None

    @field_validator("created_at")
    @classmethod
    def _utc(cls, v: datetime | None) -> datetime | None:
        if v is None:
            return None
        return v.replace(tzinfo=UTC) if v.tzinfo is None else v.astimezone(UTC)


class Relation(BaseModel):
    """A first-degree connection of our account. ``created_at`` is when the connection was made, if known."""

    provider_id: str = ""
    public_identifier: str = ""
    created_at: datetime | None = None

    @field_validator("created_at")
    @classmethod
    def _utc(cls, v: datetime | None) -> datetime | None:
        if v is None:
            return None
        return v.replace(tzinfo=UTC) if v.tzinfo is None else v.astimezone(UTC)


class InvitationPage(BaseModel):
    items: list[SentInvitation] = Field(default_factory=list)
    cursor: str | None = None


class RelationPage(BaseModel):
    items: list[Relation] = Field(default_factory=list)  # most recent connections first
    cursor: str | None = None


@runtime_checkable
class LinkedInRelations(Protocol):
    """Cheap list calls to see which connection requests were accepted, without reading anyone's profile
    (owner, 12 Dec 2026). Implemented by the ``linkedin_sender`` adapters."""

    def sent_invitations(
        self, account_id: str, *, limit: int = 50, cursor: str | None = None
    ) -> InvitationPage: ...

    def relations(self, account_id: str, *, limit: int = 50, cursor: str | None = None) -> RelationPage: ...


@runtime_checkable
class ChatInbox(Protocol):
    def list_chats(self, account_id: str, *, limit: int = 50, cursor: str | None = None) -> ChatPage: ...
    def list_messages(
        self, chat_id: str, since: datetime | None = None, *, account_id: str | None = None
    ) -> list[ChatMessage]:
        """``account_id``: the provider account the chat is on (needed by WAHA and Unipile v2)."""
        ...

    def snapshot_chat_ids(self, account_id: str) -> list[str]:
        """Every chat id currently on the account (all pages)."""
        ...


def wa_attendee(phone: str) -> str:
    return "".join(ch for ch in phone if ch.isdigit()) + WA_SUFFIX


LINKEDIN_NOTE_MAX = 300


def check_linkedin_note(note: str) -> str:
    """Locked rule: connection notes carry no link (and fit the platform limit). Raises ValueError."""
    n = (note or "").strip()
    if len(n) > LINKEDIN_NOTE_MAX:
        raise ValueError(f"LinkedIn note longer than {LINKEDIN_NOTE_MAX} characters")
    low = n.lower()
    if "http://" in low or "https://" in low or "www." in low:
        raise ValueError("LinkedIn note must not contain a link")
    return n


# ---------------------------------------------------------------- shared-account rule (DB)


class ChatMatch(BaseModel):
    chat: ChatSummary
    lead_id: str
    thread_id: str | None = None
    matched_by: Literal["thread", "contact_point"]


def snapshot_foreign_threads(
    session: Any,
    account: Any,
    inbox: ChatInbox,
    *,
    note: str = "existed on the shared account at first connect",
    clock: Any = None,
) -> list[str]:
    """Record every chat on ``account`` that is not one of our threads as foreign. Returns those chat ids.

    Idempotent; call it when the account is first connected (before any send or inbound processing).
    """
    from sqlalchemy import select

    from paralax.db.models import ForeignThread, Thread

    attendees: dict[str, str] = {}
    chat_ids: list[str] = []
    if hasattr(inbox, "list_chats"):
        # page through the chat list so we also learn who each existing chat is with
        cursor: str | None = None
        for _ in range(1000):
            page = inbox.list_chats(account.provider_account_ref, limit=100, cursor=cursor)
            for chat in page.items:
                chat_ids.append(chat.chat_id)
                vals = [] if chat.is_group else _contact_values(chat)
                if vals:
                    attendees[chat.chat_id] = vals[0]
            cursor = page.cursor
            if not cursor or not page.items:
                break
    else:
        chat_ids = list(inbox.snapshot_chat_ids(account.provider_account_ref))
    chat_ids = list(dict.fromkeys(chat_ids))
    stamp = (clock.now() if clock else datetime.now(UTC)).isoformat(timespec="seconds")
    if not chat_ids:
        # an empty account is still "snapshotted": otherwise our own first chats would later look foreign
        account.health = {**(account.health or {}), "foreign_snapshot_at": stamp, "foreign_snapshot_count": 0}
        session.flush()
        return []
    ours = set(
        session.scalars(
            select(Thread.provider_thread_id).where(
                Thread.channel == account.channel, Thread.provider_thread_id.in_(chat_ids)
            )
        )
    )
    already = set(
        session.scalars(
            select(ForeignThread.provider_thread_id).where(
                ForeignThread.channel == account.channel, ForeignThread.provider_thread_id.in_(chat_ids)
            )
        )
    )
    foreign: list[str] = []
    for cid in chat_ids:
        if cid in ours:
            continue
        foreign.append(cid)
        if cid not in already:
            session.add(
                ForeignThread(
                    channel=account.channel,
                    provider_account_ref=account.provider_account_ref,
                    provider_thread_id=cid,
                    note=note,
                    attendee_value=attendees.get(cid, ""),
                )
            )
    account.health = {
        **(account.health or {}),
        "foreign_snapshot_at": stamp,
        "foreign_snapshot_count": len(foreign),
    }
    session.flush()
    return foreign


def _contact_values(chat: ChatSummary) -> list[str]:
    if chat.channel == "whatsapp":
        p = chat.attendee_phone
        return [p] if p else []
    vals = [v for v in [chat.attendee_provider_id] if v]
    if chat.attendee_handle:
        h = normalize_linkedin(chat.attendee_handle)
        if h:
            vals.append(h)
    return vals


def filter_inbound(session: Any, chats: list[ChatSummary]) -> list[ChatMatch]:
    """Only chats that are ours (see module docstring). Everything else is dropped."""
    from sqlalchemy import or_, select

    from paralax.db.models import ContactPoint, ForeignThread, Message, SendingAccount, Thread

    out: list[ChatMatch] = []
    for chat in chats:
        if chat.is_group or not chat.chat_id:
            continue
        foreign = session.scalars(
            select(ForeignThread.id).where(
                ForeignThread.channel == chat.channel, ForeignThread.provider_thread_id == chat.chat_id
            )
        ).first()
        if foreign is not None:
            continue
        thread = session.scalars(
            select(Thread).where(Thread.channel == chat.channel, Thread.provider_thread_id == chat.chat_id)
        ).first()
        if thread is not None:
            out.append(ChatMatch(chat=chat, lead_id=thread.lead_id, thread_id=thread.id, matched_by="thread"))
            continue
        values = _contact_values(chat)
        if not values:
            continue
        cp_ids = list(
            session.scalars(
                select(ContactPoint.id).where(
                    ContactPoint.channel == chat.channel,
                    or_(ContactPoint.value_normalized.in_(values), ContactPoint.provider_ref.in_(values)),
                    ContactPoint.erased_at.is_(None),
                )
            )
        )
        if not cp_ids:
            continue
        q = select(Message).where(
            Message.contact_point_id.in_(cp_ids),
            Message.direction == "out",
            Message.channel == chat.channel,
            Message.sent_at.is_not(None),
        )
        if chat.account_id:
            q = q.join(SendingAccount, SendingAccount.id == Message.sending_account_id).where(
                SendingAccount.provider_account_ref == chat.account_id
            )
        sent = session.scalars(q.order_by(Message.sent_at.desc())).first()
        if sent is None:
            continue  # a lead's number/profile, but we never started a chat with it from this account
        out.append(
            ChatMatch(chat=chat, lead_id=sent.lead_id, thread_id=sent.thread_id, matched_by="contact_point")
        )
    return out
