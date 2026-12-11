"""Unipile client + WhatsApp / LinkedIn / chat-inbox adapters.

Unipile API v2 (new workspaces; no DSN) is ``unipile_v2.UnipileV2Client``: same methods, v2 replies translated
to the v1 shapes read below; ``_client`` picks it when ``UNIPILE_DSN`` is empty.

Ported from the DubiCars client (``dubicars/unipile.py``): same base URL rule
(``https://{UNIPILE_DSN}/api/v1``),
``X-API-KEY`` header, multipart chat start, and an **injectable httpx transport** for tests. Generic: no
DubiCars defaults, no .env loader (settings come from ``AdapterSettings``), no webhook/hosted-link helpers.

API reference (checked 2026-11-08, https://developer.unipile.com):
- Start a chat: ``POST /api/v1/chats`` (multipart: ``account_id``, ``attendees_ids``, ``text``) ->
  ``{"object": "ChatStarted", "chat_id", "message_id"}``. WhatsApp attendee id = digits + ``@s.whatsapp.net``.
- Send in a chat: ``POST /api/v1/chats/{chat_id}/messages`` (multipart ``text``) ->
  ``{"object": "MessageSent", "message_id"}``.
- List chats: ``GET /api/v1/chats?account_id=&limit=&cursor=`` ->
  ``{"object": "ChatList", "items", "cursor"}``.
- List messages: ``GET /api/v1/chats/{chat_id}/messages?limit=&cursor=&after=`` -> ``{"items", "cursor"}``
  (``after`` = ISO timestamp; confirmed from doc mirrors, the reference page itself 404s to fetchers).
- Account: ``GET /api/v1/accounts/{id}`` -> ``sources[].status`` in OK | STOPPED | ERROR | CREDENTIALS |
  PERMISSIONS | CONNECTING (https://developer.unipile.com/reference/accountscontroller_getaccountbyid).
- LinkedIn invitation: ``POST /api/v1/users/invite`` JSON ``{account_id, provider_id, message?}`` (note <= 300
  chars) -> ``{"object": "UserInvitationSent", "invitation_id", "usage"?}``
  (https://developer.unipile.com/reference/userscontroller_adduserbyidentifier). Errors: 401
  ``errors/disconnected_account``; 403 restricted / not subscribed;
  422 ``cannot_resend_yet`` (provider limit),
  ``already_invited_recently``, ``already_connected``, ``cannot_invite_attendee``, ``invalid_recipient``,
  ``limit_exceeded``, ``connection_limit_reached``, ``invalid_account``; 429 with ``retry_after``.
- LinkedIn profile (``linkedin_profile`` capability, ``UnipileProfileReader``; checked 2026-11-10):
  VERIFIED ``GET /api/v1/users/{identifier}?account_id=&linkedin_sections=&notify=`` (``notify`` defaults to
  false; we always send ``false``); identifier = provider id or, for Classic only, the public identifier
  (https://developer.unipile.com/reference/userscontroller_getprofilebyidentifier). VERIFIED response fields
  ``provider_id``, ``public_identifier``, ``first_name``, ``last_name``, ``headline``, ``work_experience[]``
  with ``position``, ``company``, ``start``, ``end`` (+ optional ``current``, ``company_id``), ``summary``.
  UNVERIFIED: the string format of ``start`` / ``end`` (parsed defensively to YYYY-MM).
  VERIFIED ``GET /api/v1/users/{identifier}/posts?account_id=&limit=&cursor=`` (identifier = provider id)
  -> ``{"object": "PostList", "items"}``; items carry ``share_url``, ``text``, ``date``,
  ``parsed_datetime``, ``is_repost``, ``author``
  (https://developer.unipile.com/reference/userscontroller_listallposts). UNVERIFIED: the exact format of
  ``parsed_datetime`` (ISO expected; a post without a readable date keeps no date and is never a hook).
- Limits: https://developer.unipile.com/docs/provider-limits-and-restrictions (see ``*_PLATFORM_LIMIT``).
- LinkedIn InMail (Sales Navigator): the same ``POST /api/v1/chats`` with the LinkedIn options
  ``linkedin[api]=sales_navigator`` and ``linkedin[inmail]=true`` plus an optional ``subject``
  (see ``INMAIL_CHAT_FIELDS``). NOT verified against the live API yet: verify on connect.
- Account limits: ``GET /api/v1/accounts/{id}``: Sales Navigator / Premium shows in
  ``connection_params.im.premiumFeatures`` (field name from doc examples, unverified). InMail credit balance:
  ``GET /api/v1/linkedin/inmail_balance?account_id=`` (``INMAIL_BALANCE_PATH``; path and response shape
  unverified: parsed defensively, and an unreadable balance is reported as unknown = no InMail).

Error mapping (same taxonomy as SMTP):
- 401, 403, account 404, ``invalid_account``, provider limit reached (422 cannot_resend_yet / limit_exceeded /
  connection_limit_reached) -> ``ChannelProblem`` (pause/rest the account)
- invalid recipient and other 4xx -> ``Permanent``; 429 / 503 -> ``Retryable``
- a send (POST) that timed out or died after the request was written, or got 500/502/504 -> ``OutcomeUnknown``
- connection never established (connect error/timeout, pool timeout) -> ``Retryable`` (nothing was sent; it is
  the Unipile API, not the WhatsApp/LinkedIn account, that is unreachable)
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, unquote

import httpx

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
from paralax.adapters.impl._common import AdapterNotConfigured, adapter_settings, json_or_empty
from paralax.domain.normalize import normalize_phone
from paralax.orchestrator.errors import ChannelProblem, OutcomeUnknown, Permanent, Retryable

LIMITS_URL = "https://developer.unipile.com/docs/provider-limits-and-restrictions"
WHATSAPP_PLATFORM_LIMIT: dict[str, Any] = {
    "source": LIMITS_URL,
    "min_seconds_between_messages": 20,  # "avoid intervals shorter than 10-20 seconds"
    "wait_hours_after_connect": 24,  # wait up to 24 h after (re)connecting before outreach
    # no numeric cap published; "fresh accounts can be blocked after only 2-3 new chats"
    "new_chats_per_day": None,
    "note": "keep new-chat creation low; use accounts with real activity history",
}
LINKEDIN_PLATFORM_LIMIT: dict[str, Any] = {
    "source": LIMITS_URL,
    "paid": {"invites_per_day": 80, "invites_per_week": 200, "note_max_chars": 300, "messages_per_day": 100},
    "free": {
        "invites_with_note_per_month": 5,
        "invites_per_week_without_note": 150,
        "note_max_chars": 200,
        "messages_per_day": 100,
    },
    "limit_error": "422 errors/cannot_resend_yet (appears only at the final send step)",
}
# --- InMail / account limits: names below are from Unipile's docs as we know them; verify against live API on
# connect (a wrong name fails safe: no InMail is sent with an unknown balance, and an unknown option makes the
# chat-start request fail with a 4xx -> Permanent, so nothing is sent as a plain message instead).
INMAIL_CHAT_FIELDS: dict[str, str] = {"linkedin[api]": "sales_navigator", "linkedin[inmail]": "true"}
INMAIL_SUBJECT_FIELD = "subject"
INMAIL_BALANCE_PATH = "/linkedin/inmail_balance"
# where premium features may appear in GET /accounts/{id} (first found wins)
PREMIUM_FEATURE_PATHS: tuple[tuple[str, ...], ...] = (
    ("connection_params", "im", "premiumFeatures"),
    ("connection_params", "im", "premium_features"),
    ("connection_params", "premiumFeatures"),
)
# keys an InMail balance response may use, most specific first (Sales Navigator credits are what we spend)
INMAIL_BALANCE_KEYS: tuple[str, ...] = ("sales_navigator", "salesNavigator", "premium", "balance", "credits")

# linkedin_profile: the sections the person card needs (role, tenure, career); full "*" pulls are throttled.
PROFILE_SECTIONS: tuple[str, ...] = ("experience", "about")
POSTS_PER_READ = 10

_LIMIT_TYPES = {"cannot_resend_yet", "limit_exceeded", "connection_limit_reached", "invalid_account"}
_SOURCE_STATUS = {
    "OK": "ok",
    "CONNECTING": "connecting",
    "CREDENTIALS": "needs_reconnect",
    "PERMISSIONS": "permissions",
    "STOPPED": "stopped",
    "ERROR": "error",
}
_STATUS_RANK = ["ok", "connecting", "permissions", "stopped", "needs_reconnect", "error"]

AccountResolver = Callable[[str], str | None]


class UnipileClient:
    def __init__(
        self,
        dsn: str,
        api_key: str,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
        account_resolver: AccountResolver | None = None,
    ) -> None:
        if not dsn or not api_key:
            raise AdapterNotConfigured("UNIPILE_DSN and UNIPILE_API_KEY must be set")
        base = dsn if dsn.startswith("http") else f"https://{dsn}"
        self._resolve = account_resolver
        self._c = httpx.Client(
            base_url=base.rstrip("/") + "/api/v1",
            timeout=timeout,
            transport=transport,
            headers={"X-API-KEY": api_key, "accept": "application/json"},
        )

    # ------------------------------------------------------------ errors

    def _acct(self, ref: str | None) -> str | None:
        if ref and self._resolve:
            return self._resolve(ref) or ref
        return ref

    def _error(self, r: httpx.Response, *, send: bool, account_ref: str | None) -> Exception:
        code = r.status_code
        body = json_or_empty(r)
        etype = str(body.get("type") or "") if isinstance(body, dict) else ""
        short = etype.rsplit("/", 1)[-1]
        what = f"unipile {r.request.method} {r.request.url.path} -> {code} {etype}".strip()
        aid = self._acct(account_ref)
        if code in (401, 403):
            return ChannelProblem(what, account_id=aid)
        if code == 404 and r.request.url.path.rstrip("/").split("/")[-2:-1] == ["accounts"]:
            return ChannelProblem(what, account_id=aid)
        if code == 422 and short in _LIMIT_TYPES:
            return ChannelProblem(what, account_id=aid)
        if code in (429, 503):
            return Retryable(what)
        if code >= 500:
            return OutcomeUnknown(what) if send and code in (500, 502, 504) else Retryable(what)
        return Permanent(what)

    def _request(
        self, method: str, path: str, *, send: bool = False, account_ref: str | None = None, **kw: Any
    ) -> dict[str, Any]:
        try:
            r = self._c.request(method, path, **kw)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            raise Retryable(f"unipile: cannot reach API ({type(exc).__name__})") from exc
        except httpx.TransportError as exc:  # read/write timeout, dropped connection, protocol error
            if send:
                raise OutcomeUnknown(
                    f"unipile: {method} {path} outcome unknown ({type(exc).__name__})"
                ) from exc
            raise Retryable(f"unipile: {type(exc).__name__}") from exc
        if r.status_code >= 400:
            raise self._error(r, send=send, account_ref=account_ref)
        data = json_or_empty(r)
        return data if isinstance(data, dict) else {"items": data}

    # ------------------------------------------------------------ endpoints

    def list_accounts(self) -> list[dict[str, Any]]:
        return self._request("GET", "/accounts").get("items", [])

    def get_account(self, account_id: str) -> dict[str, Any]:
        return self._request("GET", f"/accounts/{account_id}", account_ref=account_id)

    def start_chat(
        self, account_id: str, attendee_id: str, text: str, *, extra: dict[str, str] | None = None
    ) -> dict[str, Any]:
        files = {
            "account_id": (None, account_id),
            "attendees_ids": (None, attendee_id),
            "text": (None, text),
        }
        for k, v in (extra or {}).items():
            files[k] = (None, v)
        return self._request("POST", "/chats", send=True, account_ref=account_id, files=files)

    def inmail_balance(self, account_id: str) -> dict[str, Any]:
        return self._request(
            "GET", INMAIL_BALANCE_PATH, account_ref=account_id, params={"account_id": account_id}
        )

    def send_message(self, chat_id: str, text: str, *, account_ref: str | None = None) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/chats/{chat_id}/messages",
            send=True,
            account_ref=account_ref,
            files={"text": (None, text)},
        )

    def list_chats(self, account_id: str, *, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"account_id": account_id, "limit": limit}
        if cursor:
            params["cursor"] = cursor
        return self._request("GET", "/chats", account_ref=account_id, params=params)

    def list_messages(
        self,
        chat_id: str,
        *,
        after: datetime | None = None,
        limit: int = 50,
        cursor: str | None = None,
        account_id: str | None = None,  # v1 doesn't need it (v2 does: unipile_v2)
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if after is not None:
            params["after"] = after.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        if cursor:
            params["cursor"] = cursor
        return self._request("GET", f"/chats/{chat_id}/messages", params=params)

    def send_invitation(self, account_id: str, provider_id: str, message: str = "") -> dict[str, Any]:
        body: dict[str, Any] = {"account_id": account_id, "provider_id": provider_id}
        if message:
            body["message"] = message
        return self._request("POST", "/users/invite", send=True, account_ref=account_id, json=body)

    def list_relation_requests(
        self, account_id: str, *, type: str = "sent", limit: int = 50, cursor: str | None = None
    ) -> dict[str, Any]:
        raise Permanent("unipile v1: listing sent connection requests is only built for Unipile v2")

    def list_relations(
        self, account_id: str, *, limit: int = 50, cursor: str | None = None
    ) -> dict[str, Any]:
        raise Permanent("unipile v1: listing connections is only built for Unipile v2")

    def get_user(self, identifier: str, account_id: str, *, sections: tuple[str, ...] = ()) -> dict[str, Any]:
        """One LinkedIn profile, ``notify=false`` always (the viewee is never told; decision D1)."""
        params: dict[str, Any] = {"account_id": account_id, "notify": "false"}
        if sections:
            params["linkedin_sections"] = list(sections)
        path = f"/users/{quote(identifier, safe='')}"
        return self._request("GET", path, account_ref=account_id, params=params)

    def list_user_posts(self, identifier: str, account_id: str, *, limit: int = 10) -> dict[str, Any]:
        params: dict[str, Any] = {"account_id": account_id, "limit": max(1, min(int(limit), 100))}
        path = f"/users/{quote(identifier, safe='')}/posts"
        return self._request("GET", path, account_ref=account_id, params=params)

    def close(self) -> None:
        self._c.close()


# ---------------------------------------------------------------- parsing


def _ts(v: Any) -> datetime | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None


def parse_chat(it: dict[str, Any]) -> ChatSummary:
    acct_type = str(it.get("account_type") or "").upper()
    return ChatSummary(
        chat_id=str(it.get("id") or ""),
        account_id=str(it.get("account_id") or ""),
        channel="linkedin" if acct_type == "LINKEDIN" else "whatsapp",
        attendee_provider_id=it.get("attendee_provider_id") or None,
        attendee_handle=it.get("attendee_public_identifier") or None,
        is_group=bool(it.get("type")),  # 0 = one-to-one, 1/2 = group / channel
        name=it.get("name") or None,
        last_activity_at=_ts(it.get("timestamp")),
        unread_count=int(it.get("unread_count") or 0),
    )


def parse_message(it: dict[str, Any], chat_id: str) -> ChatMessage | None:
    sent = _ts(it.get("timestamp"))
    if sent is None or not it.get("id"):
        return None
    return ChatMessage(
        message_id=str(it["id"]),
        chat_id=str(it.get("chat_id") or chat_id),
        sender_id=it.get("sender_id") or None,
        text=it.get("text") or "",
        sent_at=sent,
        is_from_us=bool(it.get("is_sender")),
    )


def _dig(d: Any, path: tuple[str, ...]) -> Any:
    for k in path:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def premium_features(acc: dict[str, Any]) -> list[str] | None:
    """Premium features listed on the account (lower-case), or None if the account doesn't say."""
    for path in PREMIUM_FEATURE_PATHS:
        v = _dig(acc, path)
        if isinstance(v, list):
            return [str(x).strip().lower() for x in v if str(x).strip()]
    return None


