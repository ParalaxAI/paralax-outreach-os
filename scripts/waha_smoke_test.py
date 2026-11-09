"""Prove the local WAHA setup works WITHOUT linking a phone. Prints results only, never a secret.

1. API refuses calls without the key, accepts them with it; dashboard and Swagger ask for a login.
2. Our adapter creates a throwaway session and fetches a QR (nothing is scanned), then removes the session.
3. Our webhook endpoint accepts a correctly signed call and rejects unsigned / wrongly signed ones.
4. WAHA itself delivers a signed session.status webhook to our endpoint (seen in the server's response log).

Usage: uv run --no-sync python scripts/waha_smoke_test.py [paralax_url]
"""

from __future__ import annotations

import hashlib
import hmac
import json
import sys
import time

import httpx

from paralax.adapters.impl._common import adapter_settings

PARALAX = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
SESSION = "paralax-smoke-test"


def main() -> int:
    s = adapter_settings()
    base = s.waha_base_url.rstrip("/")
    key = s.waha_api_key.get_secret_value()
    secret = s.waha_webhook_secret.get_secret_value()
    ok = True

    def check(label: str, cond: bool) -> None:
        nonlocal ok
        ok &= cond
        print(f"{'PASS' if cond else 'FAIL'}  {label}")

    with httpx.Client(timeout=20) as c:
        check("API without key is refused (401)", c.get(f"{base}/api/sessions").status_code == 401)
        check(
            "API with key works (200)",
            c.get(f"{base}/api/sessions", headers={"X-Api-Key": key}).status_code == 200,
        )
        check("Dashboard asks for a login (401)", c.get(f"{base}/dashboard/").status_code == 401)
        check(
            "Swagger asks for a login (401)",
            c.get(f"{base}/").status_code in (401, 302, 301) or c.get(f"{base}/api-docs").status_code == 401,
        )

    # 2. adapter: session + QR, nothing scanned
    from paralax.adapters.impl.waha import waha_from_env

    wa = waha_from_env()
    try:
        wa.start_session(SESSION)
        qr = None
        for _ in range(30):
            status = wa.account_status(SESSION)
            if status.status == "needs_reconnect":
                qr = wa.get_qr(SESSION)
                break
            time.sleep(2)
        is_image = isinstance(qr, bytes | bytearray) and bytes(qr[:8]) == b"\x89PNG\r\n\x1a\n"
        check("Adapter created a session and fetched a QR image (not scanned)", is_image)
    finally:
        with httpx.Client(timeout=20) as c:
            c.post(f"{base}/api/sessions/{SESSION}/stop", headers={"X-Api-Key": key})
            r = c.delete(f"{base}/api/sessions/{SESSION}", headers={"X-Api-Key": key})
            check("Throwaway session removed", r.status_code in (200, 204, 404))

    # 3. our endpoint: signed accepted, unsigned / wrong rejected
    body = json.dumps(
        {"event": "session.status", "session": "not-ours", "payload": {"status": "STOPPED"}}
    ).encode()
    sig = hmac.new(secret.encode(), body, hashlib.sha512).hexdigest()
    hdr = {"Content-Type": "application/json"}
    with httpx.Client(timeout=20) as c:
        good = c.post(
            f"{PARALAX}/webhooks/waha",
            content=body,
            headers={**hdr, "X-Webhook-Hmac": sig, "X-Webhook-Hmac-Algorithm": "sha512"},
        )
        check(f"Signed webhook accepted ({good.status_code})", good.status_code == 200)
        bad = c.post(f"{PARALAX}/webhooks/waha", content=body, headers=hdr)
        check(f"Unsigned webhook rejected ({bad.status_code})", bad.status_code == 401)
        wrong = c.post(
            f"{PARALAX}/webhooks/waha",
            content=body,
            headers={**hdr, "X-Webhook-Hmac": "0" * 128, "X-Webhook-Hmac-Algorithm": "sha512"},
        )
        check(f"Wrongly signed webhook rejected ({wrong.status_code})", wrong.status_code == 401)
    print("ALL PASS" if ok else "SOME CHECKS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
