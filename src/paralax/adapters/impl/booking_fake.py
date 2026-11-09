"""Deterministic booking provider for tests and the demo. Never books anything.

Config: ``link`` (default ``https://booking.example/paralax/20min``).
The link is tagged ``?ref=plx-<lead id>``.
``parse_event`` reads a simple body: ``{"event": "booked"|"cancelled"|"rescheduled", "uid": str,
"ref": "plx-<lead id>", "email": str, "start": ISO-8601}``. It is not exposed as a webhook route.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from paralax.adapters.capabilities.booking import BookingEvent, add_query, is_https_url, lead_id_from_ref

DEFAULT_LINK = "https://booking.example/paralax/20min"


class FakeBooking:
    name = "fake"

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = dict(config or {})
        self.links_given: list[str] = []

    def scheduling_link(self, *, lead_ref: str | None = None, fallback: str | None = None) -> str | None:
        base = self.config.get("link") or fallback or DEFAULT_LINK
        if not is_https_url(base):
            return None
        link = add_query(str(base), {"ref": lead_ref}) if lead_ref else str(base)
        self.links_given.append(link)
        return link

    def parse_event(self, payload: dict[str, Any]) -> BookingEvent | None:
        kind = str(payload.get("event") or "")
        if kind not in ("booked", "cancelled", "rescheduled"):
            return None
        start = payload.get("start")
        email = str(payload.get("email") or "").strip().lower()
        return BookingEvent(
            provider="fake",
            kind=kind,
            provider_event=kind,
            booking_uid=str(payload.get("uid") or ""),
            start_at=datetime.fromisoformat(str(start)) if start else None,
            lead_id=lead_id_from_ref(payload.get("ref")),
            attendee_emails=[email] if email else [],
        )


def _factory(ctx: Any) -> FakeBooking:
    return FakeBooking(ctx.config)


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("booking", "fake", _factory)
