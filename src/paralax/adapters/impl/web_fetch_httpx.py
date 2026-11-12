"""Polite website fetcher (httpx).

- Identifies itself: ``User-Agent: ParalaxResearchBot/0.1 (+contact via website)`` (no personal email).
- robots.txt is read once per host, following its redirects (``urllib.robotparser`` rules: 401/403 ->
  everything disallowed, other 4xx -> everything allowed). A robots.txt that can't be read because of a
  5xx or a network error is treated as
  *disallow* (conservative). ``Crawl-delay`` is honoured when longer than our own minimum.
- Per-domain pacing: at least ``min_interval_s`` (never below 2 s) between requests to the same host,
  robots.txt fetches included.
- Redirects are followed by hand (max 5) so every hop is checked against that host's robots.txt and pacing.
- Body capped at ``max_bytes`` (``Page.truncated`` is set); overall timeout per request.
- GET only. No cookies kept, no login, no form submission.
"""

from __future__ import annotations

import hashlib
import threading
import time
import urllib.robotparser
from collections.abc import Callable
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

from paralax.adapters.capabilities.web_fetch import (
    ROBOTS_AGENT,
    USER_AGENT,
    Page,
    RobotsDisallowed,
    html_to_text,
)
from paralax.core.clock import Clock, SystemClock
from paralax.orchestrator.errors import Permanent, Retryable

MIN_INTERVAL_FLOOR_S = 2.0
MAX_REDIRECTS = 5
_TEXTUAL = ("text/html", "application/xhtml+xml", "text/plain", "application/xml", "text/xml")


class PoliteFetcher:
    name = "httpx"

    def __init__(
        self,
        *,
        user_agent: str = USER_AGENT,
        min_interval_s: float = MIN_INTERVAL_FLOOR_S,
        max_bytes: int = 2_000_000,
        timeout: float = 15.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        clock: Clock | None = None,
    ) -> None:
        self.user_agent = user_agent
        self.min_interval_s = max(MIN_INTERVAL_FLOOR_S, min_interval_s)
        self.max_bytes = max_bytes
        self.clock = clock or SystemClock()
        self._sleep, self._mono = sleep, monotonic
        self._last: dict[str, float] = {}
        self._robots: dict[str, tuple[urllib.robotparser.RobotFileParser | None, bool]] = {}
        self._lock = threading.Lock()
        self._client = httpx.Client(
            timeout=timeout,
            transport=transport,
            follow_redirects=False,
            headers={"User-Agent": user_agent, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5"},
        )

    # ------------------------------------------------------------ pacing

    def _host_key(self, url: str) -> str:
        p = urlsplit(url)
        return f"{p.scheme}://{(p.hostname or '').lower()}{':' + str(p.port) if p.port else ''}"

    def _pace(self, host: str, interval: float) -> None:
        # Reserve this host's next slot under the lock, then wait OUTSIDE it: a pause for one site never holds
        # up requests to other sites (several sites are read side by side), and two requests to the same site
        # still get their full gap because each takes the slot after the one already reserved.
        with self._lock:
            now = self._mono()
            last = self._last.get(host)
            slot = now if last is None else max(now, last + interval)
            self._last[host] = slot
        if slot > now:
            self._sleep(slot - now)

    def _interval_for(self, host: str) -> float:
        rp, _ = self._robots.get(host, (None, True))
        delay = None
        if rp is not None:
            try:
                delay = rp.crawl_delay(ROBOTS_AGENT)
            except (AttributeError, ValueError):
                delay = None
        return max(self.min_interval_s, float(delay or 0))

    # ------------------------------------------------------------ robots

    def _load_robots(self, host: str) -> None:
        if host in self._robots:
            return
        self._pace(host, self.min_interval_s)
        rp = urllib.robotparser.RobotFileParser()
        try:
            r = self._client.get(f"{host}/robots.txt", follow_redirects=True)
        except httpx.HTTPError:
            self._robots[host] = (None, False)  # can't tell: don't fetch
            return
        if r.status_code in (401, 403):
            self._robots[host] = (None, False)
        elif 400 <= r.status_code < 500:
            self._robots[host] = (None, True)
        elif r.status_code != 200:
            self._robots[host] = (None, False)  # 5xx or odd status: unreachable, don't fetch
        else:
            rp.parse(r.content[:500_000].decode("utf-8", "ignore").splitlines())
            self._robots[host] = (rp, True)

    def allowed(self, url: str) -> bool:
        host = self._host_key(url)
        self._load_robots(host)
        rp, default = self._robots[host]
        if rp is None:
            return default
        return rp.can_fetch(ROBOTS_AGENT, url)

    # ------------------------------------------------------------ fetch

    def _get(self, url: str) -> tuple[httpx.Response, bytes, bool]:
        try:
            with self._client.stream("GET", url) as r:
                buf = bytearray()
                truncated = False
                for chunk in r.iter_bytes():
                    buf.extend(chunk)
                    if len(buf) > self.max_bytes:
                        del buf[self.max_bytes :]
                        truncated = True
                        break
                return r, bytes(buf), truncated
        except httpx.TimeoutException as exc:
            raise Retryable(f"web_fetch: timeout fetching {urlsplit(url).hostname}") from exc
        except httpx.TransportError as exc:
            raise Retryable(
                f"web_fetch: network error ({type(exc).__name__}) for {urlsplit(url).hostname}"
            ) from exc

    def fetch(self, url: str) -> Page:
        p = urlsplit(url)
        if p.scheme not in ("http", "https") or not p.hostname:
            raise Permanent(f"web_fetch: not an http(s) URL: {url[:200]}")
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            if not self.allowed(current):
                raise RobotsDisallowed(f"robots.txt disallows {current[:200]}")
            host = self._host_key(current)
            self._pace(host, self._interval_for(host))
            r, body, truncated = self._get(current)
            if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                nxt = urljoin(current, r.headers["location"])
                if urlsplit(nxt).scheme not in ("http", "https"):
                    raise Permanent("web_fetch: redirect to a non-http URL")
                current = nxt
                continue
            ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
            html = ""
            if not ctype or ctype in _TEXTUAL:
                html = body.decode(r.encoding or "utf-8", "replace")
            return Page(
                url=url,
                status=r.status_code,
                final_url=current,
                html=html,
                text=html_to_text(html) if html else "",
                fetched_at=self.clock.now(),
                sha256=hashlib.sha256(body).hexdigest(),
                content_type=ctype,
                truncated=truncated,
            )
        raise Permanent(f"web_fetch: more than {MAX_REDIRECTS} redirects from {url[:200]}")

    def close(self) -> None:
        self._client.close()


def _factory(ctx: Any) -> PoliteFetcher:
    cfg = ctx.config
    return PoliteFetcher(
        min_interval_s=float(cfg.get("min_interval_s", MIN_INTERVAL_FLOOR_S)),
        max_bytes=int(cfg.get("max_bytes", 2_000_000)),
        clock=ctx.clock,
    )


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("web_fetch", "httpx", _factory)
