"""The admin switch for reading listing platforms first (owner, 21 Nov 2026)."""

from __future__ import annotations

from paralax.db.models import Campaign
from paralax.services.campaign_options import listing_scraping
from tests.web.helpers import post


def _campaign(factory) -> str:
    with factory() as s:
        c = Campaign(name="Hotels", target_countries=["AE"])
        s.add(c)
        s.commit()
        return c.id


def test_admin_switches_listing_platforms_on_and_off(admin_client, factory) -> None:
    cid = _campaign(factory)
    page = admin_client.get(f"/campaigns/{cid}").text
    assert "Listing platforms" in page and "Switch listing platforms on" in page
    r = post(admin_client, f"/campaigns/{cid}/listing-scraping", {"on": "1"}, page=f"/campaigns/{cid}")
    assert r.status_code == 303
    with factory() as s:
        assert listing_scraping(s.get(Campaign, cid)) is True
    post(admin_client, f"/campaigns/{cid}/listing-scraping", {"on": "0"}, page=f"/campaigns/{cid}")
    with factory() as s:
        assert listing_scraping(s.get(Campaign, cid)) is False


def test_a_member_cannot_switch_it(member_client, factory) -> None:
    cid = _campaign(factory)
    r = post(member_client, f"/campaigns/{cid}/listing-scraping", {"on": "1"}, page=f"/campaigns/{cid}")
    assert r.status_code in (303, 403)
    with factory() as s:
        assert listing_scraping(s.get(Campaign, cid)) is False
