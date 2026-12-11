"""In-memory WhatsApp/LinkedIn provider (one object implements whatsapp_sender, linkedin_sender, chat_inbox).

Mirrors Unipile semantics that matter to us: one chat per (account, attendee), chat ids are opaque strings,
pre-existing chats can be seeded (e.g. DubiCars dealer chats on a shared account), and errors can be injected.
"""

from __future__ import annotations

import itertools
from datetime import UTC, datetime, timedelta
from typing import Any

from paralax.adapters.capabilities.chat import (
    AccountHealth,
    ChatMessage,
    ChatPage,
    ChatSent,
    ChatSummary,
    InvitationPage,
    InvitationSent,
    Relation,
    RelationPage,
    SentInvitation,
    check_linkedin_note,
    wa_attendee,
)
from paralax.domain.normalize import normalize_phone
from paralax.orchestrator.errors import ChannelProblem, Permanent

_ids = itertools.count(1)


class FakeChatProvider:
    name = "fake"

    def __init__(self, *, channel: str = "whatsapp", now: datetime | None = None) -> None:
        self.channel = channel
        self.now = now or datetime(2026, 11, 9, 8, 0, tzinfo=UTC)
        self.accounts: dict[str, str] = {}  # account id -> source status (OK, CREDENTIALS ...)
        self.chats: dict[str, ChatSummary] = {}
        self.messages: dict[str, list[ChatMessage]] = {}
        self.invitations: list[tuple[str, str, str]] = []
        self.videos: list[tuple[str, str, int, str]] = []  # (account, target, bytes, caption)
        self.inmails: list[tuple[str, str, str, str]] = []  # (account, attendee, subject, text)
        # account id -> what account_limits reports (tests set it); default: Sales Navigator, 10 credits
        self.limits: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, str]] = []  # (method, account or chat id): every provider call, in order
        self.fail_next: Exception | None = None
        # LinkedIn profile lookups (send-only campaigns): profile key or slug -> what LinkedIn would say;
        # None = not found. Anyone not listed is found, not connected, with an id derived from the slug.
        self.profiles: dict[str, dict[str, Any] | None] = {}
        # connection requests still waiting (account -> list, oldest first) and connections (account -> list,
        # most recent first): what the acceptance poll lists (owner, 12 Dec 2026)
        self.pending: dict[str, list[SentInvitation]] = {}
        self.connections: dict[str, list[Relation]] = {}

    # ------------------------------------------------------------ test helpers

    def lookup_user(self, identifier: str, account_id: str) -> dict[str, Any]:
        """One LinkedIn profile as the send-only step reads it (provider id + relationship to our account)."""
        from paralax.orchestrator.errors import Permanent

        self.calls.append(("lookup_user", account_id))
        self._check(account_id)
        key = (identifier or "").strip().rstrip("/")
        slug = key.split("/in/")[-1] if "/in/" in key else key
        for k in (key, slug):
            if k in self.profiles:
                found = self.profiles[k]
                if found is None:
                    raise Permanent("fake: profile not found (404)")
                return {"provider_id": f"ACoAA-{slug}", **found}
        return {"provider_id": f"ACoAA-{slug}", "public_identifier": slug, "network_distance": "SECOND"}

    def add_account(self, account_id: str, status: str = "OK") -> None:
        self.accounts[account_id] = status

    def seed_chat(
        self,
        account_id: str,
        attendee: str,
        *,
        text: str = "",
        from_us: bool = False,
        chat_id: str | None = None,
    ) -> ChatSummary:
        cid = chat_id or f"chat-{next(_ids)}"
        chat = ChatSummary(
            chat_id=cid, account_id=account_id, channel=self.channel, attendee_provider_id=attendee
        )
        self.chats[cid] = chat
        if text:
            self._add_msg(cid, text, from_us=from_us, sender=None if from_us else attendee)
        return chat

    def receive(self, chat_id: str, text: str) -> ChatMessage:
        chat = self.chats[chat_id]
        return self._add_msg(chat_id, text, from_us=False, sender=chat.attendee_provider_id)

    def _add_msg(self, chat_id: str, text: str, *, from_us: bool, sender: str | None) -> ChatMessage:
        self.now = self.now + timedelta(seconds=1)  # strictly increasing message times
        m = ChatMessage(
            message_id=f"msg-{next(_ids)}",
            chat_id=chat_id,
            sender_id=sender,
            text=text,
            sent_at=self.now,
            is_from_us=from_us,
        )
        self.messages.setdefault(chat_id, []).append(m)
        return m

    def _check(self, account_id: str | None) -> None:
        if self.fail_next is not None:
            exc, self.fail_next = self.fail_next, None
            raise exc
        if account_id is not None and self.accounts.get(account_id, "OK") != "OK":
            raise ChannelProblem(
                f"account {account_id} is {self.accounts[account_id]}", account_id=account_id
            )

    # ------------------------------------------------------------ senders

    def start_chat(self, account_id: str, attendee: str, text: str) -> ChatSent:
        self.calls.append(("start_chat", account_id))
        self._check(account_id)
        if not text.strip():
            raise Permanent("empty message")
        if self.channel == "whatsapp":
            e164 = normalize_phone(attendee)
            if not e164:
                raise Permanent("not a valid phone number")
            attendee = wa_attendee(e164)
        existing = next(
            (
                c
                for c in self.chats.values()
                if c.account_id == account_id and c.attendee_provider_id == attendee
            ),
            None,
        )
        chat = existing or self.seed_chat(account_id, attendee)
        m = self._add_msg(chat.chat_id, text, from_us=True, sender=None)
        return ChatSent(chat_id=chat.chat_id, message_id=m.message_id)

    def send_in_chat(self, chat_id: str, text: str, *, account_id: str | None = None) -> ChatSent:
        self.calls.append(("send_in_chat", chat_id))
        self._check(account_id)
        if chat_id not in self.chats:
            raise Permanent("unknown chat")
        if not text.strip():
            raise Permanent("empty message")
        m = self._add_msg(chat_id, text, from_us=True, sender=None)
        return ChatSent(chat_id=chat_id, message_id=m.message_id)

    def start_chat_video(self, account_id: str, attendee: str, video: bytes, caption: str) -> ChatSent:
        self.videos.append((account_id, attendee, len(video), caption))
        return self.start_chat(account_id, attendee, caption or "(video)")

    def send_video_in_chat(
        self, chat_id: str, video: bytes, caption: str, *, account_id: str | None = None
    ) -> ChatSent:
        self.videos.append((account_id or "", chat_id, len(video), caption))
        return self.send_in_chat(chat_id, caption or "(video)", account_id=account_id)

    def send_invitation(self, account_id: str, provider_id: str, note: str = "") -> InvitationSent:
        self.calls.append(("send_invitation", account_id))
        self._check(account_id)
        try:
            note = check_linkedin_note(note)
        except ValueError as exc:
            raise Permanent(str(exc)) from exc
        self.invitations.append((account_id, provider_id, note))
        inv = SentInvitation(
            invitation_id=f"SENT_{next(_ids)}",
            provider_id=provider_id,
            public_identifier=(
                provider_id.removeprefix("ACoAA-").lower() if provider_id.startswith("ACoAA-") else ""
            ),
            message=note,
            created_at=self.now,
        )
        self.pending.setdefault(account_id, []).append(inv)
        return InvitationSent(invitation_id=inv.invitation_id)

    # ------------------------------------------------------------ connection requests: test helpers

    def add_pending(self, account_id: str, provider_id: str, public_identifier: str = "", **kw: Any) -> None:
        """A request sent outside this fake (e.g. from the laptop) that is still waiting."""
        self.pending.setdefault(account_id, []).append(
            SentInvitation(
                invitation_id=f"SENT_{next(_ids)}",
                provider_id=provider_id,
                public_identifier=public_identifier.lower(),
                created_at=kw.get("created_at", self.now),
            )
        )

    def _take_pending(self, account_id: str, who: str) -> SentInvitation | None:
        rows = self.pending.get(account_id, [])
        for i, inv in enumerate(rows):
            if who in (inv.provider_id, inv.public_identifier):
                return rows.pop(i)
        return None

    def accept(self, account_id: str, who: str, *, at: datetime | None = None, dated: bool = True) -> None:
        """``who`` (member id or slug) accepted: the request leaves the pending list, a connection appears."""
        inv = self._take_pending(account_id, who)
        pid = inv.provider_id if inv else who
        slug = inv.public_identifier if inv else ""
        when = (at or self.now) if dated else None
        rel = Relation(provider_id=pid, public_identifier=slug, created_at=when)
        self.connections.setdefault(account_id, []).insert(0, rel)

    def decline(self, account_id: str, who: str) -> None:
        """Declined, ignored-and-expired or withdrawn: gone from pending, no connection."""
        self._take_pending(account_id, who)

    def add_connection(
        self, account_id: str, provider_id: str, public_identifier: str = "", **kw: Any
    ) -> None:
        self.connections.setdefault(account_id, []).append(
            Relation(
                provider_id=provider_id,
                public_identifier=public_identifier.lower(),
                created_at=kw.get("created_at"),
            )
        )

    def sent_invitations(
        self, account_id: str, *, limit: int = 50, cursor: str | None = None
    ) -> InvitationPage:
        self.calls.append(("sent_invitations", account_id))
        self._check(account_id)
        rows = list(reversed(self.pending.get(account_id, [])))  # newest first, as LinkedIn lists them
        start = int(cursor or 0)
        nxt = start + limit
        return InvitationPage(items=rows[start:nxt], cursor=str(nxt) if nxt < len(rows) else None)

    def relations(self, account_id: str, *, limit: int = 50, cursor: str | None = None) -> RelationPage:
        self.calls.append(("relations", account_id))
        self._check(account_id)
        rows = self.connections.get(account_id, [])
        start = int(cursor or 0)
        nxt = start + limit
        return RelationPage(items=rows[start:nxt], cursor=str(nxt) if nxt < len(rows) else None)

    def send_inmail(self, account_id: str, attendee_id: str, text: str, *, subject: str = "") -> ChatSent:
        self.calls.append(("send_inmail", account_id))
        self._check(account_id)
        if not attendee_id or not text.strip():
            raise Permanent("attendee and text are required")
        credits = (self.account_limits(account_id).get("inmail_credits") or {}).get("balance")
        if isinstance(credits, int) and credits <= 0:
            raise Permanent("no InMail credits left")
        chat = self.seed_chat(account_id, attendee_id)  # an InMail is always a new conversation
        m = self._add_msg(chat.chat_id, text, from_us=True, sender=None)
        self.inmails.append((account_id, attendee_id, subject, text))
        if isinstance(credits, int):
            rec = self.limits.setdefault(account_id, self.account_limits(account_id))
            rec["inmail_credits"] = {**rec["inmail_credits"], "balance": credits - 1}
        return ChatSent(chat_id=chat.chat_id, message_id=m.message_id)

    def account_limits(self, account_id: str) -> dict[str, Any]:
        if account_id in self.limits:
            return self.limits[account_id]
        if self.channel != "linkedin":
            return {}
        return {
            "sales_navigator": True,
            "premium_features": ["sales_navigator"],
            "inmail_credits": {"balance": 10, "reported_at": self.now.isoformat()},
        }

    def account_status(self, account_id: str) -> AccountHealth:
        if account_id not in self.accounts:
            return AccountHealth(status="not_found", reason="unknown account")
        st = self.accounts[account_id]
        mapping = {
            "OK": "ok",
            "CREDENTIALS": "needs_reconnect",
            "CONNECTING": "connecting",
            "STOPPED": "stopped",
        }
        return AccountHealth(status=mapping.get(st, "error"), reason=st)  # type: ignore[arg-type]

    def platform_limit(self) -> dict[str, Any]:
        if self.channel == "linkedin":
            return {"tier": "paid", "invites_per_day": 80, "invites_per_week": 200, "note_max_chars": 300}
        return {"min_seconds_between_messages": 20, "new_chats_per_day": None}

    # ------------------------------------------------------------ inbox

    def list_chats(self, account_id: str, *, limit: int = 50, cursor: str | None = None) -> ChatPage:
        self._check(None)
        mine = [c for c in self.chats.values() if c.account_id == account_id]
        start = int(cursor or 0)
        chunk = mine[start : start + limit]
        nxt = start + limit
        return ChatPage(items=chunk, cursor=str(nxt) if nxt < len(mine) else None)

    def snapshot_chat_ids(self, account_id: str) -> list[str]:
        ids, cursor = [], None
        while True:
            page = self.list_chats(account_id, limit=50, cursor=cursor)
            ids += [c.chat_id for c in page.items]
            if not page.cursor:
                return ids
            cursor = page.cursor

    def list_messages(
        self, chat_id: str, since: datetime | None = None, *, account_id: str | None = None
    ) -> list[ChatMessage]:
        self._check(None)
        rows = self.messages.get(chat_id, [])
        if since is not None:
            rows = [m for m in rows if m.sent_at > since]
        return sorted(rows, key=lambda m: m.sent_at)


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("whatsapp_sender", "fake", lambda ctx: FakeChatProvider(channel="whatsapp"))
register_impl("linkedin_sender", "fake", lambda ctx: FakeChatProvider(channel="linkedin"))
register_impl(
    "chat_inbox", "fake", lambda ctx: FakeChatProvider(channel=ctx.config.get("channel", "whatsapp"))
)
