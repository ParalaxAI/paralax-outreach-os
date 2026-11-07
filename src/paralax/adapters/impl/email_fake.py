"""Fake email sender for tests and the demo database. Never touches the network."""

from __future__ import annotations

from paralax.adapters.capabilities.email_sender import OutboundEmail

SENT: list[OutboundEmail] = []


class FakeEmailSender:
    def __init__(self, sink: list[OutboundEmail] | None = None) -> None:
        self.sink = SENT if sink is None else sink

    def send(self, email: OutboundEmail) -> dict[str, str]:
        self.sink.append(email)
        return {"provider_message_id": f"fake-{email.idempotency_key}"}
