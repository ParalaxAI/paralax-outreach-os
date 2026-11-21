"""The headline tiles on Analytics open lists, and each list has exactly as many rows as its tile says."""

from __future__ import annotations

from paralax.services import analytics
from tests.web.test_insights import _world


def test_each_list_has_as_many_rows_as_its_tile(factory, clock) -> None:
    ids = _world(factory, clock)
    with factory() as s:
        for campaign_id in (None, ids["a"], ids["b"]):
            h = analytics.summary(s, campaign_id)["headline"]
            counts = {
                show: len(analytics.drilldown(s, show, campaign_id)["rows"])  # type: ignore[index]
                for show in analytics.LISTS
            }
            want = {"companies": h["discovered"], "reached": h["reached"], "meetings": h["meetings"]}
            assert counts == want
        assert analytics.drilldown(s, "nonsense") is None


def test_lists_show_the_right_people_and_companies(factory, clock) -> None:
    _world(factory, clock)
    with factory() as s:
        reached = analytics.drilldown(s, "reached")
        meetings = analytics.drilldown(s, "meetings")
        companies = analytics.drilldown(s, "companies")
    assert {r["person"].full_name for r in reached["rows"]} == {"P1", "P2", "P3"}  # P0 only had a draft
    assert {r["channel"] for r in reached["rows"]} == {"WhatsApp", "Email"}
    assert [r["person"].full_name for r in meetings["rows"]] == ["P3"]
    first = companies["rows"][0]
    assert first["step_label"] == "Meeting booked" and first["company"].name == "Co 1"


def test_tiles_link_to_their_lists(member_client, factory, clock) -> None:
    ids = _world(factory, clock)
    page = member_client.get("/analytics").text
    for show in ("companies", "reached", "meetings"):
        assert f'href="/analytics/{show}"' in page
    one = member_client.get(f"/analytics?campaign={ids['a']}").text
    assert f'href="/analytics/companies?campaign={ids["a"]}"' in one


def test_list_pages_render(member_client, factory, clock) -> None:
    ids = _world(factory, clock)
    companies = member_client.get("/analytics/companies").text
    assert "Co 0" in companies and "Co 3" in companies and "/research/" in companies
    reached = member_client.get("/analytics/reached").text
    assert "P1" in reached and "P0" not in reached and "/leads/" in reached
    met = member_client.get(f"/analytics/meetings?campaign={ids['a']}").text
    assert "P3" in met and "P2" not in met
    assert member_client.get("/analytics/nonsense").status_code == 404


def test_empty_lists_say_so(member_client) -> None:
    assert "No companies discovered yet" in member_client.get("/analytics/companies").text
    assert "Nobody has been reached out to yet" in member_client.get("/analytics/reached").text
    assert "No meetings booked yet" in member_client.get("/analytics/meetings").text
