"""A respx-backed emulator of the Unipile endpoints we use, with responses shaped like the API reference.

State lives in a FakeChatProvider (the oracle), so the fake and the real client can be checked against the
same scenario.
"""

from __future__ import annotations

import json
import re

import httpx
import respx

from paralax.adapters.impl.chat_fake import FakeChatProvider

DSN = "api8.unipile.com:13851"
BASE = f"https://{DSN}/api/v1"


def form(request: httpx.Request) -> dict[str, str]:
    """Decode a multipart/form-data body (text fields only)."""
    ctype = request.headers["content-type"]
    boundary = ctype.split("boundary=", 1)[1].encode()
    out: dict[str, str] = {}
    for part in request.content.split(b"--" + boundary):
        m = re.search(rb'name="([^"]+)"\r\n\r\n(.*)\r\n$', part, re.S)
        if m:
            out[m.group(1).decode()] = m.group(2).decode()
    return out


def _iso(dt) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def install(router: respx.MockRouter, oracle: FakeChatProvider, *, account_type: str = "WHATSAPP") -> None:
    def chat_json(c) -> dict:
        return {
            "object": "Chat",
            "id": c.chat_id,
            "account_id": c.account_id,
            "account_type": account_type,
            "provider_id": c.attendee_provider_id,
            "attendee_provider_id": c.attendee_provider_id,
            "name": None,
            "type": 1 if c.is_group else 0,
            "timestamp": _iso(oracle.now),
            "unread_count": 0,
            "archived": 0,
            "read_only": 0,
        }

    def disconnected(account_id: str) -> httpx.Response | None:
        if oracle.accounts.get(account_id, "OK") != "OK":
            return httpx.Response(401, json={"status": 401, "type": "errors/disconnected_account"})
        return None

    def start_chat(request: httpx.Request) -> httpx.Response:
        f = form(request)
        if (r := disconnected(f["account_id"])) is not None:
            return r
        attendee = f["attendees_ids"]
        if account_type == "WHATSAPP":
            attendee = "+" + attendee.split("@")[0]
        res = oracle.start_chat(f["account_id"], attendee, f["text"])
        return httpx.Response(
            201, json={"object": "ChatStarted", "chat_id": res.chat_id, "message_id": res.message_id}
        )

    def send_msg(request: httpx.Request, chat_id: str) -> httpx.Response:
        if chat_id not in oracle.chats:
            return httpx.Response(
                404, json={"status": 404, "type": "errors/resource_not_found", "title": "x"}
            )
        res = oracle.send_in_chat(chat_id, form(request)["text"])
        return httpx.Response(201, json={"object": "MessageSent", "message_id": res.message_id})

    def list_chats(request: httpx.Request) -> httpx.Response:
        p = request.url.params
        page = oracle.list_chats(p["account_id"], limit=int(p.get("limit", 50)), cursor=p.get("cursor"))
        return httpx.Response(
            200,
            json={"object": "ChatList", "items": [chat_json(c) for c in page.items], "cursor": page.cursor},
        )

    def list_messages(request: httpx.Request, chat_id: str) -> httpx.Response:
        rows = oracle.messages.get(chat_id, [])
        items = [
            {
                "object": "Message",
                "id": m.message_id,
                "chat_id": chat_id,
                "sender_id": m.sender_id or "me",
                "text": m.text,
                "timestamp": _iso(m.sent_at),
                "is_sender": 1 if m.is_from_us else 0,
                "attachments": [],
            }
            for m in reversed(rows)  # newest first, as the API returns them
        ]
        return httpx.Response(200, json={"object": "MessageList", "items": items, "cursor": None})

    def account(request: httpx.Request, account_id: str) -> httpx.Response:
        if account_id not in oracle.accounts:
            return httpx.Response(404, json={"status": 404, "type": "errors/resource_not_found"})
        return httpx.Response(
            200,
            json={
                "object": "Account",
                "type": account_type,
                "id": account_id,
                "name": "Ronit",
                "created_at": "2026-11-01T00:00:00.000Z",
                "connection_params": {"im": {}},
                "groups": [],
                "sources": [{"id": f"{account_id}_MESSAGING", "status": oracle.accounts[account_id]}],
            },
        )

    def invite(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if (r := disconnected(body["account_id"])) is not None:
            return r
        res = oracle.send_invitation(body["account_id"], body["provider_id"], body.get("message", ""))
        return httpx.Response(200, json={"object": "UserInvitationSent", "invitation_id": res.invitation_id})

    router.post(f"{BASE}/chats").mock(side_effect=start_chat)
    router.post(url__regex=rf"{re.escape(BASE)}/chats/(?P<chat_id>[^/]+)/messages").mock(side_effect=send_msg)
    router.get(url__regex=rf"{re.escape(BASE)}/chats/(?P<chat_id>[^/?]+)/messages").mock(
        side_effect=list_messages
    )
    router.get(url__regex=rf"{re.escape(BASE)}/chats(\?.*)?$").mock(side_effect=list_chats)
    router.get(url__regex=rf"{re.escape(BASE)}/accounts/(?P<account_id>[^/?]+)").mock(side_effect=account)
    router.post(f"{BASE}/users/invite").mock(side_effect=invite)
