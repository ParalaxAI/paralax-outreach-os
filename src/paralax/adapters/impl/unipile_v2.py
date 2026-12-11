"""Unipile API v2 client (owner, 30 Nov 2026: new Unipile workspaces are v2-only).

Same method names as ``unipile.UnipileClient`` (v1), and every v2 reply is translated into the v1 shape
the
adapters in ``unipile.py`` already read (``parse_chat``, ``parse_message``, ``health_from_account``,
``parse_profile``, ``parse_inmail_balance``), so the WhatsApp / LinkedIn / inbox / profile adapters work
on both.
``unipile._client`` picks v2 when ``UNIPILE_DSN`` is empty (v2 has no DSN).

API reference (read 30 Nov 2026, https://developer.unipile.com/v2.0/, migration guides + reference pages):
- Base ``https://api.unipile.com/v2``; header ``X-API-KEY``; JSON bodies. Account routes
  ``/accounts/{acc_}``;
  every other route ``/{account_id}/...``. Lists: ``data[]`` + ``next_cursor`` (cursor) or offset/limit.
- Account ``GET /accounts/{id}`` -> ``status`` running|errored|disconnected|degraded|partial,
  ``is_locked``.
- Start chat ``POST /{acc}/chats/send`` ``{text, users_ids}`` -> ``{chat_id, message_id}`` (message_id may
  be
  a list or null). Sales Navigator InMail: ``POST /{acc}/inboxes/SALES_NAVIGATOR_PRIMARY/chats/send`` with
  ``specifics.linkedin.sales_navigator.subject`` (required).
- Send in chat ``POST /{acc}/chats/{chat_id}/messages/send`` ``{text}`` -> ``{message_id}``.
- Chats ``GET /{acc}/chats`` items: ``id``, ``provider``, ``is_1to1``, ``user_id``,
  ``user.public_identifier``,
  ``name``, ``last_message_timestamp``, ``unread_count``.
- Messages ``GET /{acc}/chats/{chat_id}/messages?after=`` items: ``id``, ``chat_id``, ``sender_id``,
  ``text``,
  ``timestamp``, ``is_sender``.
- Invitation ``POST /{acc}/users/me/relation-requests`` ``{user_id, message}`` -> ``{id}`` (no usage
  figure).
- Profile ``GET /{acc}/users/{id}?variant=linkedin_classic&with_sections=linkedin_experience`` -> ``id``,
  ``public_identifier``, ``first_name``, ``last_name``, ``description`` (was headline), ``bio`` (was
  summary;
  UNVERIFIED), ``specifics.experience[]`` with ``job_title``, ``company.name``, ``company.id``,
  ``started_on``,
  ``ended_on`` (MM/DD/YYYY). No ``notify`` parameter: a view is only reported through a separate call we
  never
  make.
- Posts ``GET /{acc}/users/{id}/posts`` items: ``share_url``, ``text``, ``created_at``, ``is_repost``.
- InMail credits ``GET /{acc}/linkedin/inmail-credits`` -> ``{credits: {classic, recruiter,
  sales_navigator}}``.
- Errors ``{"type": "api/..."|"provider/...", "status"}``. ``429 api/too_many_requests`` is Unipile's own
  limiter
  (retry later); ``429 provider/too_many_requests`` is LinkedIn/WhatsApp refusing (rest the account).
UNVERIFIED until the first live call: the list envelope keys for chats/messages/posts, ``bio``, the error
types
for "invite limit reached" / "already invited" (mapped defensively below).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx

from paralax.adapters.impl._common import AdapterNotConfigured, json_or_empty
from paralax.adapters.impl.unipile import (
    INMAIL_CHAT_FIELDS,
    INMAIL_SUBJECT_FIELD,
    AccountResolver,
    UnipileClient,
)
from paralax.orchestrator.errors import ChannelProblem, OutcomeUnknown, Permanent, Retryable

V2_BASE = "https://api.unipile.com/v2"
SALES_NAVIGATOR_INBOX = "SALES_NAVIGATOR_PRIMARY"
CLASSIC_INBOX = "CLASSIC_PRIMARY"  # the only Classic inbox allowed to start a LinkedIn chat
# LinkedIn has no account-wide chat list in v2 (``GET /{acc}/chats`` -> 501, live 5 Dec 2026): replies
# are read from these inboxes instead, in this order (classic messages, then Sales Navigator InMails)
LINKEDIN_READ_INBOXES = (CLASSIC_INBOX, SALES_NAVIGATOR_INBOX)
# the Classic inbox refuses limit > 25 with "400 invalid querystring" (live, 5 Dec 2026)
LINKEDIN_INBOX_PAGE_MAX = 25


class RouteNotImplemented(Permanent):
    """Unipile answered 501: the route doesn't exist for this provider (nothing was done)."""


