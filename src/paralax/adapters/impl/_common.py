"""Shared plumbing for the real (HTTP) adapters: settings, metering, HTTP error mapping, rate limiting.

Secrets: API keys come only from the environment (``AdapterSettings``, a superset of ``core.config.Settings``)
or, for sending accounts, from the env var NAMED in ``SendingAccount.secret_ref``. Values are never logged:
a filter on the ``httpx``/``httpcore`` loggers strips credential query parameters from request lines.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import SecretStr

from paralax.core.clock import Clock, SystemClock
from paralax.core.config import Settings
from paralax.orchestrator.errors import Permanent, Retryable

log = logging.getLogger(__name__)


class AdapterSettings(Settings):
    """Adapter keys. (Kept here so the core Settings stay untouched; same .env file, same rules.)"""

    google_places_api_key: SecretStr = SecretStr("")
    apify_api_token: SecretStr = SecretStr("")
    outscraper_api_key: SecretStr = SecretStr("")
    neverbounce_api_key: SecretStr = SecretStr("")
    zerobounce_api_key: SecretStr = SecretStr("")
    unipile_dsn: str = ""
    unipile_api_key: SecretStr = SecretStr("")
    # Treg (treg.to): paid contact lookups for the Contact Finder trial (owner, 2 Dec 2026)
    treg_api_token: SecretStr = SecretStr("")
    treg_base_url: str = "https://treg.to"
    explee_api_key: SecretStr = SecretStr("")
    # WhatsApp via self-hosted WAHA (owner decision 10 Nov 2026); see adapters/impl/waha.py
    waha_base_url: str = "http://localhost:3000"
    waha_api_key: SecretStr = SecretStr("")
    waha_engine: str = "GOWS"
    waha_webhook_url: str = ""
    waha_webhook_secret: SecretStr = SecretStr("")
    # used only by the WAHA container (dashboard + Swagger login); read here so `paralax waha up` can check it
    waha_dashboard_username: str = ""
    waha_dashboard_password: SecretStr = SecretStr("")
    # WhatsApp via Meta's official Cloud API (owner, 16 Nov 2026; adapters/impl/whatsapp_cloud.py)
    whatsapp_cloud_access_token: SecretStr = SecretStr("")
    whatsapp_cloud_account_tokens: SecretStr = SecretStr("")  # JSON {phone_number_id: token} for client WABAs
    whatsapp_cloud_graph_version: str = "v23.0"
    whatsapp_cloud_app_secret: SecretStr = SecretStr("")  # signs webhook deliveries (X-Hub-Signature-256)
    whatsapp_cloud_verify_token: SecretStr = SecretStr("")  # the one-time webhook subscription handshake
    # Booking links (Day 5; adapters/impl/booking_calcom.py, booking_calendly.py)
    calcom_api_key: SecretStr = SecretStr("")
    calcom_webhook_secret: SecretStr = SecretStr("")
    calendly_token: SecretStr = SecretStr("")
    calendly_webhook_signing_key: SecretStr = SecretStr("")
    # Talking points (10 Nov): news search for dated, cited company / person news (web_search_brave.py)
    brave_search_api_key: SecretStr = SecretStr("")
    # Exa search (owner, 13 Nov 2026: the default web_search; web_search_exa.py)
    exa_api_key: SecretStr = SecretStr("")


def adapter_settings() -> AdapterSettings:
    return AdapterSettings()


class AdapterNotConfigured(RuntimeError):
    """The implementation can't be built (missing key or setting). The registry tries the next binding."""


class AdapterAuthError(Permanent):
    """The provider rejected our credentials (bad key, API not enabled, no credit). Not retried."""


# ---------------------------------------------------------------- log redaction

_CRED_QS = re.compile(r"(?i)([?&](?:key|api_key|apikey|token|access_token)=)[^&\s\"']+")


def redact_url(text: str) -> str:
    return _CRED_QS.sub(r"\1***", text)


class _QueryCredentialFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # never break logging
            return True
        red = redact_url(msg)
        if red != msg:
            record.msg, record.args = red, ()
        return True


