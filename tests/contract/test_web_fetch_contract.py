"""Web fetch contract: the fake and the polite httpx fetcher (respx-mocked site) return equivalent Pages."""

from __future__ import annotations

import pytest
import respx

from paralax.adapters.capabilities.web_fetch import (
    USER_AGENT,
    RobotsDisallowed,
    WebFetcher,
    extract_contacts,
)
from paralax.adapters.contracts import check_page
from paralax.adapters.impl.web_fetch_fake import FakeWebFetcher
from paralax.adapters.impl.web_fetch_httpx import PoliteFetcher

SITE = "https://acmemotors.ae"
HOME = """<html><head><title>Acme</title><script src="https://embed.tawk.to/abc/default"></script></head>
<body><h1>Acme Motors</h1><p>Call us: +971 4 321 0000</p>
<a href="mailto:sales@acmemotors.ae">Email sales</a>
<a href="https://wa.me/971501234567">WhatsApp us</a>
<a href="/contact">Contact</a></body></html>"""
ROBOTS = "User-agent: *\nDisallow: /private\n"


@pytest.fixture(params=["fake", "httpx"])
def fetcher(request) -> WebFetcher:
    if request.param == "fake":
        yield FakeWebFetcher({f"{SITE}/": HOME}, disallowed={f"{SITE}/private/x"})
        return
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{SITE}/robots.txt").respond(200, text=ROBOTS)
        router.get(f"{SITE}/").respond(200, html=HOME)
        router.get(f"{SITE}/missing").respond(404, html="<h1>Not found</h1>")
        yield PoliteFetcher(sleep=lambda s: None)


def test_protocol(fetcher) -> None:
    assert isinstance(fetcher, WebFetcher)


def test_fetch_returns_page(fetcher) -> None:
    page = fetcher.fetch(f"{SITE}/")
    check_page(page, f"{SITE}/")
    assert page.status == 200 and "Acme Motors" in page.text and "<h1>" in page.html
    c = extract_contacts(page)
    assert c.emails == ["sales@acmemotors.ae"]
    assert "+97143210000" in c.phones
    assert [w.number for w in c.whatsapp] == ["+971501234567"] and c.whatsapp[0].publicly_listed
    assert c.live_chat == ["tawk"]


def test_robots_disallow(fetcher) -> None:
    with pytest.raises(RobotsDisallowed):
        fetcher.fetch(f"{SITE}/private/x")


def test_missing_page_is_a_page_not_an_error(fetcher) -> None:
    page = fetcher.fetch(f"{SITE}/missing")
    assert page.status == 404


def test_identifying_user_agent() -> None:
    with respx.mock() as router:
        router.get(f"{SITE}/robots.txt").respond(404)
        route = router.get(f"{SITE}/").respond(200, html=HOME)
        PoliteFetcher(sleep=lambda s: None).fetch(f"{SITE}/")
    ua = route.calls[0].request.headers["user-agent"]
    assert ua == USER_AGENT == "ParalaxResearchBot/0.1 (+contact via website)" and "@" not in ua
