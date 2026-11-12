"""Polite fetcher behaviour (robots, pacing, redirects, size cap) and the contact/link extractors."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
import respx

from paralax.adapters.capabilities.web_fetch import (
    Page,
    RobotsDisallowed,
    extract_contacts,
    extract_links,
    html_to_text,
)
from paralax.adapters.impl.web_fetch_httpx import PoliteFetcher
from paralax.orchestrator.errors import Permanent, Retryable

SITE = "https://dealer.ae"


class FakeTime:
    def __init__(self) -> None:
        self.t = 100.0
        self.slept: list[float] = []

    def sleep(self, s: float) -> None:
        self.slept.append(round(s, 3))
        self.t += s

    def mono(self) -> float:
        return self.t


def _fetcher(ft: FakeTime, **kw) -> PoliteFetcher:
    return PoliteFetcher(sleep=ft.sleep, monotonic=ft.mono, **kw)


def _page(html: str, url: str = f"{SITE}/") -> Page:
    return Page(url=url, status=200, final_url=url, html=html, fetched_at=datetime.now(UTC))


# ---------------------------------------------------------------- pacing and robots


def test_per_domain_pacing_at_least_two_seconds() -> None:
    ft = FakeTime()
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{SITE}/robots.txt").respond(200, text="User-agent: *\nAllow: /\n")
        router.get(url__regex=rf"{SITE}/p\d").respond(200, html="<p>x</p>")
        router.get("https://other.ae/robots.txt").respond(404)
        router.get("https://other.ae/").respond(200, html="<p>y</p>")
        f = _fetcher(ft, min_interval_s=0.5)  # below the floor: clamped to 2 s
        f.fetch(f"{SITE}/p1")
        f.fetch(f"{SITE}/p2")
        f.fetch("https://other.ae/")  # a different host is not delayed by dealer.ae
    # robots -> p1 waits 2 s; p1 -> p2 waits 2 s; other.ae robots/page: robots first (no wait), page waits 2 s
    assert ft.slept == [2.0, 2.0, 2.0]


def test_a_wait_for_one_host_does_not_block_other_hosts() -> None:
    """Sites are read side by side (Market Mapper, 13 Nov 2026): the per-host gap is reserved under the lock
    but slept outside it, so a 30 s wait for one dealer's site never holds up another site."""
    import threading
    import time

    entered, release = threading.Event(), threading.Event()

    def blocking_sleep(_s: float) -> None:
        entered.set()
        release.wait(5)

    f = PoliteFetcher(sleep=blocking_sleep, monotonic=time.monotonic, min_interval_s=30)
    f._pace("https://a.ae", 30)  # first request to a.ae: no wait
    t = threading.Thread(target=f._pace, args=("https://a.ae", 30))  # second: waits ~30 s
    t.start()
    assert entered.wait(2)
    done = threading.Event()
    threading.Thread(target=lambda: (f._pace("https://b.ae", 30), done.set())).start()
    try:
        assert done.wait(1), "b.ae waited behind a.ae's pause"
    finally:
        release.set()
        t.join(5)


def test_the_gap_holds_per_host_even_when_requests_overlap() -> None:
    ft = FakeTime()
    f = _fetcher(ft, min_interval_s=30)
    f._pace("https://a.ae", 30)
    f._pace("https://a.ae", 30)
    f._pace("https://a.ae", 30)
    assert ft.slept == [30.0, 30.0]


def test_crawl_delay_is_honoured_when_longer() -> None:
    ft = FakeTime()
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{SITE}/robots.txt").respond(200, text="User-agent: *\nCrawl-delay: 7\n")
        router.get(f"{SITE}/").respond(200, html="ok")
        _fetcher(ft).fetch(f"{SITE}/")
    assert ft.slept == [7.0]


def test_robots_specific_agent_block() -> None:
    robots = "User-agent: ParalaxResearchBot\nDisallow: /\n\nUser-agent: *\nAllow: /\n"
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{SITE}/robots.txt").respond(200, text=robots)
        page = router.get(f"{SITE}/").respond(200, html="ok")
        with pytest.raises(RobotsDisallowed):
            _fetcher(FakeTime()).fetch(f"{SITE}/")
    assert not page.called


@pytest.mark.parametrize("code,allowed", [(404, True), (410, True), (401, False), (403, False), (500, False)])
def test_robots_status_rules(code, allowed) -> None:
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{SITE}/robots.txt").respond(code)
        router.get(f"{SITE}/").respond(200, html="ok")
        f = _fetcher(FakeTime())
        if allowed:
            assert f.fetch(f"{SITE}/").status == 200
        else:
            with pytest.raises(RobotsDisallowed):
                f.fetch(f"{SITE}/")


def test_robots_network_error_means_do_not_fetch() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{SITE}/robots.txt").mock(side_effect=httpx.ConnectError("down"))
        with pytest.raises(RobotsDisallowed):
            _fetcher(FakeTime()).fetch(f"{SITE}/")


def test_redirect_hops_are_checked_against_the_new_hosts_robots() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{SITE}/robots.txt").respond(404)
        router.get(f"{SITE}/").respond(301, headers={"location": "https://www.dealer.ae/home"})
        router.get("https://www.dealer.ae/robots.txt").respond(200, text="User-agent: *\nDisallow: /home\n")
        with pytest.raises(RobotsDisallowed):
            _fetcher(FakeTime()).fetch(f"{SITE}/")