_FILTER = _QueryCredentialFilter()
for _name in ("httpx", "httpcore"):
    _lg = logging.getLogger(_name)
    if _FILTER not in _lg.filters:
        _lg.addFilter(_FILTER)


# ---------------------------------------------------------------- metering


@dataclass
class Meter:
    """Wraps calls in ``metered_call`` when a DB session is available; otherwise just runs them."""

    session: Any = None
    clock: Clock | None = None
    campaign_id: str | None = None
    job_id: str | None = None

    def call[T](
        self,
        capability: str,
        implementation: str,
        fn: Callable[[], T],
        *,
        cost_usd: float,
        units: float,
        cost_of: Callable[[T], float] | None = None,
    ) -> T:
        """``cost_of``: the real price read from the answer (a vendor that bills per result, e.g. Treg)."""
        if self.session is None:
            return fn()
        from paralax.adapters.base import metered_call

        return metered_call(
            self.session,
            capability=capability,
            implementation=implementation,
            fn=fn,
            campaign_id=self.campaign_id,
            job_id=self.job_id,
            cost_usd=cost_usd,
            units=units,
            clock=self.clock or SystemClock(),
            cost_of=cost_of,
        )


NULL_METER = Meter()


# ---------------------------------------------------------------- rate limiting


class RateLimiter:
    """At most ``max_calls`` per ``per_seconds`` (sliding window), and at least ``min_interval`` apart."""

    def __init__(
        self,
        max_calls: int = 0,
        per_seconds: float = 1.0,
        *,
        min_interval: float = 0.0,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_calls, self.per_seconds, self.min_interval = max_calls, per_seconds, min_interval
        self._sleep, self._mono = sleep, monotonic
        self._calls: deque[float] = deque()
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = self._mono()
            if self.min_interval and self._calls:
                gap = self._calls[-1] + self.min_interval - now
                if gap > 0:
                    self._sleep(gap)
                    now = self._mono()
            if self.max_calls:
                while self._calls and self._calls[0] <= now - self.per_seconds:
                    self._calls.popleft()
                if len(self._calls) >= self.max_calls:
                    gap = self._calls[0] + self.per_seconds - now
                    if gap > 0:
                        self._sleep(gap)
                        now = self._mono()
            self._calls.append(now)
            keep = max(self.max_calls, 1)
            while len(self._calls) > keep:
                self._calls.popleft()


# ---------------------------------------------------------------- HTTP


def json_or_empty(r: httpx.Response) -> Any:
    try:
        return r.json() if r.content else {}
    except ValueError:
        return {}


def raise_for_read_status(r: httpx.Response, provider: str) -> None:
    """Error mapping for read-only (idempotent) data APIs: places, reviews, verifiers."""
    code = r.status_code
    if code < 400:
        return
    detail = redact_url(r.text[:300])
    where = f"{provider}: HTTP {code}"
    if code in (401, 402, 403):
        raise AdapterAuthError(f"{where} (credentials, billing or API not enabled): {detail}")
    if code in (408, 425, 429) or code >= 500:
        raise Retryable(f"{where}: {detail}")
    raise Permanent(f"{where}: {detail}")


def read_request(client: httpx.Client, method: str, url: str, provider: str, **kw: Any) -> httpx.Response:
    """An idempotent request: network errors and timeouts are Retryable (nothing to double-send)."""
    try:
        r = client.request(method, url, **kw)
    except httpx.TimeoutException as exc:
        raise Retryable(f"{provider}: timeout ({type(exc).__name__})") from exc
    except httpx.TransportError as exc:
        raise Retryable(f"{provider}: network error ({type(exc).__name__})") from exc
    raise_for_read_status(r, provider)
    return r


def meter_for(ctx: Any) -> Meter:
    """A Meter from a registry ``AdapterContext`` (metered only when the context carries a session)."""
    return Meter(session=ctx.session, clock=ctx.clock, campaign_id=ctx.campaign_id, job_id=ctx.job_id)