def parse_inmail_balance(data: Any) -> int | None:
    """The Sales Navigator InMail credit balance from a balance response, or None if it isn't readable."""
    if isinstance(data, bool):
        return None
    if isinstance(data, int):
        return data if data >= 0 else None
    if not isinstance(data, dict):
        return None
    for key in INMAIL_BALANCE_KEYS:
        if key in data:
            v = data[key]
            if isinstance(v, dict):  # e.g. {"sales_navigator": {"balance": 42}}
                v = next((v[k] for k in ("balance", "credits", "remaining") if k in v), None)
            if isinstance(v, str) and v.strip().isdigit():
                v = int(v.strip())
            if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
                return v
    for nested in ("data", "balance", "inmail"):
        if isinstance(data.get(nested), dict):
            return parse_inmail_balance(data[nested])
    return None


def health_from_account(acc: dict[str, Any]) -> AccountHealth:
    statuses = [str(s.get("status") or "").upper() for s in acc.get("sources") or []]
    if not statuses:
        return AccountHealth(status="error", reason="account has no sources")
    mapped = [_SOURCE_STATUS.get(s, "error") for s in statuses]
    worst = max(mapped, key=_STATUS_RANK.index)
    return AccountHealth(status=worst, reason=",".join(statuses))  # type: ignore[arg-type]


