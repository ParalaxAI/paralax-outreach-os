"""In-memory inbox: ``mail[account address] = [(uid, raw RFC 5322 bytes), ...]``."""

from __future__ import annotations

from typing import Any

from paralax.adapters.capabilities.inbox import InboundEmail, parse_inbound
from paralax.core.clock import Clock, SystemClock


class FakeInbox:
    name = "fake"

    def __init__(self, mail: dict[str, list[tuple[int, bytes]]] | None = None, *, clock: Clock | None = None):
        self.mail = mail or {}
        self.clock = clock or SystemClock()

    def deliver(self, address: str, raw: bytes) -> int:
        box = self.mail.setdefault(address, [])
        uid = (box[-1][0] + 1) if box else 1
        box.append((uid, raw))
        return uid

    def fetch_since(self, account: Any, last_uid: int) -> list[InboundEmail]:
        box = sorted(self.mail.get(account.address, []))
        return [
            parse_inbound(raw, uid=uid, uid_validity=1, now=self.clock.now())
            for uid, raw in box
            if uid > last_uid
        ]


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("inbox", "fake", lambda ctx: FakeInbox(ctx.config.get("mail"), clock=ctx.clock))
