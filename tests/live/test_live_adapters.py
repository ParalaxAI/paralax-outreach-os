"""Live smoke tests against the real providers. Opt-in: ``pytest -m live`` with keys in the environment.

Each test skips when its key is missing (environment or .env). They spend a few cents and never
send a message to anyone:
the SMTP/Unipile senders are exercised only through read-only calls (account status, inbox listing).
"""

from __future__ import annotations

import os

import pytest

from paralax.adapters.capabilities.places import LatLng, Rect

pytestmark = pytest.mark.live

DUBAI_MARINA = Rect(low=LatLng(latitude=25.07, longitude=55.12), high=LatLng(latitude=25.10, longitude=55.15))


def _need(var: str) -> str:
    """From the environment, else from .env via AdapterSettings (same source the adapters use)."""
    from paralax.adapters.impl._common import adapter_settings

    v = os.environ.get(var, "")
    if not v:
        raw = getattr(adapter_settings(), var.lower(), "")
        v = raw.get_secret_value() if hasattr(raw, "get_secret_value") else str(raw or "")
    if not v:
        pytest.skip(f"{var} not set")
    return v


def test_live_google_places() -> None:
    from paralax.adapters.impl.places_google import GooglePlaces

    page = GooglePlaces(_need("GOOGLE_PLACES_API_KEY")).search(
        "car dealer", location_restriction=DUBAI_MARINA
    )
    assert page.places and all(p.id for p in page.places)


def test_live_apify_reviews() -> None:
    from paralax.adapters.impl.reviews_apify import ApifyReviews

    place = _need("LIVE_TEST_PLACE_ID")
    got = ApifyReviews(_need("APIFY_API_TOKEN")).fetch(place, max_reviews=5)
    assert len(got) <= 5 and all(r.author_name is None for r in got)


def test_live_outscraper_reviews() -> None:
    from paralax.adapters.impl.reviews_outscraper import OutscraperReviews

    place = _need("LIVE_TEST_PLACE_ID")
    got = OutscraperReviews(_need("OUTSCRAPER_API_KEY")).fetch(place, max_reviews=5)
    assert len(got) <= 5


@pytest.mark.parametrize(
    "impl,var", [("neverbounce", "NEVERBOUNCE_API_KEY"), ("zerobounce", "ZEROBOUNCE_API_KEY")]
)
def test_live_verifier(impl, var) -> None:
    from paralax.adapters.impl.email_verifier_neverbounce import NeverBounceVerifier
    from paralax.adapters.impl.email_verifier_zerobounce import ZeroBounceVerifier

    cls = NeverBounceVerifier if impl == "neverbounce" else ZeroBounceVerifier
    v = cls(_need(var)).verify(_need("LIVE_TEST_EMAIL"))
    assert v.status in ("valid", "invalid", "catch_all", "unknown", "disposable", "role")


def test_live_web_fetch_robots() -> None:
    from paralax.adapters.impl.web_fetch_httpx import PoliteFetcher

    _need("LIVE_WEB_FETCH")
    page = PoliteFetcher().fetch("https://www.example.com/")
    assert page.status == 200 and page.text


def test_live_unipile_account_status() -> None:
    from paralax.adapters.impl.unipile import UnipileClient, UnipileWhatsApp

    client = UnipileClient(_need("UNIPILE_DSN"), _need("UNIPILE_API_KEY"))
    accounts = client.list_accounts()
    if not accounts:
        pytest.skip("no Unipile accounts connected")
    assert UnipileWhatsApp(client).account_status(accounts[0]["id"]).status