# ---------------------------------------------------------------- adapters


class _Base:
    def __init__(self, client: UnipileClient) -> None:
        self.client = client

    def account_status(self, account_id: str) -> AccountHealth:
        try:
            return health_from_account(self.client.get_account(account_id))
        except ChannelProblem as exc:
            status = "not_found" if " 404" in str(exc) else "disconnected"
            return AccountHealth(status=status, reason=exc.reason)  # type: ignore[arg-type]

    def send_in_chat(self, chat_id: str, text: str, *, account_id: str | None = None) -> ChatSent:
        if not text.strip():
            raise Permanent("empty message")
        res = self.client.send_message(chat_id, text, account_ref=account_id)
        return ChatSent(chat_id=chat_id, message_id=res.get("message_id"))


class UnipileWhatsApp(_Base):
    name = "unipile"
    channel = "whatsapp"

    def start_chat(self, account_id: str, phone: str, text: str) -> ChatSent:
        e164 = normalize_phone(phone)
        if not e164:
            raise Permanent("not a valid phone number")
        if not text.strip():
            raise Permanent("empty message")
        res = self.client.start_chat(account_id, wa_attendee(e164), text)
        if not res.get("chat_id"):
            raise OutcomeUnknown("unipile: chat start returned no chat id")
        return ChatSent(chat_id=str(res["chat_id"]), message_id=res.get("message_id"))

    def platform_limit(self) -> dict[str, Any]:
        return dict(WHATSAPP_PLATFORM_LIMIT)


