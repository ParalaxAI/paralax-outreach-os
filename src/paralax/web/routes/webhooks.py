"""Webhooks from our own WAHA server: ``POST /webhooks/waha``.

No login and no CSRF token (exempt in ``web/auth.py``): every delivery must instead carry WAHA's HMAC header.
Per WAHA's docs (waha.devlike.pro/docs/how-to/events, "HMAC authentication"): ``X-Webhook-Hmac`` is the
HMAC-SHA512 of the raw request body with the shared key (``WAHA_WEBHOOK_SECRET`` here;
``WHATSAPP_HOOK_HMAC_KEY`` in the WAHA container), and ``X-Webhook-Hmac-Algorithm`` names the algorithm
(``sha512``). The digest is compared as lower-case hex (the docs' example is 128 hex characters; the encoding
itself is not spelled out).

- no key configured -> 503 (we never accept unsigned deliveries)
- missing or wrong signature, or another algorithm -> 401; nothing is read or stored
- body over 1 MB -> 413; not JSON -> 400
- otherwise ``orchestrator.waha_events.handle_event`` (idempotent) and 200 with a short result
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from paralax.web.deps import get_db

log = logging.getLogger(__name__)

router = APIRouter()

PATH = "/webhooks/waha"
HMAC_HEADER = "x-webhook-hmac"
HMAC_ALGORITHM_HEADER = "x-webhook-hmac-algorithm"
ALGORITHM = "sha512"
MAX_BODY = 1_000_000


def webhook_secret(request: Request) -> str:
    override = getattr(request.app.state, "waha_webhook_secret", None)
    if override is not None:
        return str(override)
    from paralax.adapters.impl._common import adapter_settings

    return adapter_settings().waha_webhook_secret.get_secret_value()


def sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha512).hexdigest()


def signature_ok(secret: str, body: bytes, signature: str | None, algorithm: str | None) -> bool:
    if not secret or not signature:
        return False
    if algorithm and algorithm.strip().lower() != ALGORITHM:
        return False
    return hmac.compare_digest(sign(secret, body), signature.strip().lower())


@router.post(PATH)
async def waha_webhook(request: Request, db: Session = Depends(get_db)):  # noqa: B008
    secret = webhook_secret(request)
    if not secret:
        return JSONResponse({"ok": False, "error": "webhook key not configured"}, status_code=503)
    body = await request.body()
    if len(body) > MAX_BODY:
        return JSONResponse({"ok": False, "error": "too large"}, status_code=413)
    if not signature_ok(
        secret, body, request.headers.get(HMAC_HEADER), request.headers.get(HMAC_ALGORITHM_HEADER)
    ):
        log.warning("WAHA webhook rejected: bad or missing signature")
        return JSONResponse({"ok": False, "error": "bad signature"}, status_code=401)
    try:
        event = json.loads(body)
    except ValueError:
        return JSONResponse({"ok": False, "error": "not json"}, status_code=400)
    if not isinstance(event, dict):
        return JSONResponse({"ok": False, "error": "not an event"}, status_code=400)

    from paralax.orchestrator.waha_events import handle_event
    from paralax.web.routes.waha_connect import waha_adapter

    result = handle_event(db, event, waha=waha_adapter(request), clock=request.app.state.clock)
    db.commit()
    return JSONResponse({"ok": True, **{k: v for k, v in result.items() if isinstance(v, str | int)}})
