"""Website reader on Scrapling (https://github.com/D4Vinci/Scrapling); owner decision 5 Dec 2026.

Two steps per page:
1. Scrapling's ``Fetcher`` (curl_cffi, browser-like TLS and headers): fast, no browser.
2. Only when that page is empty (a JavaScript-only site) or refused (403 / 429 / 503): Scrapling's
   ``StealthyFetcher``, a headless Chromium that runs the page's JavaScript.

Kept from the polite reader (``PoliteFetcher``, which this class extends):
- robots.txt is read and honoured per host (``respect_robots``, on unless a binding turns it off);
- per-host pacing (never below 2 s between requests to one host);
- body cap (``Page.truncated``), GET only, no login, no form submission.

Not done, on purpose: no CAPTCHA or Cloudflare challenge is solved (``solve_cloudflare`` stays off). A page
that still shows a challenge after the browser step raises ``BotCheck`` (Permanent), and the agent records the
site as unreadable rather than getting past it.

The browser step needs Chromium (``scrapling install``; the Docker image runs it). When it isn't there, the
result of step 1 is returned as it is.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from paralax.adapters.capabilities.web_fetch import Page, RobotsDisallowed, html_to_text
from paralax.adapters.impl.web_fetch_httpx import _TEXTUAL, MIN_INTERVAL_FLOOR_S, PoliteFetcher
from paralax.orchestrator.errors import Permanent, Retryable

log = logging.getLogger(__name__)

# a page with less readable text than this is treated as "needs JavaScript"
MIN_TEXT_CHARS = 200
_RETRY_IN_BROWSER = (403, 429, 503)
# a challenge marker counts only on a refused or near-empty page (a real page may carry reCAPTCHA on its form)
_CHALLENGE = re.compile(
    r"(cf-chl-|challenges\.cloudflare\.com|<title>\s*just a moment|attention required! \| cloudflare|"
    r"g-recaptcha|h-captcha|hcaptcha\.com|px-captcha|captcha-delivery\.com|/_incapsula_resource|"
    r"verify you are human)",
    re.I,
)


class BotCheck(Permanent):
    """The site answered with a CAPTCHA / bot-check page. Not solved: the page counts as unreadable."""


@dataclass
class Raw:
    status: int
    final_url: str
    body: bytes
    content_type: str = ""
    encoding: str = "utf-8"


def _headers_ctype(headers: Any) -> str:
    h = {str(k).lower(): str(v) for k, v in dict(headers or {}).items()}
    return h.get("content-type", "").split(";")[0].strip().lower()


def _raw_from(resp: Any, url: str) -> Raw:
    body = resp.body if isinstance(resp.body, bytes) else str(resp.body or "").encode("utf-8")
    return Raw(
        status=int(resp.status or 0),
        final_url=str(resp.url or url),
        body=body,
        content_type=_headers_ctype(getattr(resp, "headers", {})),
        encoding=str(getattr(resp, "encoding", "") or "utf-8"),
    )


def scrapling_http_get(url: str, *, timeout: float) -> Raw:
    from scrapling.fetchers import Fetcher

    try:
        resp = Fetcher.get(url, timeout=timeout, follow_redirects=True, retries=1)
    except Exception as exc:  # curl_cffi raises its own error types
        raise Retryable(
            f"web_fetch: network error ({type(exc).__name__}) for {urlsplit(url).hostname}"
        ) from exc
    return _raw_from(resp, url)


def scrapling_browser_get(url: str, *, timeout: float) -> Raw | None:
    """Render the page in headless Chromium. None when the browser isn't installed or fails to start."""
    try:
        from scrapling.fetchers import StealthyFetcher

        resp = StealthyFetcher.fetch(
            url,
            headless=True,
            network_idle=True,
            timeout=int(timeout * 1000),
            solve_cloudflare=False,  # never solve challenges (module docstring)
            retries=1,
        )
    except Exception as exc:  # no Chromium, or the browser crashed: keep the plain result
        log.warning("web_fetch scrapling: browser step unavailable (%s)", type(exc).__name__)
        return None
    return _raw_from(resp, url)