class UnipileLinkedIn(_Base):
    name = "unipile"
    channel = "linkedin"

    def __init__(self, client: UnipileClient, *, premium: bool = True) -> None:
        super().__init__(client)
        self.premium = premium

    def start_chat(self, account_id: str, attendee_id: str, text: str) -> ChatSent:
        if not attendee_id or not text.strip():
            raise Permanent("attendee and text are required")
        res = self.client.start_chat(account_id, attendee_id, text)
        if not res.get("chat_id"):
            raise OutcomeUnknown("unipile: chat start returned no chat id")
        return ChatSent(chat_id=str(res["chat_id"]), message_id=res.get("message_id"))

    def send_invitation(self, account_id: str, provider_id: str, note: str = "") -> InvitationSent:
        try:
            note = check_linkedin_note(note)
        except ValueError as exc:
            raise Permanent(str(exc)) from exc
        limit = LINKEDIN_PLATFORM_LIMIT["paid" if self.premium else "free"]["note_max_chars"]
        if len(note) > limit:
            raise Permanent(f"LinkedIn note longer than {limit} characters for this account type")
        res = self.client.send_invitation(account_id, provider_id, note)
        if not res.get("invitation_id"):
            raise OutcomeUnknown("unipile: invitation returned no id")
        usage = res.get("usage")
        return InvitationSent(
            invitation_id=str(res["invitation_id"]), usage_percent=float(usage) if usage else None
        )

    def send_inmail(self, account_id: str, attendee_id: str, text: str, *, subject: str = "") -> ChatSent:
        if not attendee_id or not text.strip():
            raise Permanent("attendee and text are required")
        extra = dict(INMAIL_CHAT_FIELDS)
        if subject.strip():
            extra[INMAIL_SUBJECT_FIELD] = subject.strip()
        res = self.client.start_chat(account_id, attendee_id, text, extra=extra)
        if not res.get("chat_id"):
            raise OutcomeUnknown("unipile: InMail returned no chat id")
        return ChatSent(chat_id=str(res["chat_id"]), message_id=res.get("message_id"))

    def account_limits(self, account_id: str) -> dict[str, Any]:
        """Reads the account (and its InMail balance). Unknown values are None, never guessed."""
        acc = self.client.get_account(account_id)
        features = premium_features(acc)
        sales_nav = None if features is None else "sales_navigator" in features
        credits: dict[str, Any] | None = None
        if sales_nav is not False:
            try:
                balance = parse_inmail_balance(self.client.inmail_balance(account_id))
            except Permanent:  # endpoint missing / not available for this account: balance unknown
                balance = None
            if balance is not None:
                credits = {"balance": balance, "reported_at": datetime.now(UTC).isoformat(timespec="seconds")}
        return {"sales_navigator": sales_nav, "premium_features": features or [], "inmail_credits": credits}

    def sent_invitations(
        self, account_id: str, *, limit: int = 50, cursor: str | None = None
    ) -> InvitationPage:
        data = self.client.list_relation_requests(account_id, type="sent", limit=limit, cursor=cursor)
        items = []
        for it in data.get("items") or []:
            user = it.get("user") if isinstance(it.get("user"), dict) else {}
            items.append(
                SentInvitation(
                    invitation_id=str(it.get("id") or ""),
                    provider_id=str(user.get("id") or ""),
                    public_identifier=str(user.get("public_identifier") or "").strip().lower(),
                    message=str(it.get("message") or ""),
                    created_at=_ts(it.get("created_at")),
                )
            )
        return InvitationPage(items=items, cursor=data.get("cursor") or None)

    def relations(self, account_id: str, *, limit: int = 50, cursor: str | None = None) -> RelationPage:
        data = self.client.list_relations(account_id, limit=limit, cursor=cursor)
        items = []
        for it in data.get("items") or []:
            user = it.get("user") if isinstance(it.get("user"), dict) else {}
            items.append(
                Relation(
                    provider_id=str(user.get("id") or it.get("member_id") or ""),
                    public_identifier=str(user.get("public_identifier") or "").strip().lower(),
                    created_at=_ts(it.get("created_at")),
                )
            )
        return RelationPage(items=items, cursor=data.get("cursor") or None)

    def platform_limit(self) -> dict[str, Any]:
        tier = "paid" if self.premium else "free"
        return {"source": LINKEDIN_PLATFORM_LIMIT["source"], "tier": tier, **LINKEDIN_PLATFORM_LIMIT[tier]}


