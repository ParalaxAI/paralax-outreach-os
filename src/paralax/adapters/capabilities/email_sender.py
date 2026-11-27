"""Email sender capability. Implementations: fake (tests/demo), own SMTP over pre-warmed inboxes (Day 2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class OutboundEmail:
    message_id: str
    idempotency_key: str
    from_address: str
    from_name: str
    to_address: str
    subject: str
    body_text: str
    in_reply_to: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    # Follow-ups: Message-IDs of the earlier messages in the thread, oldest first (RFC 5322 References).
    references: tuple[str, ...] = ()
    # Where "unsubscribe" mail goes (List-Unsubscribe mailto). Defaults to the from address.
    unsubscribe_address: str | None = None
    # One-click unsubscribe (RFC 8058): an HTTPS address that stops all contact when POSTed to. When set, the
    # message also carries List-Unsubscribe-Post, so the mail app can show its own Unsubscribe button.
    unsubscribe_url: str | None = None
    # Lets a multi-account sender (SMTP) pick the account without a lookup by from address.
    sending_account_id: str | None = None


class EmailSender(Protocol):
    def send(self, email: OutboundEmail) -> dict[str, str]:
        """Send one email. Returns at least {"provider_message_id": ...}.

        Raise ChannelProblem for account/connection problems (pauses the account, requeues the job),
        OutcomeUnknown if the provider may or may not have accepted it (never resent), Permanent for
        a bad recipient.
        """
        ...
