"""The Results page: KPI cards for all 12 agents and the funnel, plain-English status chips and ranges, ids
only inside <details>."""

from __future__ import annotations

from paralax.agents.analyst.review import review_campaign
from paralax.services.agent_catalog import DISPLAY_NAMES
from paralax.services.results_view import present_card
from tests.agents.analyst import world
from tests.web.test_readable_pages import assert_no_ids, visible_text


def test_results_page_shows_every_agent_with_status_chips(member_client, factory, clock) -> None:
    with factory() as s:
        w = world.build(s, clock, people=60, replies=1)
        review_campaign(s, w.campaign.id, clock=clock, qualified=True)
        s.commit()
    r = member_client.get("/results")
    assert r.status_code == 200
    page = r.text
    text = visible_text(page)
    for agent in DISPLAY_NAMES.values():
        assert agent in text, agent
    for chip in ("On target", "Below target", "Not enough data yet", "Not measurable yet"):
        assert chip in text, chip
    assert "between 0.3% and 8.9%" in text  # 1 of 60 in words
    assert "The funnel" in text and "Fixture dealers" in text
    assert "Weakest link: Copywriter" in text
    # Results folded into Analytics (owner, 5 Dec 2026): the same agent cards show there
    analytics = visible_text(member_client.get("/analytics").text)
    assert "How each agent is doing" in analytics and "Weakest link: Copywriter" in analytics
    assert '<button type="submit">Show</button>' in page
    assert_no_ids(page)


def test_operational_status_explains_observed_count_separately_from_interval() -> None:
    coverage = present_card(
        {
            "key": "proxy_researcher__p1_p2_with_finding_before_outreach",
            "method": "exact_share",
            "numerator": 6,
            "denominator": 6,
            "value": 1.0,
            "interval": [0.6097, 1.0],
            "target": 1.0,
            "status": "pass",
        }
    )
    assert coverage["chip"] == "On target"
    assert "All 6 contacted companies met this checkpoint" in coverage["sentence"]
    assert "For a larger group" in coverage["sentence"]
    bans = present_card(
        {
            "key": "channel_operator__bans",
            "method": "garwood",
            "numerator": 0,
            "denominator": 1,
            "value": 0.0,
            "interval": [0.0, 3.6889],
            "target": 0,
            "status": "pass",
        }
    )
    assert "0 account ban or suspension events recorded" in bans["sentence"]
    assert "under similar exposure" in bans["sentence"]


def test_results_page_without_campaigns(member_client) -> None:
    r = member_client.get("/results")
    assert r.status_code == 200 and "No campaign yet" in r.text
