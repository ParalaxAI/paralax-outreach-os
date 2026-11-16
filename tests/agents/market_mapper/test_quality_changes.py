"""Market Mapper quality changes: contact-page order, email domain tags, estimate check, completeness."""

from __future__ import annotations

from paralax.agents.market_mapper import agent as mm


def test_contact_page_is_read_before_about_and_branches() -> None:
    links = ["https://x.ae/branches", "https://x.ae/about-us", "https://x.ae/contact"]
    ranked = sorted(links, key=lambda u: mm.contact_link_rank(u))
    assert ranked[0].endswith("/contact")
    assert ranked.index("https://x.ae/about-us") < ranked.index("https://x.ae/branches")


def test_email_domain_match_labels() -> None:
    assert mm.email_domain_match("info@falcons.ae", "falcons.ae") == "own"
    assert mm.email_domain_match("sales@mail.falcons.ae", "www.falcons.ae") == "own"
    assert mm.email_domain_match("falconsmotors@gmail.com", "falcons.ae") == "freemail"
    assert mm.email_domain_match("info@webagency.ae", "falcons.ae") == "other"


def _run_stub() -> mm._Run:
    run = mm._Run.__new__(mm._Run)
    run.flags = []
    run.logged = []
    return run


def test_estimate_check_flags_a_big_miss_and_accepts_a_close_one() -> None:
    run = _run_stub()
    far = run.estimate_check({"id": "used_car_dealers", "estimate": {"companies": 400}}, 40)
    assert far["verdict"] == "mapped_far_below_estimate"
    assert "estimate_far_from_mapped" in run.flags

    run = _run_stub()
    close = run.estimate_check({"id": "used_car_dealers", "estimate": {"companies": 100}}, 80)
    assert close["verdict"] == "within_range"
    assert run.flags == []

    none = _run_stub().estimate_check({"id": "x", "estimate": {}}, 10)
    assert none["verdict"] == "no_estimate"


def test_completeness_counts_websites_phones_and_emirates() -> None:
    rows = [
        {"website": "https://a.ae", "phones": [{"e164": "+97150"}], "emirate": "Dubai"},
        {"website": None, "phones": [], "emirate": "Dubai"},
        {"website": "https://c.ae", "phones": [], "emirate": None},
        {"website": None, "phones": [{"e164": "+97151"}], "emirate": "Sharjah"},
    ]
    c = mm._Run.completeness(rows)
    assert c["companies"] == 4
    assert c["with_website_share"] == 0.5
    assert c["with_phone_share"] == 0.5
    assert c["by_emirate"] == {"Dubai": 2, "unknown": 1, "Sharjah": 1}
    assert mm._Run.completeness([])["with_website_share"] == 0.0
