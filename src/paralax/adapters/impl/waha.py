"""WAHA (self-hosted WhatsApp HTTP API) client + WhatsApp sender / chat-inbox adapter.

Owner decision 10 Nov 2026: WhatsApp runs on WAHA (github.com/devlikeapro/waha, Apache-2.0, Docker on our own
machine, ``deploy/waha/docker-compose.yml``). Engine GOWS by default (NOWEB allowed, WEBJS switchable via
``WAHA_ENGINE``; the engine is chosen by the WAHA container's ``WHATSAPP_DEFAULT_ENGINE``). Unipile stays as
an alternative WhatsApp adapter; LinkedIn stays on Unipile; the in-memory fake stays for tests.

One WAHA **session** per Paralax number: ``SendingAccount.provider = "waha"`` and
``SendingAccount.provider_account_ref`` = the session name (``session_name_for``).

Settings (``.env``, never in code): ``WAHA_BASE_URL`` (default http://localhost:3000), ``WAHA_API_KEY`` (sent
as the ``X-Api-Key`` header), ``WAHA_ENGINE`` (GOWS | NOWEB | WEBJS), ``WAHA_WEBHOOK_URL``,
``WAHA_WEBHOOK_SECRET`` (the HMAC key; verified in ``web/routes/webhooks.py``). Missing base URL or API key ->
``AdapterNotConfigured``.

API reference (checked 10 Nov 2026 against waha.devlike.pro/docs; each path is a constant below):
- Sessions: ``POST /api/sessions`` {name, start, config}; ``POST /api/sessions/{s}/start|stop|logout``; ``GET
  /api/sessions/{s}`` -> ``status`` in STOPPED | STARTING | SCAN_QR_CODE | PASSKEY_REQUIRED |
  PASSKEY_CONFIRMATION_REQUIRED | WORKING | FAILED; ``GET /api/sessions`` lists them.
- Auth: ``GET /api/{s}/auth/qr?format=image`` (PNG; the QR rotates every 20-60 s, up to 6 times); ``POST
  /api/{s}/auth/request-code`` {phoneNumber} -> {code} (pairing code).
- Reach-out timelock (2026.7): ``GET /api/sessions/{s}/timelock`` -> {isActive, timeEnforcementEnds (unix s),
  enforcementType}. The session stays WORKING; sends to NEW contacts fail ("server returned error 463").
  WAHA's docs: do NOT restart, log out or re-pair because of it.
- Send text: ``POST /api/sendText`` {session, chatId, text}; chatId = digits without "+" + ``@c.us``. The
  response shape is not documented: the message id is read defensively (``id`` / ``id._serialized`` /
  ``key.id``).
- Chats: ``GET /api/{s}/chats?limit=&offset=``. Group ids end in ``@g.us``.
- Messages: ``GET /api/{s}/chats/{chatId}/messages`` with ``limit``, ``offset``, ``downloadMedia=false`` and
  ``filter.timestamp.gte`` -> [{id, timestamp, from, fromMe, body}].
- Number check: ``GET /api/contacts/check-exists?phone=&session=`` -> {numberExists, chatId, pn?}. READ ONLY.
- LID -> phone (``LID_LOOKUP_PATH``): NOT verified in WAHA's docs. Used only to match a reply that arrives
  from a ``@lid`` chat id to the number we wrote to; if it fails, the chat stays unmatched (dropped: fail
  closed).

Error mapping (mirrors ``unipile.py``):
- 401 / 403 (bad key), session 404, 422 (session not WORKING), a send refused with WhatsApp error 463
  (reach-out timelock) -> ``ChannelProblem`` (pause/rest the account; nothing was sent)
- other 4xx -> ``Permanent``; 429 / 503 -> ``Retryable``
- a send (POST) that timed out after the request was written, or got 500 / 502 / 504 -> ``OutcomeUnknown``
- connection never established -> ``Retryable`` (the WAHA server is unreachable; nothing was sent)
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx

from paralax.adapters.capabilities.chat import (
    REACHOUT_TIMELOCK,
    AccountHealth,
    ChatMessage,
    ChatPage,
    ChatSent,
    ChatSummary,
)
from paralax.adapters.impl._common import AdapterNotConfigured, adapter_settings, json_or_empty
from paralax.domain.normalize import normalize_phone
from paralax.orchestrator.errors import ChannelProblem, OutcomeUnknown, Permanent, Retryable

# ---------------------------------------------------------------- endpoint paths (verified unless noted)
SESSIONS_PATH = "/api/sessions"
SESSION_PATH = "/api/sessions/{session}"
SESSION_START_PATH = "/api/sessions/{session}/start"
SESSION_STOP_PATH = "/api/sessions/{session}/stop"
SESSION_LOGOUT_PATH = "/api/sessions/{session}/logout"
SESSION_TIMELOCK_PATH = "/api/sessions/{session}/timelock"
AUTH_QR_PATH = "/api/{session}/auth/qr"
AUTH_REQUEST_CODE_PATH = "/api/{session}/auth/request-code"
SEND_TEXT_PATH = "/api/sendText"
SEND_VIDEO_PATH = "/api/sendVideo"
CHATS_PATH = "/api/{session}/chats"
CHAT_MESSAGES_PATH = "/api/{session}/chats/{chat_id}/messages"
CHECK_EXISTS_PATH = "/api/contacts/check-exists"
LID_LOOKUP_PATH = "/api/{session}/lids/{lid}"  # UNVERIFIED (not in WAHA's docs pages we read)

API_KEY_HEADER = "X-Api-Key"
ENGINES = frozenset({"GOWS", "NOWEB", "WEBJS"})
WEBHOOK_EVENTS = ("message", "message.ack", "session.status")
C_US = "@c.us"
G_US = "@g.us"
LID = "@lid"

# WAHA session.status -> our AccountHealth status
SESSION_STATUS_MAP: dict[str, str] = {
    "WORKING": "ok",
    "SCAN_QR_CODE": "needs_reconnect",
    "PASSKEY_REQUIRED": "needs_reconnect",
    "PASSKEY_CONFIRMATION_REQUIRED": "needs_reconnect",
    "FAILED": "needs_reconnect",
    "STOPPED": "stopped",
    "STARTING": "connecting",
}

# Same caution as Unipile's published guidance (WAHA publishes no numeric limit): space sends, wait after
# connect.
WHATSAPP_PLATFORM_LIMIT: dict[str, Any] = {
    "source": "https://waha.devlike.pro/docs/how-to/sessions/ (reachoutTimelock); Unipile provider limits",
    "min_seconds_between_messages": 20,
    "wait_hours_after_connect": 24,
    "new_chats_per_day": None,
    "note": "unofficial linked device: keep new chats low; a reach-out timelock pauses new chats",
}


def chat_id_for(phone: str) -> str:
    """WAHA 1:1 chat id for a phone number: international digits without "+" and ``@c.us``."""
    e164 = normalize_phone(phone)
    if not e164:
        raise Permanent("not a valid phone number")
    return e164.lstrip("+") + C_US


def session_name_for(phone: str) -> str:
    """One WAHA session per Paralax number: ``paralax-<digits>``."""
    e164 = normalize_phone(phone)
    if not e164:
        raise ValueError("not a valid phone number")
    return "paralax-" + e164.lstrip("+")


def _p(path: str, **kw: str) -> str:
    return path.format(**{k: quote(v, safe="@.") for k, v in kw.items()})


class WahaClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        engine: str = "GOWS",
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        if not base_url or not api_key:
            raise AdapterNotConfigured("WAHA_BASE_URL and WAHA_API_KEY must be set")
        engine = (engine or "GOWS").strip().upper()
        if engine not in ENGINES:
            raise AdapterNotConfigured(f"WAHA_ENGINE must be one of {sorted(ENGINES)}")
        self.engine = engine
        self._c = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            transport=transport,
            headers={API_KEY_HEADER: api_key, "accept": "application/json"},
        )
        self._lids: dict[str, str | None] = {}

    # ------------------------------------------------------------ errors

    def _error(self, r: httpx.Response, *, send: bool, session: str | None) -> Exception:
        code = r.status_code
        body = json_or_empty(r)
        text = ""
        if isinstance(body, dict):
            text = str(body.get("message") or body.get("error") or "")
        what = f"waha {r.request.method} {r.request.url.path} -> {code}"
        if send and "error 463" in (text or r.text[:500]).lower():
            return ChannelProblem(f"{what} {REACHOUT_TIMELOCK}", account_id=session)
        if code in (401, 403):
            return ChannelProblem(f"{what} (API key rejected)", account_id=session)
        if code == 404 and session and f"/{session}" in r.request.url.path:
            return ChannelProblem(f"{what} (session not found)", account_id=session)
        if code == 422:
            return ChannelProblem(f"{what} (session not ready)", account_id=session)
        if code in (429, 503):
            return Retryable(what)
        if code >= 500:
            return OutcomeUnknown(what) if send and code in (500, 502, 504) else Retryable(what)
        return Permanent(what)

    def _send(
        self, method: str, path: str, *, send: bool = False, session: str | None = None, **kw: Any
    ) -> httpx.Response:
        try:
            r = self._c.request(method, path, **kw)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            raise Retryable(f"waha: cannot reach the WAHA server ({type(exc).__name__})") from exc
        except httpx.TransportError as exc:
            if send:
                raise OutcomeUnknown(f"waha: {method} {path} outcome unknown ({type(exc).__name__})") from exc
            raise Retryable(f"waha: {type(exc).__name__}") from exc
        if r.status_code >= 400:
            raise self._error(r, send=send, session=session)
        return r

    def _json(self, method: str, path: str, **kw: Any) -> Any:
        return json_or_empty(self._send(method, path, **kw))

    # ------------------------------------------------------------ sessions

    def list_sessions(self) -> list[dict[str, Any]]:
        data = self._json("GET", SESSIONS_PATH, params={"all": "true"})
        return data if isinstance(data, list) else []

    def get_session(self, session: str) -> dict[str, Any]:
        data = self._json("GET", _p(SESSION_PATH, session=session), session=session)
        return data if isinstance(data, dict) else {}

    def create_session(self, session: str, *, start: bool = True) -> dict[str, Any]:
        # Webhooks (message, message.ack, session.status; HMAC-signed) are configured once for the whole WAHA
        # server in deploy/waha/docker-compose.yml, so they are not repeated per session (no double delivery).
        data = self._json("POST", SESSIONS_PATH, json={"name": session, "start": start})
        return data if isinstance(data, dict) else {}

    def start(self, session: str) -> dict[str, Any]:
        data = self._json("POST", _p(SESSION_START_PATH, session=session), session=session)
        return data if isinstance(data, dict) else {}

    def stop(self, session: str) -> None:
        self._send("POST", _p(SESSION_STOP_PATH, session=session), session=session)

    def logout(self, session: str) -> None:
        self._send("POST", _p(SESSION_LOGOUT_PATH, session=session), session=session)

    def get_qr(self, session: str) -> bytes:
        r = self._send(
            "GET",
            _p(AUTH_QR_PATH, session=session),
            session=session,
            params={"format": "image"},
            headers={"accept": "image/png"},
        )
        return r.content

    def request_code(self, session: str, phone: str) -> str:
        digits = chat_id_for(phone).removesuffix(C_US)
        data = self._json(
            "POST",
            _p(AUTH_REQUEST_CODE_PATH, session=session),
            session=session,
            json={"phoneNumber": digits},
        )
        return str((data or {}).get("code") or "") if isinstance(data, dict) else ""

    def timelock(self, session: str) -> dict[str, Any]:
        data = self._json("GET", _p(SESSION_TIMELOCK_PATH, session=session), session=session)
        return data if isinstance(data, dict) else {}

    # ------------------------------------------------------------ messages / chats

    def send_text(self, session: str, chat_id: str, text: str) -> dict[str, Any]:
        body = {"session": session, "chatId": chat_id, "text": text, "linkPreview": False}
        data = self._json("POST", SEND_TEXT_PATH, send=True, session=session, json=body)
        return data if isinstance(data, dict) else {}

    def send_video(self, session: str, chat_id: str, video: bytes, caption: str) -> dict[str, Any]:
        """An MP4 as a video message (base64 in the request; WhatsApp's limit is 16 MB)."""
        import base64

        body = {
            "session": session,
            "chatId": chat_id,
            "caption": caption,
            "file": {
                "mimetype": "video/mp4",
                "filename": "video.mp4",
                "data": base64.b64encode(video).decode("ascii"),
            },
        }
        data = self._json("POST", SEND_VIDEO_PATH, send=True, session=session, json=body)
        return data if isinstance(data, dict) else {}

    def list_chats(self, session: str, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        data = self._json(
            "GET",
            _p(CHATS_PATH, session=session),
            session=session,
            params={"limit": limit, "offset": offset, "sortBy": "conversationTimestamp", "sortOrder": "desc"},
        )
        return data if isinstance(data, list) else []

    def list_messages(
        self, session: str, chat_id: str, *, since: datetime | None = None, limit: int = 100, offset: int = 0
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit, "offset": offset, "downloadMedia": "false"}
        if since is not None:
            params["filter.timestamp.gte"] = int(since.timestamp())
        data = self._json(
            "GET", _p(CHAT_MESSAGES_PATH, session=session, chat_id=chat_id), session=session, params=params
        )
        return data if isinstance(data, list) else []

    def check_exists(self, session: str, phone: str) -> dict[str, Any]:
        digits = chat_id_for(phone).removesuffix(C_US)
        data = self._json(
            "GET", CHECK_EXISTS_PATH, session=session, params={"phone": digits, "session": session}
        )
        return data if isinstance(data, dict) else {}

    def resolve_lid(self, session: str, lid: str) -> str | None:
        """Phone chat id (``…@c.us``) behind a ``@lid`` id, or None. Cached; failures are not retried."""
        if lid in self._lids:
            return self._lids[lid]
        pn: str | None = None
        try:
            data = self._json("GET", _p(LID_LOOKUP_PATH, session=session, lid=lid), session=session)
            if isinstance(data, dict) and data.get("pn"):
                pn = str(data["pn"])
        except (Permanent, Retryable, ChannelProblem):
            pn = None
        self._lids[lid] = pn
        return pn

    def close(self) -> None:
        self._c.close()


# ---------------------------------------------------------------- parsing


def _id_str(v: Any) -> str:
    if isinstance(v, dict):
        return str(v.get("_serialized") or v.get("id") or "")
    return str(v or "")


def message_id_of(res: dict[str, Any]) -> str | None:
    mid = _id_str(res.get("id"))
    if not mid and isinstance(res.get("key"), dict):
        mid = str(res["key"].get("id") or "")
    return mid or None


def _ts(v: Any) -> datetime | None:
    if v is None or v == "":
        return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        try:
            return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        except ValueError:
            return None
    if n > 1e12:  # milliseconds
        n /= 1000.0
    return datetime.fromtimestamp(n, tz=UTC)


def parse_message(it: dict[str, Any], chat_id: str) -> ChatMessage | None:
    mid = _id_str(it.get("id"))
    sent = _ts(it.get("timestamp"))
    if not mid or sent is None:
        return None
    return ChatMessage(
        message_id=mid,
        chat_id=chat_id,
        sender_id=_id_str(it.get("from")) or None,
        text=str(it.get("body") or ""),
        sent_at=sent,
        is_from_us=bool(it.get("fromMe")),
    )


def timelock_until(info: dict[str, Any]) -> tuple[bool, datetime | None]:
    """(active, ends_at) from a WAHA ``reachoutTimelock`` object (or the /timelock response)."""
    if not isinstance(info, dict):
        return False, None
    nested = info.get("reachoutTimelock")
    if isinstance(nested, dict):
        info = nested
    return bool(info.get("isActive")), _ts(info.get("timeEnforcementEnds"))


def health_from_session(info: dict[str, Any], timelock: dict[str, Any] | None = None) -> AccountHealth:
    raw = str(info.get("status") or "").upper()
    status = SESSION_STATUS_MAP.get(raw, "error")
    if status == "ok" and timelock:
        active, until = timelock_until(timelock)
        if active:
            return AccountHealth(status="ok", reason=REACHOUT_TIMELOCK, until=until)
    return AccountHealth(status=status, reason=raw or "unknown")  # type: ignore[arg-type]


# ---------------------------------------------------------------- adapter


class WahaWhatsApp:
    """WhatsAppSender + ChatInbox on WAHA. ``account_id`` everywhere = the WAHA session name."""

    name = "waha"
    channel = "whatsapp"

    def __init__(self, client: WahaClient, *, session: str | None = None, max_pages: int = 200) -> None:
        self.client = client
        self.session = session  # bound session for list_messages (ChatInbox has no account argument there)
        self.max_pages = max_pages

    def bound(self, session: str) -> WahaWhatsApp:
        return WahaWhatsApp(self.client, session=session, max_pages=self.max_pages)

    def _session(self, account_id: str | None) -> str:
        s = account_id or self.session
        if not s:
            raise Permanent("waha: no session (account) given")
        return s

    # ------------------------------------------------------------ sender

    def start_chat(self, account_id: str, phone: str, text: str) -> ChatSent:
        if not text.strip():
            raise Permanent("empty message")
        cid = chat_id_for(phone)
        res = self.client.send_text(self._session(account_id), cid, text)
        return ChatSent(chat_id=cid, message_id=message_id_of(res))

    def send_in_chat(self, chat_id: str, text: str, *, account_id: str | None = None) -> ChatSent:
        if not text.strip():
            raise Permanent("empty message")
        if not chat_id or chat_id.endswith(G_US):
            raise Permanent("waha: not a 1:1 chat")
        res = self.client.send_text(self._session(account_id), chat_id, text)
        return ChatSent(chat_id=chat_id, message_id=message_id_of(res))

    def start_chat_video(self, account_id: str, phone: str, video: bytes, caption: str) -> ChatSent:
        if not video:
            raise Permanent("empty video")
        cid = chat_id_for(phone)
        res = self.client.send_video(self._session(account_id), cid, video, caption)
        return ChatSent(chat_id=cid, message_id=message_id_of(res))

    def send_video_in_chat(
        self, chat_id: str, video: bytes, caption: str, *, account_id: str | None = None
    ) -> ChatSent:
        if not video:
            raise Permanent("empty video")
        if not chat_id or chat_id.endswith(G_US):
            raise Permanent("waha: not a 1:1 chat")
        res = self.client.send_video(self._session(account_id), chat_id, video, caption)
        return ChatSent(chat_id=chat_id, message_id=message_id_of(res))

    def account_status(self, account_id: str) -> AccountHealth:
        try:
            info = self.client.get_session(account_id)
        except ChannelProblem as exc:
            status = "not_found" if "not found" in exc.reason else "disconnected"
            return AccountHealth(status=status, reason=exc.reason)  # type: ignore[arg-type]
        lock: dict[str, Any] | None = None
        if str(info.get("status") or "").upper() == "WORKING":
            try:
                lock = self.client.timelock(account_id)
            except (Permanent, Retryable, ChannelProblem):
                lock = None  # older WAHA without the endpoint, or a blip: no timelock known
        return health_from_session(info, lock)

    def platform_limit(self) -> dict[str, Any]:
        return {**WHATSAPP_PLATFORM_LIMIT, "engine": self.client.engine}

    # ------------------------------------------------------------ checks (READ ONLY: never sends)

    def check_number(self, session: str, phone: str) -> bool | None:
        """True / False when WAHA answers clearly; None on any error or unclear answer (fail closed)."""
        try:
            data = self.client.check_exists(session, phone)
        except (Permanent, Retryable, ChannelProblem, OutcomeUnknown):
            return None
        v = data.get("numberExists")
        return v if isinstance(v, bool) else None

    # ------------------------------------------------------------ session management

    def start_session(self, name: str) -> dict[str, Any]:
        """Create (and start) a session; if it already exists, start it."""
        try:
            return self.client.create_session(name, start=True)
        except (Permanent, ChannelProblem):
            return self.client.start(name)

    def session_status(self, name: str) -> str:
        """The raw WAHA status (``WORKING``, ``SCAN_QR_CODE`` ...), or ``""`` if the session doesn't exist."""
        try:
            return str(self.client.get_session(name).get("status") or "").upper()
        except ChannelProblem:
            return ""

    def get_qr(self, name: str) -> bytes:
        return self.client.get_qr(name)

    def request_pairing_code(self, name: str, phone: str) -> str:
        return self.client.request_code(name, phone)

    def logout(self, name: str) -> None:
        self.client.logout(name)

    # ------------------------------------------------------------ inbox

    def _summary(self, session: str, it: dict[str, Any]) -> ChatSummary | None:
        cid = _id_str(it.get("id"))
        if not cid:
            return None
        attendee: str | None = cid
        if cid.endswith(LID):
            attendee = self.client.resolve_lid(session, cid)  # None: unmatched -> dropped (fail closed)
        return ChatSummary(
            chat_id=cid,
            account_id=session,
            channel="whatsapp",
            attendee_provider_id=attendee,
            is_group=cid.endswith(G_US) or bool(it.get("isGroup")),
            name=it.get("name") or None,
            last_activity_at=_ts(it.get("conversationTimestamp") or it.get("timestamp")),
            unread_count=int(it.get("unreadCount") or 0),
        )

    def summary_for_inbound(self, session: str, chat_id: str) -> ChatSummary | None:
        """A ChatSummary for a chat id seen in a webhook (same rules as the chat list)."""
        return self._summary(session, {"id": chat_id})

    def list_chats(self, account_id: str, *, limit: int = 50, cursor: str | None = None) -> ChatPage:
        offset = int(cursor or 0)
        rows = self.client.list_chats(account_id, limit=limit, offset=offset)
        items = [s for it in rows if isinstance(it, dict) and (s := self._summary(account_id, it))]
        nxt = str(offset + limit) if len(rows) >= limit else None
        return ChatPage(items=items, cursor=nxt)

    def snapshot_chat_ids(self, account_id: str) -> list[str]:
        ids: list[str] = []
        cursor: str | None = None
        for _ in range(self.max_pages):
            page = self.list_chats(account_id, limit=100, cursor=cursor)
            ids.extend(c.chat_id for c in page.items)
            if not page.cursor or not page.items:
                return list(dict.fromkeys(ids))
            cursor = page.cursor
        raise Retryable(f"waha: more than {self.max_pages} pages of chats; snapshot incomplete")

    def list_messages(
        self, chat_id: str, since: datetime | None = None, *, account_id: str | None = None
    ) -> list[ChatMessage]:
        session = self._session(account_id)
        out: list[ChatMessage] = []
        offset = 0
        for _ in range(self.max_pages):
            rows = self.client.list_messages(session, chat_id, since=since, limit=100, offset=offset)
            out.extend(m for it in rows if isinstance(it, dict) and (m := parse_message(it, chat_id)))
            if len(rows) < 100:
                break
            offset += 100
        if since is not None:
            cut = since.astimezone(UTC)
            out = [m for m in out if m.sent_at > cut]
        return sorted({m.message_id: m for m in out}.values(), key=lambda m: m.sent_at)


def waha_from_env(*, transport: httpx.BaseTransport | None = None) -> WahaWhatsApp:
    s = adapter_settings()
    client = WahaClient(
        s.waha_base_url, s.waha_api_key.get_secret_value(), engine=s.waha_engine, transport=transport
    )
    return WahaWhatsApp(client)


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("whatsapp_sender", "waha", lambda ctx: waha_from_env())
register_impl("chat_inbox", "waha", lambda ctx: waha_from_env())
