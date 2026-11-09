"""Booking webhooks: ``POST /webhooks/booking/calcom`` and ``POST /webhooks/booking/calendly``.

No login and no CSRF token (exempt in ``web/auth.py``): every delivery must carry the provider's signature.
- Cal.com: ``x-cal-signature-256`` = HMAC-SHA256 of the raw body with ``CALCOM_WEBHOOK_SECRET``.
- Calendly: ``Calendly-Webhook-Signature: t=..,v1=..`` = HMAC-SHA256 of ``t + "." + body`` with
  ``CALENDLY_WEBHOOK_SIGNING_KEY``; deliveries older than 3 minutes are refused (replays).
(Field-level verification notes: ``adapters/impl/booking_calcom.py`` and ``booking_calendly.py``.)

- unknown provider -> 404; no key configured -> 503 (we never accept unsigned deliveries)
- missing or wrong signature -> 401; nothing is read or stored
- body over 1 MB -> 413; not JSON -> 400
- otherwise ``services.booking.handle_booking_event`` (idempotent) and 200 with a short result
"""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from paralax.web.deps import get_db

log = logging.getLogger(__name__)

router = APIRouter()

PATHS = {"calcom": "/webhooks/booking/calcom", "calendly": "/webhooks/booking/calendly"}
MAX_BODY = 1_000_000


def _module(provider: str):  # type: ignore[no-untyped-def]
    if provider == "calcom":
        from paralax.adapters.impl import booking_calcom as mod
    elif provider == "calendly":
        from paralax.adapters.impl import booking_calendly as mod
    else:
        return None
    return mod


def webhook_secret(request: Request, provider: str) -> str:
    overrides = getattr(request.app.state, "booking_webhook_secrets", None)
    if isinstance(overrides, dict) and provider in overrides:
        return str(overrides[provider] or "")
    from paralax.adapters.impl._common import adapter_settings

    s = adapter_settings()
    if provider == "calcom":
        return s.calcom_webhook_secret.get_secret_value()
    return s.calendly_webhook_signing_key.get_secret_value()


@router.post("/webhooks/booking/{provider}")
async def booking_webhook(provider: str, request: Request, db: Session = Depends(get_db)):  # noqa: B008
    mod = _module(provider)
    if mod is None:
        return JSONResponse({"ok": False, "error": "unknown provider"}, status_code=404)
    secret = webhook_secret(request, provider)
    if not secret:
        return JSONResponse({"ok": False, "error": "webhook key not configured"}, status_code=503)
    body = await request.body()
    if len(body) > MAX_BODY:
        return JSONResponse({"ok": False, "error": "too large"}, status_code=413)
    clock = request.app.state.clock
    if not mod.verify_signature(secret, body, request.headers, now=clock.now()):
        log.warning("booking webhook (%s) rejected: bad or missing signature", provider)
        return JSONResponse({"ok": False, "error": "bad signature"}, status_code=401)
    try:
        payload = json.loads(body)
    except ValueError:
        return JSONResponse({"ok": False, "error": "not json"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"ok": False, "error": "not an event"}, status_code=400)
    ev = mod.parse_event(payload)
    if ev is None:
        return JSONResponse({"ok": True, "result": "ignored"})

    from paralax.services.booking import handle_booking_event

    result = handle_booking_event(db, ev, clock=clock)
    db.commit()
    return JSONResponse({"ok": True, **{k: v for k, v in result.items() if isinstance(v, str | int)}})
