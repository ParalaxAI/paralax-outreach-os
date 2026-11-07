"""In-memory website for tests and the demo: ``pages`` maps URL -> HTML (or (status, HTML))."""

from __future__ import annotations

import hashlib
from typing import Any

from paralax.adapters.capabilities.web_fetch import Page, RobotsDisallowed, html_to_text
from paralax.core.clock import Clock, SystemClock
from paralax.orchestrator.errors import Permanent


class FakeWebFetcher:
    name = "fake"

    def __init__(
        self,
        pages: dict[str, str | tuple[int, str]] | None = None,
        *,
        disallowed: set[str] | None = None,
        clock: Clock | None = None,
    ) -> None:
        self.pages = pages or {}
        self.disallowed = disallowed or set()
        self.clock = clock or SystemClock()
        self.fetched: list[str] = []

    def fetch(self, url: str) -> Page:
        if not url.startswith(("http://", "https://")):
            raise Permanent(f"web_fetch: not an http(s) URL: {url[:200]}")
        if url in self.disallowed:
            raise RobotsDisallowed(f"robots.txt disallows {url}")
        self.fetched.append(url)
        entry = self.pages.get(url)
        status, html = (404, "") if entry is None else entry if isinstance(entry, tuple) else (200, entry)
        return Page(
            url=url,
            status=status,
            final_url=url,
            html=html,
            text=html_to_text(html),
            fetched_at=self.clock.now(),
            sha256=hashlib.sha256(html.encode()).hexdigest(),
            content_type="text/html",
        )


def _factory(ctx: Any) -> FakeWebFetcher:
    return FakeWebFetcher(ctx.config.get("pages"), clock=ctx.clock)


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("web_fetch", "fake", _factory)