def test_redirect_followed_and_final_url_reported() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{SITE}/robots.txt").respond(404)
        router.get(f"{SITE}/").respond(302, headers={"location": "/en/"})
        router.get(f"{SITE}/en/").respond(200, html="<p>hello</p>")
        page = _fetcher(FakeTime()).fetch(f"{SITE}/")
    assert page.final_url == f"{SITE}/en/" and page.url == f"{SITE}/" and page.text == "hello"


def test_size_cap_truncates() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{SITE}/robots.txt").respond(404)
        router.get(f"{SITE}/").respond(200, html="a" * 5000)
        page = _fetcher(FakeTime(), max_bytes=1000).fetch(f"{SITE}/")
    assert page.truncated and len(page.html) == 1000


def test_timeout_is_retryable_and_bad_scheme_permanent() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{SITE}/robots.txt").respond(404)
        router.get(f"{SITE}/").mock(side_effect=httpx.ReadTimeout("slow"))
        with pytest.raises(Retryable):
            _fetcher(FakeTime()).fetch(f"{SITE}/")
    with pytest.raises(Permanent):
        _fetcher(FakeTime()).fetch("ftp://dealer.ae/file")


def test_binary_content_is_not_decoded() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{SITE}/robots.txt").respond(404)
        router.get(f"{SITE}/x.pdf").respond(
            200, content=b"%PDF-1.7", headers={"content-type": "application/pdf"}
        )
        page = _fetcher(FakeTime()).fetch(f"{SITE}/x.pdf")
    assert page.html == "" and page.content_type == "application/pdf" and len(page.sha256) == 64


# ---------------------------------------------------------------- extractors


def test_extract_contacts_full() -> None:
    html = """
    <html><body>
      <p>Sales: sales@dealer.ae, or <a href="mailto:Service@Dealer.ae?subject=Hi">service</a></p>
      <p>Logo: logo@2x.png  test@example.com</p>
      <span class="__cf_email__" data-cfemail="2a4b4e47434461"></span>
      <p>Showroom 04 321 0000 / mobile 050 123 4567</p>
      <a href="tel:+97143210000">Call</a>
      <a href="https://api.whatsapp.com/send?phone=971501112233&text=hi">Chat</a>
      <a href="whatsapp://send?phone=+971502223344">App</a>
      <form action="/contact"><input type="text" name="name"><input type="email" name="email">
        <textarea name="message"></textarea></form>
      <form action="/search"><input type="search" name="q"></form>
      <a href="https://calendly.com/dealer/test-drive">Book a test drive</a>
      <script>window.intercomSettings = {app_id: "x"};</script>
      <script src="https://js.intercomcdn.com/shim.latest.js"></script>
    </body></html>"""
    c = extract_contacts(_page(html))
    assert "sales@dealer.ae" in c.emails and "service@dealer.ae" in c.emails
    assert not any(e.endswith(".png") or e.endswith("example.com") for e in c.emails)
    assert "+97143210000" in c.phones and "+971501234567" in c.phones
    assert {w.number for w in c.whatsapp} == {"+971501112233", "+971502223344"}
    assert all(w.publicly_listed and w.source_url == f"{SITE}/" for w in c.whatsapp)
    assert c.has_contact_form and c.has_booking and c.booking_providers == ["calendly"]
    assert c.live_chat == ["intercom"]


def test_cloudflare_obfuscated_email_is_decoded() -> None:
    # "ab@cd.ae" xor-encoded with key 0x42
    key = 0x42
    enc = bytes([key]) + bytes(b ^ key for b in b"ab@cd.ae")
    c = extract_contacts(_page(f'<a class="__cf_email__" data-cfemail="{enc.hex()}">[email]</a>'))
    assert c.emails == ["ab@cd.ae"]


def test_no_contact_form_for_login_or_search() -> None:
    html = """<form><input type="email" name="user"><input type="password" name="pw"></form>
              <form><input type="search" name="q"></form>"""
    c = extract_contacts(_page(html))
    assert not c.has_contact_form and not c.has_booking and c.live_chat == []


def test_extract_links_absolute_and_internal() -> None:
    html = """<a href="/about">About <b>us</b></a> <a href="https://dealer.ae/about">dup</a>
              <a href="https://facebook.com/dealer" rel="nofollow">FB</a> <a href="#top">top</a>
              <a href="javascript:void(0)">js</a> <a href="mailto:a@dealer.ae">mail</a>"""
    links = extract_links(_page(html, url="https://www.dealer.ae/en/"))
    urls = [ln.url for ln in links]
    assert urls[0] == "https://www.dealer.ae/about" and links[0].text == "About us" and links[0].internal
    assert any(
        ln.url == "https://facebook.com/dealer" and not ln.internal and ln.rel == "nofollow" for ln in links
    )
    assert not any(u.startswith(("javascript:", "#")) for u in urls)
    assert "mailto:a@dealer.ae" in urls


def test_html_to_text_drops_scripts_and_styles() -> None:
    t = html_to_text("<style>.x{}</style><script>var a=1</script><p>Hello</p><div>World</div>")
    assert t == "Hello\nWorld"
