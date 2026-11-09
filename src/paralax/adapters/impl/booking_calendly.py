"""Calendly booking links and webhooks (capability ``booking``, implementation ``calendly``).

Checked against Calendly's developer docs on 10 Nov 2026:
- Webhook signatures (https://developer.calendly.com/api-docs/overview/webhooks/webhook-signatures):
  VERIFIED: header ``Calendly-Webhook-Signature: t=<unix seconds>,v1=<signature>``; the signed payload is
  ``t + "." + <raw JSON body>``; HMAC-SHA256 with the webhook signing key; hex digest (the docs' Node example
  uses ``digest('hex')``). The docs' examples reject deliveries older than 3 minutes; we use the same window.
- Webhook payload (https://developer.calendly.com/api-docs/calendly-api/webhooks/get-sample-webhook-data):
  VERIFIED: top level ``event`` (``invitee.created`` / ``invitee.canceled``), ``created_at``, ``created_by``,
  ``payload``; payload ``email``, ``name``, ``uri`` (the invitee), ``event`` (the scheduled event URI),
  ``scheduled_event.start_time``, ``tracking.utm_source/utm_medium/utm_campaign/utm_content/utm_term``,
  ``status``, ``cancel_url``, ``reschedule_url``.
  UNVERIFIED: that ``utm_*`` query parameters on the scheduling link land in ``payload.tracking`` (Calendly's
  help centre describes UTM tracking on booking links; the API reference only lists the fields). We tag the
  link with ``utm_source=paralax&utm_content=plx-<lead id>``; when it does not come back, the invitee's
  email is matched instead. UNVERIFIED: ``payload.rescheduled`` (boolean on a cancellation that is really a
  reschedule) — read if present, never required.
- Event types (https://developer.calendly.com/api-docs/calendly-api/event-types/list-event-types):
  VERIFIED: ``GET https://api.calendly.com/event_types`` with ``Authorization: Bearer <token>`` (OAuth or a
  personal access token, scope ``event_types:read``); ``user`` or ``organization`` is required; items in
  ``collection`` have ``active``, ``name``, ``slug``, ``scheduling_url``, ``uri``.

Settings (``.env``): ``CALENDLY_TOKEN`` (needed to build the adapter), ``CALENDLY_WEBHOOK_SIGNING_KEY`` (the
webhook route refuses deliveries without it). Binding config (no secrets): ``link`` (the owner's scheduling
link; when set, no API call is made), or ``user_uri`` (+ optional ``event_slug``) to look it up.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timedelta
from typing import Any

import httpx

from paralax.adapters.capabilities.booking import BookingEvent, add_query, is_https_url, lead_id_from_ref
from paralax.adapters.impl._common import (
    NULL_METER,
    AdapterNotConfigured,
    Meter,
    adapter_settings,
    json_or_empty,
    meter_for,
    read_request,
)

API_BASE = "https://api.calendly.com"
SIGNATURE_HEADER = "calendly-webhook-signature"
TOLERANCE = timedelta(minutes=3)


def sign(secret: str, body: bytes, timestamp: int) -> str:
    msg = f"{timestamp}.".encode() + body
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def signature_header(secret: str, body: bytes, timestamp: int) -> str:
    return f"t={timestamp},v1={sign(secret, body, timestamp)}"


def verify_signature(secret: str, body: bytes, headers: Any, *, now: datetime | None = None) -> bool:
    raw = (headers.get(SIGNATURE_HEADER) or "").strip()
    if not secret or not raw:
        return False
    parts: dict[str, str] = {}
    for item in raw.split(","):
        k, _, v = item.strip().partition("=")
        parts.setdefault(k, v)
    t, v1 = parts.get("t", ""), parts.get("v1", "").lower()
    if not t.isdigit() or not v1:
        return False
    if now is not None and abs(now.timestamp() - int(t)) > TOLERANCE.total_seconds():
        return False  # replayed or badly delayed delivery
    return hmac.compare_digest(sign(secret, body, int(t)), v1)


def _dt(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None


def parse_event(payload: dict[str, Any]) -> BookingEvent | None:
    name = str(payload.get("event") or "")
    body = payload.get("payload")
    if not name or not isinstance(body, dict):
        return None
    if name == "invitee.created":
        kind = "booked"
    elif name == "invitee.canceled":
        kind = "rescheduled" if body.get("rescheduled") is True else "cancelled"
    else:
        kind = "other"
    tracking = body.get("tracking") if isinstance(body.get("tracking"), dict) else {}
    lead_id = lead_id_from_ref(tracking.get("utm_content")) or lead_id_from_ref(tracking.get("utm_term"))
    sched = body.get("scheduled_event") if isinstance(body.get("scheduled_event"), dict) else {}
    email = str(body.get("email") or "").strip().lower()
    return BookingEvent(
        provider="calendly",
        kind=kind,
        provider_event=name[:64],
        booking_uid=str(body.get("uri") or body.get("event") or "")[:128],
        start_at=_dt(sched.get("start_time")),
        lead_id=lead_id,
        attendee_emails=[email] if email else [],
    )


class CalendlyBooking:
    name = "calendly"

    def __init__(
        self,
        token: str,
        *,
        config: dict[str, Any] | None = None,
        transport: httpx.BaseTransport | None = None,
        meter: Meter = NULL_METER,
    ) -> None:
        if not token:
            raise AdapterNotConfigured("CALENDLY_TOKEN is not set")
        self._token = token
        self.config = dict(config or {})
        self.meter = meter
        self._client = httpx.Client(timeout=20, transport=transport)

    def _lookup(self) -> str | None:
        user = self.config.get("user_uri")
        if not user:
            return None
        slug = self.config.get("event_slug")

        def call() -> str | None:
            r = read_request(
                self._client,
                "GET",
                f"{API_BASE}/event_types",
                "calendly",
                params={"user": user, "active": "true"},
                headers={"Authorization": f"Bearer {self._token}"},
            )
            items = json_or_empty(r).get("collection") or []
            for et in items if isinstance(items, list) else []:
                if not isinstance(et, dict) or et.get("active") is False:
                    continue
                if slug and et.get("slug") != slug:
                    continue
                if is_https_url(et.get("scheduling_url")):
                    return str(et["scheduling_url"])
            return None

        return self.meter.call("booking", self.name, call, cost_usd=0.0, units=1)

    def scheduling_link(self, *, lead_ref: str | None = None, fallback: str | None = None) -> str | None:
        base = self.config.get("link") or fallback or self._lookup()
        if not is_https_url(base):
            return None
        if not lead_ref:
            return str(base)
        return add_query(str(base), {"utm_source": "paralax", "utm_content": lead_ref})

    def parse_event(self, payload: dict[str, Any]) -> BookingEvent | None:
        return parse_event(payload)


def _factory(ctx: Any) -> CalendlyBooking:
    return CalendlyBooking(
        adapter_settings().calendly_token.get_secret_value(), config=ctx.config, meter=meter_for(ctx)
    )


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("booking", "calendly", _factory)
