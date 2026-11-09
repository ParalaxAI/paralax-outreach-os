"""In-memory WAHA server behind ``httpx.MockTransport``: sessions, QR, sendText, chats, messages,
check-exists.

Shapes follow waha.devlike.pro/docs (10 Nov 2026). Nothing leaves the process; nothing is ever sent.
"""

from __future__ import annotations

import itertools
import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote

import httpx

from paralax.adapters.impl.waha import WahaClient, WahaWhatsApp

BASE = "http://waha.test"
KEY = "test-waha-key"
PNG = b"\x89PNG\r\n\x1a\nfake-qr"
_ids = itertools.count(1)


@dataclass
class WahaEmulator:
    sessions: dict[str, str] = field(default_factory=dict)  # name -> status
    timelocks: dict[str, dict[str, Any]] = field(default_factory=dict)
    chats: dict[str, list[dict[str, Any]]] = field(default_factory=dict)  # session -> chat rows
    messages: dict[tuple[str, str], list[dict[str, Any]]] = field(default_factory=dict)
    on_whatsapp: set[str] = field(default_factory=set)  # digits
    requests: list[httpx.Request] = field(default_factory=list)
    fail_next: httpx.Response | Exception | None = None
    now: int = 1_794_211_200  # 2026-11-09 08:00 UTC

    # ------------------------------------------------------------ helpers
    def client(self) -> WahaWhatsApp:
        return WahaWhatsApp(WahaClient(BASE, KEY, transport=httpx.MockTransport(self.handle)))

    def sent(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests if r.url.path == "/api/sendText"]

    def add_chat(self, session: str, chat_id: str, *, text: str = "", from_me: bool = False) -> None:
        self.chats.setdefault(session, []).append(
            {"id": chat_id, "name": None, "conversationTimestamp": self.now}
        )
        if text:
            self.add_message(session, chat_id, text, from_me=from_me)

    def add_message(self, session: str, chat_id: str, text: str, *, from_me: bool = False) -> dict[str, Any]:
        self.now += 1
        m = {
            "id": f"{'true' if from_me else 'false'}_{chat_id}_M{next(_ids)}",
            "timestamp": self.now,
            "from": "me" if from_me else chat_id,
            "fromMe": from_me,
            "body": text,
        }
        self.messages.setdefault((session, chat_id), []).append(m)
        return m

    # ------------------------------------------------------------ server
    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail_next is not None:
            f, self.fail_next = self.fail_next, None
            if isinstance(f, Exception):
                raise f
            return f
        if request.headers.get("X-Api-Key") != KEY:
            return httpx.Response(401, json={"message": "Unauthorized"})
        path = unquote(request.url.path)
        parts = path.strip("/").split("/")
        m = request.method
        if path == "/api/sessions" and m == "GET":
            return httpx.Response(200, json=[{"name": n, "status": s} for n, s in self.sessions.items()])
        if path == "/api/sessions" and m == "POST":
            body = json.loads(request.content)
            name = body["name"]
            if name in self.sessions:
                return httpx.Response(422, json={"message": "Session already exists"})
            self.sessions[name] = "SCAN_QR_CODE" if body.get("start", True) else "STOPPED"
            return httpx.Response(201, json={"name": name, "status": self.sessions[name]})
        if parts[:2] == ["api", "sessions"] and len(parts) >= 3:
            name = parts[2]
            if name not in self.sessions:
                return httpx.Response(404, json={"message": "Session not found"})
            if len(parts) == 3 and m == "GET":
                return httpx.Response(200, json={"name": name, "status": self.sessions[name]})
            action = parts[3]
            if action == "start":
                self.sessions[name] = "SCAN_QR_CODE"
                return httpx.Response(201, json={"name": name, "status": "SCAN_QR_CODE"})
            if action in ("stop", "logout"):
                self.sessions[name] = "STOPPED"
                return httpx.Response(201, json={})
            if action == "timelock":
                return httpx.Response(200, json=self.timelocks.get(name, {"isActive": False}))
        if path == "/api/sendText" and m == "POST":
            body = json.loads(request.content)
            if self.sessions.get(body["session"]) != "WORKING":
                return httpx.Response(422, json={"message": "Session status is not as expected"})
            chat_id = body["chatId"]
            msg = self.add_message(body["session"], chat_id, body["text"], from_me=True)
            return httpx.Response(201, json={"id": msg["id"], "body": body["text"], "fromMe": True})
        if path == "/api/contacts/check-exists":
            phone = request.url.params.get("phone", "")
            exists = phone in self.on_whatsapp
            return httpx.Response(
                200, json={"numberExists": exists, "chatId": f"{phone}@c.us" if exists else None}
            )
        if len(parts) >= 3 and parts[0] == "api":
            name = parts[1]
            if name not in self.sessions:
                return httpx.Response(404, json={"message": "Session not found"})
            if parts[2:4] == ["auth", "qr"]:
                if self.sessions[name] != "SCAN_QR_CODE":
                    return httpx.Response(422, json={"message": "not in SCAN_QR_CODE"})
                return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})
            if parts[2] == "chats" and len(parts) == 3:
                rows = self.chats.get(name, [])
                off = int(request.url.params.get("offset", 0))
                lim = int(request.url.params.get("limit", 50))
                return httpx.Response(200, json=rows[off : off + lim])
            if parts[2] == "chats" and len(parts) == 5 and parts[4] == "messages":
                rows = self.messages.get((name, parts[3]), [])
                gte = request.url.params.get("filter.timestamp.gte")
                if gte:
                    rows = [r for r in rows if r["timestamp"] >= int(gte)]
                off = int(request.url.params.get("offset", 0))
                lim = int(request.url.params.get("limit", 100))
                return httpx.Response(200, json=rows[off : off + lim])
        return httpx.Response(404, json={"message": f"no route {m} {path}"})
