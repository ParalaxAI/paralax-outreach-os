"""The Results page: KPI cards for all 12 agents and the funnel, plain-English status chips and ranges, ids
only inside <details>."""

from __future__ import annotations

from paralax.agents.analyst.review import review_campaign
from paralax.services.agent_catalog import DISPLAY_NAMES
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
    assert 'href="/results"' in page
    assert_no_ids(page)


def test_results_page_without_campaigns(member_client) -> None:
    r = member_client.get("/results")
    assert r.status_code == 200 and "No campaign yet" in r.text
