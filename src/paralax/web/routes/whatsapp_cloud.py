"""Webhooks from Meta's WhatsApp Cloud API: ``GET`` (subscription handshake) and ``POST`` (events) on
``/webhooks/whatsapp-cloud``.

No login and no CSRF token (exempt in ``web/auth.py``): every delivery must carry Meta's signature instead.
Per Meta's webhook docs, ``X-Hub-Signature-256`` is ``sha256=`` plus the lower-case hex HMAC-SHA256 of the raw
request body, keyed with the app secret (``WHATSAPP_CLOUD_APP_SECRET``).

- ``GET``: Meta sends ``hub.mode=subscribe``, ``hub.verify_token`` and ``hub.challenge`` once when the
  webhook is
  set up. The challenge is echoed only when the token matches ``WHATSAPP_CLOUD_VERIFY_TOKEN`` (else 403).
- ``POST``: no app secret configured -> 503 (we never accept unsigned deliveries); missing or wrong
  signature ->
  401, nothing read or stored; body over 1 MB -> 413; not JSON -> 400; otherwise
  ``orchestrator.cloud_events.handle_event`` (idempotent) and 200.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy.orm import Session

from paralax.web.deps import get_db

log = logging.getLogger(__name__)

router = APIRouter()

PATH = "/webhooks/whatsapp-cloud"
SIGNATURE_HEADER = "x-hub-signature-256"
PREFIX = "sha256="
MAX_BODY = 1_000_000


def _setting(request: Request, state_name: str, field: str) -> str:
    override = getattr(request.app.state, state_name, None)
    if override is not None:
        return str(override)
    from paralax.adapters.impl._common import adapter_settings

    return getattr(adapter_settings(), field).get_secret_value()


def sign(secret: str, body: bytes) -> str:
    return PREFIX + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def signature_ok(secret: str, body: bytes, signature: str | None) -> bool:
    if not secret or not signature:
        return False
    return hmac.compare_digest(sign(secret, body), signature.strip().lower())


@router.get(PATH)
async def verify(request: Request):
    token = _setting(request, "whatsapp_cloud_verify_token", "whatsapp_cloud_verify_token")
    q = request.query_params
    given = q.get("hub.verify_token") or ""
    if not token or q.get("hub.mode") != "subscribe" or not hmac.compare_digest(token, given):
        return PlainTextResponse("forbidden", status_code=403)
    return PlainTextResponse(q.get("hub.challenge") or "")


@router.post(PATH)
async def deliver(request: Request, db: Session = Depends(get_db)):  # noqa: B008
    secret = _setting(request, "whatsapp_cloud_app_secret", "whatsapp_cloud_app_secret")
    if not secret:
        return JSONResponse({"ok": False, "error": "app secret not configured"}, status_code=503)
    body = await request.body()
    if len(body) > MAX_BODY:
        return JSONResponse({"ok": False, "error": "too large"}, status_code=413)
    if not signature_ok(secret, body, request.headers.get(SIGNATURE_HEADER)):
        log.warning("WhatsApp Cloud webhook rejected: bad or missing signature")
        return JSONResponse({"ok": False, "error": "bad signature"}, status_code=401)
    try:
        event = json.loads(body)
    except ValueError:
        return JSONResponse({"ok": False, "error": "not json"}, status_code=400)
    if not isinstance(event, dict):
        return JSONResponse({"ok": False, "error": "not an event"}, status_code=400)

    from paralax.orchestrator.cloud_events import handle_event

    result = handle_event(db, event, clock=request.app.state.clock)
    db.commit()
    return JSONResponse({"ok": True, **{k: v for k, v in result.items() if isinstance(v, str | int)}})
