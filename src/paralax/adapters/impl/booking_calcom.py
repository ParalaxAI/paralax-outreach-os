"""Cal.com booking links and webhooks (capability ``booking``, implementation ``calcom``).

Checked against Cal.com's docs on 10 Nov 2026:
- Webhooks (https://cal.com/docs/developing/guides/automation/webhooks):
  VERIFIED: signature header ``x-cal-signature-256``, an HMAC-SHA256 of the RAW request body with the
  webhook's secret; triggers ``BOOKING_CREATED``, ``BOOKING_CANCELLED``, ``BOOKING_RESCHEDULED``; body
  ``{"triggerEvent", "createdAt", "payload": {"uid", "startTime", "endTime", "attendees", "responses",
  "metadata", ...}}``.
  UNVERIFIED: the digest's encoding (the page does not say hex or base64). We accept lower-case hex, the
  encoding Cal.com's own example code produces (``digest("hex")``), and compare in constant time.
  UNVERIFIED: ``attendees[].email`` (the field name is in the example payload but not specified field by
  field); used only as a fallback when our reference did not come back.
- Booking links carry metadata: ``?metadata[key]=value`` on the booking link comes back as
  ``payload.metadata.key`` (older Cal.com webhook docs and the current embed docs; UNVERIFIED against the
  current webhook reference). We send ``metadata[paralax_ref]=plx-<lead id>``.
- Event types API v2 (https://cal.com/docs/api-reference/v2/event-types/get-all-event-types):
  VERIFIED: ``GET /v2/event-types`` with ``Authorization: Bearer cal_...`` and the required header
  ``cal-api-version: 2026-06-12``; query ``username`` + ``eventSlug``; response ``{"status", "data": [...]}``
  where each event type has a required ``bookingUrl`` (e.g. ``https://cal.com/john-doe/30min``).
  UNVERIFIED: the base URL ``https://api.cal.com`` (the reference's server list is empty; it is the documented
  host elsewhere in Cal.com's docs).

Settings (``.env``): ``CALCOM_API_KEY`` (needed to build the adapter), ``CALCOM_WEBHOOK_SECRET`` (the webhook
route refuses deliveries without it). Binding config (no secrets): ``link`` (the owner's booking link; when
set, no API call is made), or ``username`` + ``event_slug`` to look the link up.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime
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

API_BASE = "https://api.cal.com"
API_VERSION = "2026-06-12"
SIGNATURE_HEADER = "x-cal-signature-256"
REF_PARAM = "metadata[paralax_ref]"
REF_KEY = "paralax_ref"
_KINDS = {"BOOKING_CREATED": "booked", "BOOKING_CANCELLED": "cancelled", "BOOKING_RESCHEDULED": "rescheduled"}


def sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def verify_signature(secret: str, body: bytes, headers: Any, *, now: datetime | None = None) -> bool:
    """Cal.com does not sign a timestamp, so there is no replay window; idempotency covers repeats."""
    sig = (headers.get(SIGNATURE_HEADER) or "").strip().lower()
    if not secret or not sig:
        return False
    return hmac.compare_digest(sign(secret, body), sig)


def _dt(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None


def parse_event(payload: dict[str, Any]) -> BookingEvent | None:
    trigger = str(payload.get("triggerEvent") or "")
    if not trigger:
        return None
    body = payload.get("payload")
    body = body if isinstance(body, dict) else payload  # MEETING_* events are flat
    meta = body.get("metadata") if isinstance(body.get("metadata"), dict) else {}
    responses = body.get("responses") if isinstance(body.get("responses"), dict) else {}
    lead_id = lead_id_from_ref(meta.get(REF_KEY)) or lead_id_from_ref(responses.get(REF_KEY))
    emails = [
        str(a.get("email")).strip().lower()
        for a in (body.get("attendees") or [])
        if isinstance(a, dict) and a.get("email")
    ]
    return BookingEvent(
        provider="calcom",
        kind=_KINDS.get(trigger, "other"),
        provider_event=trigger[:64],
        booking_uid=str(body.get("uid") or "")[:128],
        start_at=_dt(body.get("startTime")),
        lead_id=lead_id,
        attendee_emails=emails,
    )


class CalcomBooking:
    name = "calcom"

    def __init__(
        self,
        api_key: str,
        *,
        config: dict[str, Any] | None = None,
        transport: httpx.BaseTransport | None = None,
        meter: Meter = NULL_METER,
    ) -> None:
        if not api_key:
            raise AdapterNotConfigured("CALCOM_API_KEY is not set")
        self._key = api_key
        self.config = dict(config or {})
        self.meter = meter
        self._client = httpx.Client(timeout=20, transport=transport)

    def _lookup(self) -> str | None:
        user, slug = self.config.get("username"), self.config.get("event_slug")
        if not user or not slug:
            return None

        def call() -> str | None:
            r = read_request(
                self._client,
                "GET",
                f"{API_BASE}/v2/event-types",
                "calcom",
                params={"username": user, "eventSlug": slug},
                headers={"Authorization": f"Bearer {self._key}", "cal-api-version": API_VERSION},
            )
            data = json_or_empty(r).get("data") or []
            for et in data if isinstance(data, list) else []:
                if isinstance(et, dict) and is_https_url(et.get("bookingUrl")):
                    return str(et["bookingUrl"])
            return None

        return self.meter.call("booking", self.name, call, cost_usd=0.0, units=1)

    def scheduling_link(self, *, lead_ref: str | None = None, fallback: str | None = None) -> str | None:
        base = self.config.get("link") or fallback or self._lookup()
        if not is_https_url(base):
            return None
        return add_query(str(base), {REF_PARAM: lead_ref}) if lead_ref else str(base)

    def parse_event(self, payload: dict[str, Any]) -> BookingEvent | None:
        return parse_event(payload)


def _factory(ctx: Any) -> CalcomBooking:
    return CalcomBooking(
        adapter_settings().calcom_api_key.get_secret_value(), config=ctx.config, meter=meter_for(ctx)
    )


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("booking", "calcom", _factory)
