"""Booking links and booking webhooks (capability ``booking``).

What it is for (Conversation Manager CM-018 / CM-027, defaults ``meetings.booking_link``):
- ``scheduling_link(lead_ref=..., fallback=...)`` gives the self-service booking link for a campaign, tagged
  with an opaque reference to the lead so the booking webhook can be matched back to the lead. The link comes
  from the binding's config (``link``), else the owner-approved Gate 4 value ``meetings.booking_link``
  (passed in as ``fallback``), else (real providers only) the provider's API.
- ``parse_event(payload)`` turns a provider's webhook delivery into a ``BookingEvent``. Signature checking is
  done by the webhook route BEFORE parsing (``verify_signature`` in each implementation module).

Locked rules every implementation keeps:
- agents NEVER book on someone's behalf: this capability only hands out a link the prospect uses themselves,
  and reads the provider's "booked" notification. There is no "create booking" method on purpose;
- no link → ``None``, and the Conversation Manager hands the meeting request to a human (current behaviour);
- a webhook without a valid signature is never read (the route rejects it first).

Implementations: ``fake`` (tests, demo), ``calcom`` and ``calendly`` (``AdapterNotConfigured`` without
``CALCOM_API_KEY`` / ``CALENDLY_TOKEN``). There is no production default and the fake is never picked
implicitly: a link is only used when a ``booking`` adapter binding exists (registry ``NO_IMPLICIT_FAKE``).
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Protocol, runtime_checkable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, Field

# Opaque reference carried through the booking page back to us: "plx-" + the lead id. Not personal data.
REF_PREFIX = "plx-"
_REF_RE = re.compile(r"\bplx-([0-9A-Za-z_-]{6,64})\b")


def lead_ref(lead_id: str | None) -> str | None:
    return f"{REF_PREFIX}{lead_id}" if lead_id else None


def lead_id_from_ref(value: Any) -> str | None:
    m = _REF_RE.search(str(value or ""))
    return m.group(1) if m else None


def add_query(url: str, params: dict[str, str]) -> str:
    """Append query parameters to a URL, keeping the ones already there."""
    parts = urlsplit(url)
    q = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in params]
    q += list(params.items())
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(q), parts.fragment))


def is_https_url(url: Any) -> bool:
    try:
        p = urlsplit(str(url or ""))
    except ValueError:
        return False
    return p.scheme == "https" and bool(p.netloc)


class BookingEvent(BaseModel):
    provider: str
    kind: str  # booked | cancelled | rescheduled | other
    provider_event: str = ""  # the provider's own event name, e.g. BOOKING_CREATED / invitee.created
    booking_uid: str = ""  # the provider's id for this booking (idempotency key with the provider)
    start_at: datetime | None = None
    lead_id: str | None = None  # from our reference in the link, when it came back
    attendee_emails: list[str] = Field(default_factory=list)


@runtime_checkable
class BookingProvider(Protocol):
    name: str

    def scheduling_link(self, *, lead_ref: str | None = None, fallback: str | None = None) -> str | None:
        """The booking link to send (tagged with ``lead_ref`` when given), or None when none is configured."""
        ...

    def parse_event(self, payload: dict[str, Any]) -> BookingEvent | None:
        """A verified webhook body → a BookingEvent (None if it isn't a booking event we understand)."""
        ...