class ScraplingFetcher(PoliteFetcher):
    name = "scrapling"

    def __init__(
        self,
        *,
        respect_robots: bool = True,
        use_browser: bool = True,
        http_get: Callable[..., Raw] = scrapling_http_get,
        browser_get: Callable[..., Raw | None] = scrapling_browser_get,
        timeout: float = 20.0,
        **kwargs: Any,
    ) -> None:
        super().__init__(timeout=timeout, **kwargs)
        self.respect_robots = respect_robots
        self.use_browser = use_browser
        self._http_get, self._browser_get = http_get, browser_get
        self._timeout = timeout

    @staticmethod
    def _text_of(raw: Raw) -> str:
        if raw.content_type and raw.content_type not in _TEXTUAL:
            return ""
        return html_to_text(raw.body.decode(raw.encoding or "utf-8", "replace"))

    def _needs_browser(self, raw: Raw) -> bool:
        if raw.status in _RETRY_IN_BROWSER:
            return True
        if raw.content_type and raw.content_type not in ("text/html", "application/xhtml+xml"):
            return False
        return 200 <= raw.status < 300 and len(self._text_of(raw)) < MIN_TEXT_CHARS

    def fetch(self, url: str) -> Page:
        p = urlsplit(url)
        if p.scheme not in ("http", "https") or not p.hostname:
            raise Permanent(f"web_fetch: not an http(s) URL: {url[:200]}")
        if self.respect_robots and not self.allowed(url):
            raise RobotsDisallowed(f"robots.txt disallows {url[:200]}")
        host = self._host_key(url)
        self._pace(host, self._interval_for(host))
        raw = self._http_get(url, timeout=self._timeout)
        if (raw.status >= 400 or len(self._text_of(raw)) < MIN_TEXT_CHARS) and _CHALLENGE.search(
            raw.body.decode(raw.encoding or "utf-8", "replace")
        ):
            raise BotCheck("Site returned a bot challenge; no renderer or alternate reader attempted.")
        if self.use_browser and self._needs_browser(raw):
            self._pace(host, self._interval_for(host))
            rendered = self._browser_get(url, timeout=self._timeout)
            if rendered is not None:
                raw = rendered
        if raw.final_url != url and self.respect_robots and not self.allowed(raw.final_url):
            raise RobotsDisallowed(f"robots.txt disallows {raw.final_url[:200]}")

        body, truncated = raw.body, False
        if len(body) > self.max_bytes:
            body, truncated = body[: self.max_bytes], True
        html = ""
        if not raw.content_type or raw.content_type in _TEXTUAL:
            html = body.decode(raw.encoding or "utf-8", "replace")
        text = html_to_text(html) if html else ""
        if (
            html
            and _CHALLENGE.search(html[:200_000])
            and (raw.status in _RETRY_IN_BROWSER or len(text) < MIN_TEXT_CHARS)
        ):
            raise BotCheck(f"web_fetch: {p.hostname} answered with a bot check; not solved, page skipped")
        return Page(
            url=url,
            status=raw.status,
            final_url=raw.final_url,
            html=html,
            text=text,
            fetched_at=self.clock.now(),
            sha256=hashlib.sha256(body).hexdigest(),
            content_type=raw.content_type,
            truncated=truncated,
        )


def _factory(ctx: Any) -> ScraplingFetcher:
    cfg = ctx.config
    return ScraplingFetcher(
        respect_robots=bool(cfg.get("respect_robots", True)),
        use_browser=bool(cfg.get("use_browser", True)),
        min_interval_s=float(cfg.get("min_interval_s", MIN_INTERVAL_FLOOR_S)),
        max_bytes=int(cfg.get("max_bytes", 2_000_000)),
        clock=ctx.clock,
    )


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("web_fetch", "scrapling", _factory)
