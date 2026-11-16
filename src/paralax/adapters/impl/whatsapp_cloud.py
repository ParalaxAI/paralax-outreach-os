"""Meta WhatsApp Cloud API: client + WhatsApp sender / chat-inbox adapter (owner decision 16 Nov 2026: build
it,
for Paralax's own outreach and for clients; we are a Meta Tech Provider).

This is the OFFICIAL route. WAHA (``waha.py``) stays the unofficial linked-device route and stays the default.
Meta's rules are different, and the adapter does not hide them:

- A business may send free text only inside the 24-hour customer-service window that opens when the person
  writes to us. Outside it only an approved TEMPLATE can be sent (``send_template``). ``start_chat`` /
  ``send_in_chat`` send text; if Meta says the window is closed (error 131047) the adapter raises
  ``Permanent("... template required")`` and the caller must use a template.
- Cold first messages need the person's prior opt-in under Meta's policy. The locked first-touch rules of the
  compliance pack still apply to this channel exactly as to WAHA; nothing here relaxes them.
- There is no "list chats" API. Inbound messages and delivery statuses arrive ONLY through the webhook
  (``web/routes/whatsapp_cloud.py`` -> ``orchestrator/cloud_events.py``), so the ``ChatInbox`` side is empty
  by
  design and polling is a no-op for these numbers.

One ``SendingAccount`` per Meta phone number: ``provider = "cloud"``, ``provider_account_ref`` = the Meta
**phone number id** (not the phone number). Chat ids are the person's number in digits plus ``@c.us`` (the
same
shape as WAHA, so the shared-account filter and ``ChatSummary.attendee_phone`` work unchanged).

Settings (``.env``, never in code): ``WHATSAPP_CLOUD_ACCESS_TOKEN`` (a system-user token), optional
``WHATSAPP_CLOUD_ACCOUNT_TOKENS`` (JSON ``{"<phone_number_id>": "<token>"}``: a client's own token, used for
that
number instead of the default; this is how a Tech Provider sends for a client's WABA),
``WHATSAPP_CLOUD_GRAPH_VERSION``,
``WHATSAPP_CLOUD_APP_SECRET`` (signs webhook deliveries) and ``WHATSAPP_CLOUD_VERIFY_TOKEN`` (the one-time
webhook
subscription handshake). A missing token -> ``AdapterNotConfigured``.

API reference (Meta's WhatsApp Cloud API docs; NOT yet exercised against a live Meta account: every path and
error code below comes from the documentation, so run the live check before relying on it):
- Send: ``POST /{version}/{phone_number_id}/messages`` -> ``{"messages": [{"id": "wamid..."}]}``
- Phone number info: ``GET /{version}/{phone_number_id}?fields=...`` (status, quality_rating,
  messaging_limit_tier, verified_name)

Error mapping (mirrors ``waha.py``):
- token rejected / expired (HTTP 401, code 190), permission (10, 200-299), account locked (131031), number not
  registered (133010), spam-rate limit (131048) -> ``ChannelProblem`` (rest the account; nothing was sent)
- throughput / pair rate limit (130429, 131056, 80007, 4), HTTP 429 / 503 -> ``Retryable``
- window closed (131047), undeliverable (131026), not allowed (131030), Meta chose not to deliver (131049),
  template
  and parameter errors (132xxx, 135xxx), any other 4xx -> ``Permanent``
- a send that timed out after the request was written, or got 500 / 502 / 504 -> ``OutcomeUnknown``
- connection never established -> ``Retryable``
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx

from paralax.adapters.capabilities.chat import (
    AccountHealth,
    ChatMessage,
    ChatPage,
    ChatSent,
)
from paralax.adapters.impl._common import AdapterNotConfigured, adapter_settings, json_or_empty
from paralax.domain.normalize import normalize_phone
from paralax.orchestrator.errors import ChannelProblem, OutcomeUnknown, Permanent, Retryable

GRAPH_BASE = "https://graph.facebook.com"
DEFAULT_GRAPH_VERSION = "v23.0"
C_US = "@c.us"

CODE_WINDOW_CLOSED = 131047
CHANNEL_PROBLEM_CODES = frozenset({190, 10, 131031, 133010, 131048, *range(200, 300)})
RETRYABLE_CODES = frozenset({4, 80007, 130429, 131056})
TEMPLATE_REQUIRED = "whatsapp_cloud: the 24-hour window is closed, so only an approved template can be sent"

# Meta phone-number ``status`` -> our AccountHealth status
STATUS_MAP: dict[str, str] = {
    "CONNECTED": "ok",
    "PENDING": "connecting",
    "DISCONNECTED": "disconnected",
    "UNKNOWN": "error",
    "FLAGGED": "ok",  # flagged = quality warning, still sending; the reason carries it
    "RESTRICTED": "permissions",
    "MIGRATED": "disconnected",
    "DELETED": "not_found",
    "BANNED": "permissions",
}

# Unique people a number may start conversations with per rolling 24 h, by Meta messaging-limit tier.
MESSAGING_TIERS: dict[str, int | None] = {
    "TIER_50": 50,
    "TIER_250": 250,
    "TIER_1K": 1000,
    "TIER_10K": 10000,
    "TIER_100K": 100000,
    "TIER_UNLIMITED": None,
}

WHATSAPP_PLATFORM_LIMIT: dict[str, Any] = {
    "source": "https://developers.facebook.com/docs/whatsapp/cloud-api/overview (messaging limits)",
    "min_seconds_between_messages": 1,
    "wait_hours_after_connect": 0,
    "new_chats_per_day": None,  # per number, set by Meta's messaging-limit tier (see MESSAGING_TIERS)
    "note": "official API: business-started chats need an approved template and the person's opt-in",
}


def chat_id_for(phone: str) -> str:
    e164 = normalize_phone(phone)
    if not e164:
        raise Permanent("not a valid phone number")
    return e164.lstrip("+") + C_US


def wa_id_of(chat_id_or_phone: str) -> str:
    """Meta's ``to`` value: the number's digits, no "+" and no suffix."""
    digits = "".join(ch for ch in chat_id_or_phone.split("@")[0] if ch.isdigit())
    if not digits:
        raise Permanent("whatsapp_cloud: not a number")
    return digits


def _tokens_from(raw: str) -> dict[str, str]:
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise AdapterNotConfigured("WHATSAPP_CLOUD_ACCOUNT_TOKENS is not valid JSON") from exc
    if not isinstance(data, dict):
        raise AdapterNotConfigured("WHATSAPP_CLOUD_ACCOUNT_TOKENS must be a JSON object")
    return {str(k): str(v) for k, v in data.items() if v}


def meta_error(body: Any) -> tuple[int | None, int | None, str]:
    """(code, subcode, message) from a Graph API error body; Nones when the body is not one."""
    err = body.get("error") if isinstance(body, dict) else None
    if not isinstance(err, dict):
        return None, None, ""

    def _int(v: Any) -> int | None:
        try:
            return int(v)
        except (TypeError, ValueError):
            return None

    return _int(err.get("code")), _int(err.get("error_subcode")), str(err.get("message") or "")[:300]


class CloudClient:
    def __init__(
        self,
        access_token: str,
        *,
        account_tokens: dict[str, str] | None = None,
        graph_version: str = DEFAULT_GRAPH_VERSION,
        base_url: str = GRAPH_BASE,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._tokens = dict(account_tokens or {})
        if not access_token and not self._tokens:
            raise AdapterNotConfigured("WHATSAPP_CLOUD_ACCESS_TOKEN must be set")
        self._default = access_token
        self.version = (graph_version or DEFAULT_GRAPH_VERSION).strip()
        self._c = httpx.Client(
            base_url=f"{base_url.rstrip('/')}/{self.version}", timeout=timeout, transport=transport
        )

    def _token(self, phone_number_id: str) -> str:
        token = self._tokens.get(phone_number_id) or self._default
        if not token:
            raise ChannelProblem(
                f"whatsapp_cloud: no access token for phone number {phone_number_id}",
                account_id=phone_number_id,
            )
        return token

    def _error(self, r: httpx.Response, *, send: bool, number: str) -> Exception:
        code, sub, msg = meta_error(json_or_empty(r))
        what = f"whatsapp_cloud {r.request.method} {r.request.url.path} -> {r.status_code}"
        if code is not None:
            what += f" (code {code}{f'/{sub}' if sub else ''}: {msg})"
        if code == CODE_WINDOW_CLOSED:
            return Permanent(f"{TEMPLATE_REQUIRED}: {what}")
        if r.status_code == 401 or code in CHANNEL_PROBLEM_CODES:
            return ChannelProblem(what, account_id=number)
        if code in RETRYABLE_CODES or r.status_code in (429, 503):
            return Retryable(what)
        if r.status_code >= 500:
            return OutcomeUnknown(what) if send and r.status_code in (500, 502, 504) else Retryable(what)
        return Permanent(what)

    def _request(self, method: str, path: str, number: str, *, send: bool = False, **kw: Any) -> Any:
        headers = {"Authorization": f"Bearer {self._token(number)}", "accept": "application/json"}
        try:
            r = self._c.request(method, path, headers=headers, **kw)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            raise Retryable(f"whatsapp_cloud: cannot reach Meta ({type(exc).__name__})") from exc
        except httpx.TransportError as exc:
            if send:
                raise OutcomeUnknown(f"whatsapp_cloud: {method} {path} outcome unknown") from exc
            raise Retryable(f"whatsapp_cloud: {type(exc).__name__}") from exc
        if r.status_code >= 400:
            raise self._error(r, send=send, number=number)
        return json_or_empty(r)

    def send(self, phone_number_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = {"messaging_product": "whatsapp", "recipient_type": "individual", **payload}
        data = self._request("POST", f"/{phone_number_id}/messages", phone_number_id, send=True, json=body)
        return data if isinstance(data, dict) else {}

    def upload_video(self, phone_number_id: str, video: bytes) -> str:
        """Upload an MP4 to Meta and return its media id (a send then refers to it by id)."""
        data = self._request(
            "POST",
            f"/{phone_number_id}/media",
            phone_number_id,
            data={"messaging_product": "whatsapp", "type": "video/mp4"},
            files={"file": ("video.mp4", video, "video/mp4")},
        )
        media_id = str(data.get("id") or "") if isinstance(data, dict) else ""
        if not media_id:
            raise Permanent("whatsapp_cloud: Meta returned no media id for the upload")
        return media_id

    def phone_info(self, phone_number_id: str) -> dict[str, Any]:
        fields = "display_phone_number,verified_name,quality_rating,status,messaging_limit_tier,name_status"
        data = self._request("GET", f"/{phone_number_id}", phone_number_id, params={"fields": fields})
        return data if isinstance(data, dict) else {}

    def close(self) -> None:
        self._c.close()


def message_id_of(res: dict[str, Any]) -> str | None:
    msgs = res.get("messages")
    if isinstance(msgs, list) and msgs and isinstance(msgs[0], dict):
        return str(msgs[0].get("id") or "") or None
    return None


def health_from_info(info: dict[str, Any]) -> AccountHealth:
    raw = str(info.get("status") or "").upper()
    status = STATUS_MAP.get(raw, "error")
    quality = str(info.get("quality_rating") or "").upper()
    reason = raw or "unknown"
    if status == "ok" and quality == "RED":
        # Meta limits a RED number; fail closed rather than keep sending into a ban
        return AccountHealth(status="permissions", reason="quality_rating RED")
    if status == "ok" and (raw == "FLAGGED" or quality == "YELLOW"):
        reason = f"{raw or 'CONNECTED'} quality {quality or 'unknown'}"
    return AccountHealth(status=status, reason=reason)  # type: ignore[arg-type]


def daily_new_chat_limit(info: dict[str, Any]) -> int | None:
    return MESSAGING_TIERS.get(str(info.get("messaging_limit_tier") or "").upper())


class WhatsAppCloud:
    """WhatsAppSender on the Cloud API. ``account_id`` everywhere = the Meta phone number id."""

    name = "cloud"
    channel = "whatsapp"

    def __init__(self, client: CloudClient, *, account: str | None = None) -> None:
        self.client = client
        self.account = account

    def bound(self, account: str) -> WhatsAppCloud:
        return WhatsAppCloud(self.client, account=account)

    def _number(self, account_id: str | None) -> str:
        n = account_id or self.account
        if not n:
            raise Permanent("whatsapp_cloud: no phone number id (account) given")
        return n

    # ------------------------------------------------------------ sender

    def start_chat(self, account_id: str, phone: str, text: str) -> ChatSent:
        if not text.strip():
            raise Permanent("empty message")
        cid = chat_id_for(phone)
        res = self.client.send(
            self._number(account_id),
            {"to": wa_id_of(cid), "type": "text", "text": {"body": text, "preview_url": False}},
        )
        return ChatSent(chat_id=cid, message_id=message_id_of(res))

    def send_in_chat(self, chat_id: str, text: str, *, account_id: str | None = None) -> ChatSent:
        if not text.strip():
            raise Permanent("empty message")
        if not chat_id:
            raise Permanent("whatsapp_cloud: no chat")
        res = self.client.send(
            self._number(account_id),
            {"to": wa_id_of(chat_id), "type": "text", "text": {"body": text, "preview_url": False}},
        )
        return ChatSent(chat_id=chat_id, message_id=message_id_of(res))

    def _send_video(self, account_id: str | None, to: str, video: bytes, caption: str) -> dict[str, Any]:
        if not video:
            raise Permanent("empty video")
        number = self._number(account_id)
        media_id = self.client.upload_video(number, video)
        body: dict[str, Any] = {"id": media_id}
        if caption.strip():
            body["caption"] = caption[:1024]
        return self.client.send(number, {"to": to, "type": "video", "video": body})

    def start_chat_video(self, account_id: str, phone: str, video: bytes, caption: str) -> ChatSent:
        cid = chat_id_for(phone)
        res = self._send_video(account_id, wa_id_of(cid), video, caption)
        return ChatSent(chat_id=cid, message_id=message_id_of(res))

    def send_video_in_chat(
        self, chat_id: str, video: bytes, caption: str, *, account_id: str | None = None
    ) -> ChatSent:
        if not chat_id:
            raise Permanent("whatsapp_cloud: no chat")
        res = self._send_video(account_id, wa_id_of(chat_id), video, caption)
        return ChatSent(chat_id=chat_id, message_id=message_id_of(res))

    def send_template(
        self,
        account_id: str,
        phone: str,
        template: str,
        *,
        language: str = "en",
        body_params: list[str] | None = None,
    ) -> ChatSent:
        """An approved template: the only message that may START a conversation or follow one after 24 h."""
        if not template.strip():
            raise Permanent("whatsapp_cloud: no template name")
        cid = chat_id_for(phone)
        tpl: dict[str, Any] = {"name": template, "language": {"code": language}}
        if body_params:
            tpl["components"] = [
                {"type": "body", "parameters": [{"type": "text", "text": str(p)} for p in body_params]}
            ]
        res = self.client.send(
            self._number(account_id), {"to": wa_id_of(cid), "type": "template", "template": tpl}
        )
        return ChatSent(chat_id=cid, message_id=message_id_of(res))

    def account_status(self, account_id: str) -> AccountHealth:
        try:
            info = self.client.phone_info(account_id)
        except ChannelProblem as exc:
            return AccountHealth(status="needs_reconnect", reason=exc.reason)
        except (Permanent, Retryable, OutcomeUnknown) as exc:
            return AccountHealth(status="error", reason=str(exc)[:200])
        return health_from_info(info)

    def platform_limit(self) -> dict[str, Any]:
        return {**WHATSAPP_PLATFORM_LIMIT, "graph_version": self.client.version, "tiers": MESSAGING_TIERS}

    def new_chat_limit(self, account_id: str) -> int | None:
        """What Meta allows this number per 24 h (unique people), or None when unknown/unlimited."""
        try:
            return daily_new_chat_limit(self.client.phone_info(account_id))
        except (ChannelProblem, Permanent, Retryable, OutcomeUnknown):
            return None

    # ------------------------------------------------------------ inbox: webhook only, nothing to list

    def list_chats(self, account_id: str, *, limit: int = 50, cursor: str | None = None) -> ChatPage:
        return ChatPage(items=[], cursor=None)

    def snapshot_chat_ids(self, account_id: str) -> list[str]:
        return []

    def list_messages(
        self, chat_id: str, since: datetime | None = None, *, account_id: str | None = None
    ) -> list[ChatMessage]:
        return []


def cloud_from_env(*, transport: httpx.BaseTransport | None = None) -> WhatsAppCloud:
    s = adapter_settings()
    client = CloudClient(
        s.whatsapp_cloud_access_token.get_secret_value(),
        account_tokens=_tokens_from(s.whatsapp_cloud_account_tokens.get_secret_value()),
        graph_version=s.whatsapp_cloud_graph_version,
        transport=transport,
    )
    return WhatsAppCloud(client)


def parse_timestamp(v: Any) -> datetime:
    try:
        return datetime.fromtimestamp(int(v), tz=UTC)
    except (TypeError, ValueError, OSError):
        return datetime.now(UTC)


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("whatsapp_sender", "cloud", lambda ctx: cloud_from_env())
register_impl("chat_inbox", "cloud", lambda ctx: cloud_from_env())