# v2 account status -> the v1 source status ``health_from_account`` maps
_V2_STATUS = {
    "running": "OK",
    "disconnected": "CREDENTIALS",
    "partial": "PERMISSIONS",  # one product needs re-auth: never treated as healthy
    "degraded": "ERROR",
    "errored": "ERROR",
}
# provider-side refusals that mean "this account hit LinkedIn's / WhatsApp's limit": rest the account
_PROVIDER_LIMIT = {"too_many_requests", "unprocessable_entity"}


def _first(v: Any) -> Any:
    return v[0] if isinstance(v, list) and v else (None if isinstance(v, list) else v)


def _mdy_to_ym(v: Any) -> str:
    """``MM/DD/YYYY`` (v2 experience dates) -> ``YYYY-MM``; other shapes are left to ``unipile._ym``."""
    s = str(v or "").strip()
    m = re.match(r"^(\d{1,2})/\d{1,2}/(\d{4})$", s)
    return f"{m.group(2)}-{int(m.group(1)):02d}" if m else s


class UnipileV2Client(UnipileClient):
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = V2_BASE,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
        account_resolver: AccountResolver | None = None,
    ) -> None:
        if not api_key:
            raise AdapterNotConfigured("UNIPILE_API_KEY must be set")
        self._resolve = account_resolver
        self._c = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            transport=transport,
            headers={"X-API-KEY": api_key, "accept": "application/json"},
        )

    # ------------------------------------------------------------ errors

    def _error(self, r: httpx.Response, *, send: bool, account_ref: str | None) -> Exception:
        code = r.status_code
        body = json_or_empty(r)
        etype = str(body.get("type") or "") if isinstance(body, dict) else ""
        origin, _, short = etype.partition("/")
        what = f"unipile v2 {r.request.method} {r.request.url.path} -> {code} {etype}".strip()
        aid = self._acct(account_ref)
        if code in (401, 403):
            return ChannelProblem(what, account_id=aid)  # disconnected, locked, restricted, no subscription
        if code == 404 and r.request.url.path.rstrip("/").split("/")[-2:-1] == ["accounts"]:
            return ChannelProblem(what, account_id=aid)
        if origin == "provider" and short in _PROVIDER_LIMIT and code in (422, 429):
            return ChannelProblem(what, account_id=aid)  # the platform refused: rest the account
        if code == 501:
            return RouteNotImplemented(
                what
            )  # this route doesn't exist for this provider: retrying won't help
        if code in (429, 503):
            return Retryable(what)  # Unipile's own limiter / outage: try again later
        if code >= 500:
            return OutcomeUnknown(what) if send and code in (500, 502, 504) else Retryable(what)
        return Permanent(what)

    @staticmethod
    def _need(account_id: str | None) -> str:
        if not account_id:
            raise Permanent("unipile v2: every call needs the account id")
        return quote(account_id, safe="")

    @staticmethod
    def _page(data: dict[str, Any]) -> tuple[list[Any], str | None]:
        items = data.get("data")
        if items is None:
            items = data.get("items") or []
        return list(items or []), (data.get("next_cursor") or data.get("cursor") or None)

    # ------------------------------------------------------------ accounts

    def list_accounts(self) -> list[dict[str, Any]]:
        items, _ = self._page(self._request("GET", "/accounts"))
        return items

    def get_account(self, account_id: str) -> dict[str, Any]:
        acc = self._request("GET", f"/accounts/{self._need(account_id)}", account_ref=account_id)
        status = "STOPPED" if acc.get("is_locked") else _V2_STATUS.get(str(acc.get("status") or ""), "ERROR")
        return {**acc, "sources": [{"status": status}]}

    # ------------------------------------------------------------ chats

    def start_chat(
        self, account_id: str, attendee_id: str, text: str, *, extra: dict[str, str] | None = None
    ) -> dict[str, Any]:
        acc = self._need(account_id)
        extra = dict(extra or {})
        body: dict[str, Any] = {"text": text, "users_ids": attendee_id}
        path = f"/{acc}/chats/send"
        inmail = all(extra.get(k) == v for k, v in INMAIL_CHAT_FIELDS.items()) and bool(INMAIL_CHAT_FIELDS)
        if inmail:
            subject = str(extra.get(INMAIL_SUBJECT_FIELD) or "").strip()
            if not subject:
                raise Permanent("unipile v2: a Sales Navigator InMail needs a subject")
            body["specifics"] = {"linkedin": {"sales_navigator": {"subject": subject}}}
            path = f"/{acc}/inboxes/{SALES_NAVIGATOR_INBOX}/chats/send"
        elif extra:
            raise Permanent(f"unipile v2: unsupported chat options {sorted(extra)}")
        elif "@" not in attendee_id:
            # a LinkedIn member id (WhatsApp attendees are ``<digits>@s.whatsapp.net``): LinkedIn chats start
            # from the Classic primary inbox; ``/chats/send`` answers 501 for LinkedIn (live, 5 Dec 2026)
            path = f"/{acc}/inboxes/{CLASSIC_INBOX}/chats/send"
        res = self._request("POST", path, send=True, account_ref=account_id, json=body)
        return {**res, "message_id": _first(res.get("message_id"))}

    def send_message(self, chat_id: str, text: str, *, account_ref: str | None = None) -> dict[str, Any]:
        acc = self._need(account_ref)
        path = f"/{acc}/chats/{quote(chat_id, safe='')}/messages/send"
        res = self._request("POST", path, send=True, account_ref=account_ref, json={"text": text})
        return {**res, "message_id": _first(res.get("message_id"))}

    def list_chats(self, account_id: str, *, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        acc = self._need(account_id)
        if cursor and cursor.startswith("inbox:"):
            items, nxt = self._inbox_chats(account_id, cursor, limit)
        else:
            if cursor:
                params["cursor"] = cursor
            try:
                data = self._request("GET", f"/{acc}/chats", account_ref=account_id, params=params)
                items, nxt = self._page(data)
            except RouteNotImplemented:  # LinkedIn: read the inboxes instead
                items, nxt = self._inbox_chats(account_id, "inbox:0:", limit)
        out = []
        for it in items:
            if not isinstance(it, dict):
                continue
            user = it.get("user") if isinstance(it.get("user"), dict) else {}
            one_to_one = it.get("is_1to1")
            if one_to_one is None:
                one_to_one = not it.get("is_group")
            out.append(
                {
                    "id": it.get("id"),
                    "account_id": account_id,
                    "account_type": str(it.get("provider") or "").upper(),
                    "attendee_provider_id": it.get("user_id") or user.get("id"),
                    "attendee_public_identifier": user.get("public_identifier"),
                    "type": 0 if one_to_one else 1,
                    "name": it.get("name"),
                    "timestamp": it.get("last_message_timestamp") or it.get("timestamp"),
                    "unread_count": it.get("unread_count") or 0,
                }
            )
        return {"items": out, "cursor": nxt}

    def find_user_chat(self, account_id: str, user_id: str) -> str | None:
        """The existing 1:1 chat with ``user_id`` (``GET /{acc}/users/{id}/chat``), or None. Classic LinkedIn
        inbox first when several match. (``GET /{acc}/chats`` answers 501 for LinkedIn accounts: checked live
        5 Dec 2026.)"""
        path = f"/{self._need(account_id)}/users/{quote(user_id, safe='')}/chat"
        rows = [r for r in self._request("GET", path, account_ref=account_id).get("data") or [] if r]
        rows.sort(key=lambda r: not str(r.get("inbox_id") or "CLASSIC").startswith("CLASSIC"))
        return str(rows[0]["chat_id"]) if rows and rows[0].get("chat_id") else None

    def _inbox_chats(self, account_id: str, cursor: str, limit: int) -> tuple[list[Any], str | None]:
        """One page of LinkedIn chats across ``LINKEDIN_READ_INBOXES``. The cursor is ``inbox:<n>:<inner>``:
        which inbox, then Unipile's own cursor inside it. An inbox this account doesn't have is skipped."""
        _, idx_s, inner = cursor.split(":", 2)
        idx = int(idx_s or 0)
        acc = self._need(account_id)
        while idx < len(LINKEDIN_READ_INBOXES):
            inbox = LINKEDIN_READ_INBOXES[idx]
            params: dict[str, Any] = {"limit": max(1, min(limit, LINKEDIN_INBOX_PAGE_MAX))}
            if inner:
                params["cursor"] = inner
            try:
                data = self._request(
                    "GET", f"/{acc}/inboxes/{inbox}/chats", account_ref=account_id, params=params
                )
            except Permanent:  # e.g. no Sales Navigator on this account
                idx, inner = idx + 1, ""
                continue
            items, nxt = self._page(data)
            if nxt:
                return items, f"inbox:{idx}:{nxt}"
            more = idx + 1 < len(LINKEDIN_READ_INBOXES)
            return items, (f"inbox:{idx + 1}:" if more else None)
        return [], None

    def list_messages(
        self,
        chat_id: str,
        *,
        after: datetime | None = None,
        limit: int = 50,
        cursor: str | None = None,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if after is not None:
            params["after"] = after.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        if cursor:
            params["cursor"] = cursor
        path = f"/{self._need(account_id)}/chats/{quote(chat_id, safe='')}/messages"
        items, nxt = self._page(self._request("GET", path, account_ref=account_id, params=params))
        return {"items": [it for it in items if isinstance(it, dict)], "cursor": nxt}

    # ------------------------------------------------------------ LinkedIn

    def send_invitation(self, account_id: str, provider_id: str, message: str = "") -> dict[str, Any]:
        body: dict[str, Any] = {"user_id": provider_id}
        if message:
            body["message"] = message
        path = f"/{self._need(account_id)}/users/me/relation-requests"
        res = self._request("POST", path, send=True, account_ref=account_id, json=body)
        return {**res, "invitation_id": res.get("id") or res.get("invitation_id")}

    def list_relation_requests(
        self, account_id: str, *, type: str = "sent", limit: int = 50, cursor: str | None = None
    ) -> dict[str, Any]:
        """``GET /{acc}/users/me/relation-requests?type=sent`` (read 12 Dec 2026): ``data[]`` of
        ``RelationRequest`` (``id``, ``message``, ``created_at``, ``user{id, public_identifier}``) and
        ``next_cursor``. Only requests still waiting for an answer are listed."""
        params: dict[str, Any] = {"type": type, "limit": max(1, int(limit))}
        if cursor:
            params["cursor"] = cursor
        path = f"/{self._need(account_id)}/users/me/relation-requests"
        items, nxt = self._page(self._request("GET", path, account_ref=account_id, params=params))
        return {"items": [it for it in items if isinstance(it, dict)], "cursor": nxt}

    def list_relations(
        self, account_id: str, *, limit: int = 50, cursor: str | None = None
    ) -> dict[str, Any]:
        """``GET /{acc}/users/me/relations`` (read 12 Dec 2026): ``data[]`` of ``UserRelation`` (``id`` is the
        relation's own id, ``created_at`` when the connection was made, ``user{id, public_identifier}``),
        most recent first, and ``next_cursor`` (LinkedIn pages by cursor)."""
        params: dict[str, Any] = {"limit": max(1, int(limit))}
        if cursor:
            params["cursor"] = cursor
        path = f"/{self._need(account_id)}/users/me/relations"
        items, nxt = self._page(self._request("GET", path, account_ref=account_id, params=params))
        return {"items": [it for it in items if isinstance(it, dict)], "cursor": nxt}

    def get_user(self, identifier: str, account_id: str, *, sections: tuple[str, ...] = ()) -> dict[str, Any]:
        """One LinkedIn profile. v2 has no ``notify`` flag: a profile view is reported only through a separate
        "report a profile visit" call, which Paralax never makes (decision D1)."""
        params: dict[str, Any] = {"variant": "linkedin_classic"}
        if "experience" in sections:
            params["with_sections"] = ["linkedin_experience"]
        path = f"/{self._need(account_id)}/users/{quote(identifier, safe='')}"
        u = self._request("GET", path, account_ref=account_id, params=params)
        spec = u.get("specifics") if isinstance(u.get("specifics"), dict) else {}
        work = []
        for w in spec.get("experience") or []:
            if not isinstance(w, dict):
                continue
            company = w.get("company") if isinstance(w.get("company"), dict) else {}
            work.append(
                {
                    "position": w.get("job_title") or "",
                    "company": company.get("name") or "",
                    "company_id": company.get("id") or "",
                    "start": _mdy_to_ym(w.get("started_on")),
                    "end": _mdy_to_ym(w.get("ended_on")),
                }
            )
        return {
            "provider_id": u.get("id") or u.get("provider_id") or "",
            "public_identifier": u.get("public_identifier") or "",
            "first_name": u.get("first_name") or "",
            "last_name": u.get("last_name") or "",
            "headline": u.get("description") or u.get("headline") or "",
            "summary": u.get("bio") or u.get("summary") or "",
            "work_experience": work,
            # relationship to OUR account, as LinkedIn reports it (read by `paralax linkedin-test`)
            "network_distance": u.get("network_distance") or spec.get("network_distance") or "",
            "is_relationship": u.get("is_relationship", spec.get("is_relationship")),
            "invitation": u.get("invitation") or spec.get("invitation") or None,
            # a connection request already waiting between us and them (send-only campaigns skip them)
            "relation_request": u.get("relation_request") or spec.get("relation_request") or None,
        }

    def list_user_posts(self, identifier: str, account_id: str, *, limit: int = 10) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": max(1, min(int(limit), 100))}
        path = f"/{self._need(account_id)}/users/{quote(identifier, safe='')}/posts"
        items, nxt = self._page(self._request("GET", path, account_ref=account_id, params=params))
        posts = [
            {
                "share_url": it.get("share_url") or "",
                "text": it.get("text") or "",
                "parsed_datetime": it.get("created_at") or it.get("date") or "",
                "is_repost": bool(it.get("is_repost")),
            }
            for it in items
            if isinstance(it, dict)
        ]
        return {"items": posts, "cursor": nxt}

    def inmail_balance(self, account_id: str) -> dict[str, Any]:
        path = f"/{self._need(account_id)}/linkedin/inmail-credits"
        data = self._request("GET", path, account_ref=account_id, params={"service": "sales_navigator"})
        credits = data.get("credits")
        return credits if isinstance(credits, dict) else {}
