"""NeverBounce single verification.

Docs: https://developers.neverbounce.com/reference/single-check (checked 2026-11-08)
- ``GET https://api.neverbounce.com/v4.2/single/check`` (the reference now lists v4.2; ``/v4/single/check`` is
  the older path of the same v4 API). Params: ``key`` (API key, query parameter), ``email``, ``timeout``
  (seconds; on timeout the result is ``unknown``), ``address_info``, ``credits_info``.
- Response: ``status`` ("success" or an error status), ``result`` (valid | invalid | disposable | catchall |
  unknown), ``flags`` (e.g. has_dns, has_dns_mx, role_account), ``suggested_correction``, ``execution_time``.
- Errors: the reference page does not document the error body; NeverBounce's SDK maps ``auth_failure``,
  ``throttle_triggered``, ``temp_unavail``, ``bad_referrer`` and ``general_failure`` statuses (HTTP 200 with
  ``status`` != success). Rate limits are not published on the reference page; we pace ourselves to 10
  requests/second (``RateLimiter``) and treat ``throttle_triggered``/429 as Retryable.
- Pricing (https://neverbounce.com/pricing, blocked to automated fetch): about USD 0.008 per verification
  at the smallest pay-as-you-go tier (unverified; metered as an estimate).
The key travels in the query string as documented; a filter on the httpx loggers masks ``key=``.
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
from paralax.orchestrator.errors import Permanent, Retryable

URL = "https://api.neverbounce.com/v4.2/single/check"
USD_PER_CHECK = 0.008
_RESULT = {
    "valid": "valid",
    "invalid": "invalid",
    "disposable": "disposable",
    "catchall": "catch_all",
    "unknown": "unknown",
}


class NeverBounceVerifier:
    name = "neverbounce"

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
            raise AdapterNotConfigured("NEVERBOUNCE_API_KEY is not set")
        self._key = api_key
        self.check_timeout_s = check_timeout_s
        self.limiter = limiter or RateLimiter(10, 1.0)
        self.clock = clock or SystemClock()
        self.meter = meter
        self._client = httpx.Client(timeout=check_timeout_s + 15, transport=transport)

    def verify(self, email: str) -> Verification:
        addr = normalize_email(email)
        if "@" not in addr:
            raise Permanent("email_verifier: not an email address")

        def call() -> Verification:
            self.limiter.wait()
            params = {"key": self._key, "email": addr, "timeout": self.check_timeout_s}
            data: dict[str, Any] = json_or_empty(
                read_request(self._client, "GET", URL, "neverbounce", params=params)
            )
            status = data.get("status")
            if status != "success":
                msg = str(data.get("message") or status)[:200]
                if status in ("auth_failure", "bad_referrer"):
                    raise AdapterAuthError(f"neverbounce: {status}: {msg}")
                if status in ("throttle_triggered", "temp_unavail", "general_failure"):
                    raise Retryable(f"neverbounce: {status}: {msg}")
                raise Permanent(f"neverbounce: unexpected status {status!r}: {msg}")
            flags = [str(f) for f in data.get("flags") or []]
            return Verification(
                email=addr,
                status=_RESULT.get(str(data.get("result")), "unknown"),  # type: ignore[arg-type]
                provider=self.name,
                role_account="role_account" in flags,
                suggested_correction=data.get("suggested_correction") or None,
                provider_raw={
                    k: v for k, v in data.items() if k in ("result", "flags", "suggested_correction")
                },
                checked_at=self.clock.now(),
            )

        return self.meter.call("email_verifier", self.name, call, cost_usd=USD_PER_CHECK, units=1)

    def close(self) -> None:
        self._client.close()


def _factory(ctx: Any) -> NeverBounceVerifier:
    key = adapter_settings().neverbounce_api_key.get_secret_value()
    return NeverBounceVerifier(key, clock=ctx.clock, meter=meter_for(ctx))


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("email_verifier", "neverbounce", _factory)
