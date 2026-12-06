"""Scrapling website reader: plain fetch first, browser only for empty or refused pages, robots.txt and pacing
kept, bot-check pages never solved. Scrapling itself is replaced by fakes (no network, no browser)."""

from __future__ import annotations

import pytest
import respx

from paralax.adapters.capabilities.web_fetch import RobotsDisallowed, WebFetcher, extract_contacts
from paralax.adapters.contracts import check_page
from paralax.adapters.impl.web_fetch_scrapling import BotCheck, Raw, ScraplingFetcher
from paralax.adapters.registry import DEFAULTS

SITE = "https://acmemotors.ae"
FULL = (
    "<html><body><h1>Acme Motors</h1><p>Call us: +971 4 321 0000</p>"
    '<a href="mailto:sales@acmemotors.ae">Email sales</a>'
    + "<p>"
    + "We sell and service cars across Dubai and Sharjah. " * 10
    + "</p></body></html>"
)
EMPTY_SHELL = '<html><body><div id="root"></div><script src="/app.js"></script></body></html>'
CHALLENGE = (
    "<html><head><title>Just a moment...</title></head><body><div class='cf-chl-x'></div></body></html>"
)
ROBOTS = "User-agent: *\nDisallow: /private\n"


class Calls:
    def __init__(self, plain: Raw, browser: Raw | None = None) -> None:
        self.plain, self.browser = plain, browser
        self.http: list[str] = []
        self.rendered: list[str] = []

    def http_get(self, url: str, *, timeout: float) -> Raw:
        self.http.append(url)
        return self.plain

    def browser_get(self, url: str, *, timeout: float) -> Raw | None:
        self.rendered.append(url)
        return self.browser


def _raw(html: str, status: int = 200, url: str = f"{SITE}/") -> Raw:
    return Raw(status=status, final_url=url, body=html.encode(), content_type="text/html")


@pytest.fixture
def site():
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{SITE}/robots.txt").respond(200, text=ROBOTS)
        yield router


def _fetcher(calls: Calls, **kw) -> ScraplingFetcher:
    return ScraplingFetcher(
        http_get=calls.http_get, browser_get=calls.browser_get, sleep=lambda s: None, **kw
    )


def test_scrapling_is_the_default_reader() -> None:
    assert DEFAULTS["web_fetch"] == "scrapling"


def test_a_full_page_needs_no_browser(site) -> None:
    calls = Calls(_raw(FULL))
    f = _fetcher(calls)
    assert isinstance(f, WebFetcher)
    page = f.fetch(f"{SITE}/")
    check_page(page, f"{SITE}/")
    assert "Acme Motors" in page.text and extract_contacts(page).emails == ["sales@acmemotors.ae"]
    assert calls.rendered == []


@pytest.mark.parametrize("plain", [_raw(EMPTY_SHELL), _raw("<h1>Forbidden</h1>", status=403)])
def test_an_empty_or_refused_page_is_rendered_in_the_browser(site, plain) -> None:
    calls = Calls(plain, browser=_raw(FULL))
    page = _fetcher(calls).fetch(f"{SITE}/")
    assert calls.rendered == [f"{SITE}/"] and page.status == 200 and "Acme Motors" in page.text


def test_without_a_browser_the_plain_page_is_kept(site) -> None:
    calls = Calls(_raw(EMPTY_SHELL), browser=None)
    page = _fetcher(calls).fetch(f"{SITE}/")
    assert calls.rendered == [f"{SITE}/"] and 'id="root"' in page.html


def test_browser_can_be_turned_off(site) -> None:
    calls = Calls(_raw(EMPTY_SHELL), browser=_raw(FULL))
    _fetcher(calls, use_browser=False).fetch(f"{SITE}/")
    assert calls.rendered == []


def test_robots_txt_still_honoured(site) -> None:
    calls = Calls(_raw(FULL))
    with pytest.raises(RobotsDisallowed):
        _fetcher(calls).fetch(f"{SITE}/private/x")
    assert calls.http == []


def test_a_bot_check_is_not_solved(site) -> None:
    calls = Calls(_raw(CHALLENGE, status=403), browser=_raw(CHALLENGE, status=403))
    with pytest.raises(BotCheck):
        _fetcher(calls).fetch(f"{SITE}/")


def test_a_real_page_that_mentions_recaptcha_is_fine(site) -> None:
    html = FULL.replace("</body>", '<div class="g-recaptcha"></div></body>')
    page = _fetcher(Calls(_raw(html))).fetch(f"{SITE}/")
    assert "Acme Motors" in page.text


def test_body_cap_and_non_http_urls(site) -> None:
    page = _fetcher(Calls(_raw(FULL)), max_bytes=100).fetch(f"{SITE}/")
    assert page.truncated and len(page.html) <= 100
    with pytest.raises(Exception, match="not an http"):
        _fetcher(Calls(_raw(FULL))).fetch("ftp://acmemotors.ae/")