class UnipileChatInbox:
    name = "unipile"

    def __init__(self, client: UnipileClient, *, max_pages: int = 200) -> None:
        self.client, self.max_pages = client, max_pages

    def list_chats(self, account_id: str, *, limit: int = 50, cursor: str | None = None) -> ChatPage:
        data = self.client.list_chats(account_id, limit=limit, cursor=cursor)
        items = [parse_chat(it) for it in data.get("items") or [] if it.get("id")]
        return ChatPage(items=items, cursor=data.get("cursor") or None)

    def snapshot_chat_ids(self, account_id: str) -> list[str]:
        ids: list[str] = []
        cursor: str | None = None
        for _ in range(self.max_pages):
            page = self.list_chats(account_id, limit=100, cursor=cursor)
            ids.extend(c.chat_id for c in page.items)
            if not page.cursor or not page.items:
                return list(dict.fromkeys(ids))
            cursor = page.cursor
        raise Retryable(f"unipile: more than {self.max_pages} pages of chats; snapshot incomplete")

    def list_messages(
        self, chat_id: str, since: datetime | None = None, *, account_id: str | None = None
    ) -> list[ChatMessage]:
        out: list[ChatMessage] = []
        cursor: str | None = None
        for _ in range(self.max_pages):
            data = self.client.list_messages(
                chat_id, after=since, limit=100, cursor=cursor, account_id=account_id
            )
            out.extend(m for it in data.get("items") or [] if (m := parse_message(it, chat_id)))
            cursor = data.get("cursor") or None
            if not cursor or not data.get("items"):
                break
        if since is not None:
            cut = since.astimezone(UTC)
            out = [m for m in out if m.sent_at > cut]
        return sorted({m.message_id: m for m in out}.values(), key=lambda m: m.sent_at)


