"""ZeroBounce single validation.

Docs (checked 2026-11-08):
- https://www.zerobounce.net/docs/email-validation-api-quickstart/v2-validate-emails
  ``GET https://api.zerobounce.net/v2/validate?api_key=...&email=...&ip_address=``
  (``timeout`` 3-60 s optional).
  Response: ``address``, ``status`` (valid | invalid | catch-all | unknown | spamtrap | abuse | do_not_mail),
  ``sub_status`` (e.g. role_based, role_based_catch_all, disposable, toxic, global_suppression, possible_trap,
  timeout_exceeded ...), ``did_you_mean``, ``processed_at``. Errors come back as HTTP 200 with an
  ``error`` field (e.g. invalid API key), so the body is checked, not just the status code.
- Rate limits: https://www.zerobounce.net/docs/api-dashboard - validate endpoints allow **80,000 requests per
  10 seconds**, exceeding it blocks for 1 minute; **200 bad-key requests in 1 hour block for 1 hour**.
  We cap at 80,000/10 s client-side and stop on the first auth error (AdapterAuthError, never retried).
- Pricing: https://www.zerobounce.net/email-validation-pricing - pay as you go from **USD 39 per 2,000** (USD
  0.0195 each); unknown results are not charged.
"""

from __future__ import annotations

from typing import Any

import httpx

from paralax.adapters.capabilities.email_verifier import Verification
from paralax.adapters.impl._common import (
    NULL_METER,
    AdapterAuthError,
    AdapterNotConfigured,
    Meter,
    RateLimiter,
    adapter_settings,
    json_or_empty,
    meter_for,
    read_request,
)
from paralax.core.clock import Clock, SystemClock
from paralax.domain.normalize import normalize_email
from paralax.orchestrator.errors import Permanent

URL = "https://api.zerobounce.net/v2/validate"
USD_PER_CHECK = 39.0 / 2000

_ROLE_SUB = {"role_based", "role_based_catch_all"}


def map_status(status: str, sub_status: str) -> str:
    s, sub = (status or "").lower(), (sub_status or "").lower()
    if s == "valid":
        return "valid"
    if s == "catch-all":
        return "catch_all"
    if s == "unknown":
        return "unknown"
    if s == "do_not_mail":
        if sub == "disposable":
            return "disposable"
        if sub == "role_based_catch_all":
            return "catch_all"  # a catch-all domain is never "verified", even for a company contact
        if sub in _ROLE_SUB:
            return "role"
        return "invalid"  # toxic, global_suppression, possible_trap, mx_forward ...
    return "invalid"  # invalid, spamtrap, abuse


class ZeroBounceVerifier:
    name = "zerobounce"

    def __init__(
        self,
        api_key: str,
        *,
        check_timeout_s: int = 20,
        transport: httpx.BaseTransport | None = None,
        limiter: RateLimiter | None = None,
        clock: Clock | None = None,
        meter: Meter = NULL_METER,
    ) -> None:
        if not api_key:
            raise AdapterNotConfigured("ZEROBOUNCE_API_KEY is not set")
        self._key = api_key
        self.check_timeout_s = check_timeout_s
        self.limiter = limiter or RateLimiter(80_000, 10.0)
        self.clock = clock or SystemClock()
        self.meter = meter
        self._client = httpx.Client(timeout=check_timeout_s + 15, transport=transport)

    def verify(self, email: str) -> Verification:
        addr = normalize_email(email)
        if "@" not in addr:
            raise Permanent("email_verifier: not an email address")

        def call() -> Verification:
            self.limiter.wait()
            params = {"api_key": self._key, "email": addr, "ip_address": "", "timeout": self.check_timeout_s}
            data: dict[str, Any] = json_or_empty(
                read_request(self._client, "GET", URL, "zerobounce", params=params)
            )
            if data.get("error"):
                err = str(data["error"])[:200]
                if "key" in err.lower() or "credit" in err.lower():
                    raise AdapterAuthError(f"zerobounce: {err}")
                raise Permanent(f"zerobounce: {err}")
            sub = str(data.get("sub_status") or "")
            return Verification(
                email=addr,
                status=map_status(str(data.get("status") or ""), sub),  # type: ignore[arg-type]
                provider=self.name,
                role_account=sub in _ROLE_SUB,
                suggested_correction=data.get("did_you_mean") or None,
                provider_raw={k: data.get(k) for k in ("status", "sub_status", "did_you_mean") if k in data},
                checked_at=self.clock.now(),
            )

        return self.meter.call("email_verifier", self.name, call, cost_usd=USD_PER_CHECK, units=1)

    def close(self) -> None:
        self._client.close()


def _factory(ctx: Any) -> ZeroBounceVerifier:
    key = adapter_settings().zerobounce_api_key.get_secret_value()
    return ZeroBounceVerifier(key, clock=ctx.clock, meter=meter_for(ctx))


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("email_verifier", "zerobounce", _factory)