_SLUG_RE = re.compile(r"linkedin\.com/(?:in|sales/lead|sales/people)/([^/?#,]+)", re.I)


def profile_identifier(profile_ref: str) -> str:
    """A LinkedIn profile URL -> its public identifier; a provider id (``ACo...``) or bare slug as given."""
    ref = (profile_ref or "").strip()
    m = _SLUG_RE.search(ref)
    return unquote(m.group(1)) if m else ref.rstrip("/")


def _ym(v: Any) -> str:
    """Unipile ``start``/``end`` (format unverified: ISO, "1/2020", "2020", {"year","month"}) -> YYYY-MM."""
    if isinstance(v, dict):
        y, mo = v.get("year"), v.get("month") or 1
        return f"{int(y):04d}-{int(mo):02d}" if y else ""
    s = str(v or "").strip()
    if not s:
        return ""
    m = re.match(r"^(\d{4})-(\d{1,2})", s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}"
    m = re.match(r"^(\d{1,2})/(\d{4})$", s)
    if m:
        return f"{m.group(2)}-{int(m.group(1)):02d}"
    m = re.match(r"^(\d{4})$", s)
    return f"{m.group(1)}-01" if m else ""


def parse_profile(user: dict[str, Any], posts: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Unipile user + posts -> the reader shape the Person Profiler and Contact Finder read
    (``rules.profile_sources``): name, headline, provider_id, current_positions, work_experience, posts."""
    work = []
    for w in user.get("work_experience") or []:
        if not isinstance(w, dict):
            continue
        current = bool(w.get("current")) if "current" in w else not w.get("end")
        work.append(
            {
                "company": str(w.get("company") or ""),
                "title": str(w.get("position") or w.get("title") or ""),
                "start": _ym(w.get("start")),
                "end": _ym(w.get("end")),
                "current": current,
                "company_id": str(w.get("company_id") or ""),
            }
        )
    first, last = str(user.get("first_name") or ""), str(user.get("last_name") or "")
    out_posts = []
    for p in posts or []:
        if not isinstance(p, dict):
            continue
        out_posts.append(
            {
                "url": str(p.get("share_url") or "").strip(),
                "date": str(p.get("parsed_datetime") or "").strip() or None,
                "kind": "reshare" if p.get("is_repost") else "authored",
                "text": str(p.get("text") or ""),
            }
        )
    return {
        "provider_id": str(user.get("provider_id") or ""),
        "public_identifier": str(user.get("public_identifier") or ""),
        "first_name": first,
        "last_name": last,
        "name": " ".join(x for x in (first, last) if x),
        "headline": str(user.get("headline") or ""),
        "summary": str(user.get("summary") or ""),
        "current_positions": [w for w in work if w["current"]],
        "work_experience": work,
        "posts": out_posts,
    }


class UnipileProfileReader:
    """``linkedin_profile`` through Unipile: one profile (+ its recent posts) per call, ``notify=false``.

    Never handed out bare: the registry wraps it in ``BudgetedProfileReader`` (50 reads a day per account,
    Sales Navigator gap stated, approved targets only; D1, G1, G2), and one reservation covers the profile and
    its posts. ``account_id`` is the Unipile account id the budget reserved. A failed posts call keeps the
    profile (posts are optional for a card)."""

    name = "unipile"

    def __init__(self, client: UnipileClient, *, posts_limit: int = POSTS_PER_READ) -> None:
        self.client, self.posts_limit = client, posts_limit

    def read_profile(self, account_id: str, profile_ref: str) -> dict[str, Any]:
        ident = profile_identifier(profile_ref)
        if not ident or not account_id:
            raise Permanent("unipile: a profile read needs an account and a profile reference")
        user = self.client.get_user(ident, account_id, sections=PROFILE_SECTIONS)
        posts: list[dict[str, Any]] = []
        pid = str(user.get("provider_id") or "")
        if self.posts_limit > 0 and pid:
            try:
                page = self.client.list_user_posts(pid, account_id, limit=self.posts_limit)
                posts = list(page.get("items") or [])
            except (Permanent, Retryable):
                posts = []
        out = parse_profile(user, posts)
        out["profile_ref"] = profile_ref
        return out


def _client(ctx: Any) -> UnipileClient:
    """v1 when ``UNIPILE_DSN`` is set (older workspaces); v2 (``api.unipile.com/v2``, no DSN) otherwise."""
    s = adapter_settings()
    key = s.unipile_api_key.get_secret_value()
    if not s.unipile_dsn.strip():
        from paralax.adapters.impl.unipile_v2 import UnipileV2Client

        return UnipileV2Client(key)
    return UnipileClient(s.unipile_dsn, key)


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("whatsapp_sender", "unipile", lambda ctx: UnipileWhatsApp(_client(ctx)))
register_impl(
    "linkedin_sender",
    "unipile",
    lambda ctx: UnipileLinkedIn(_client(ctx), premium=bool(ctx.config.get("premium", True))),
)
register_impl("chat_inbox", "unipile", lambda ctx: UnipileChatInbox(_client(ctx)))
# wrapped by the registry in BudgetedProfileReader (50/day per account, Sales Navigator gap, notify false)
register_impl(
    "linkedin_profile",
    "unipile",
    lambda ctx: UnipileProfileReader(
        _client(ctx), posts_limit=int((ctx.config or {}).get("posts_limit", POSTS_PER_READ))
    ),
)
