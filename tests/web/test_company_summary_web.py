"""The company summary on the company research page, in the target-list approval and on Analytics."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from paralax.db.models import CampaignCompany, CompanySummary, Finding
from paralax.services.target_lists import request_target_list_approval
from tests.web.test_research_pages import UUID, _client, _visible_text
from tests.web.test_research_pages import build_world as research_world

PAIN = "The owner answers only a quarter of Google reviews."


@pytest.fixture
def sclient(factory, clock, tmp_path, users, fakes):  # type: ignore[no-untyped-def]
    with _client(factory, clock, tmp_path, users) as c:
        yield c


def _summarize(factory, cc_id: str) -> str:
    with factory() as s:
        cc = s.get_one(CampaignCompany, cc_id)
        fid = s.scalars(select(Finding.id).where(Finding.company_id == cc.company_id)).first()
        s.add(
            CompanySummary(
                campaign_id=cc.campaign_id,
                campaign_company_id=cc.id,
                company_id=cc.company_id,
                version=1,
                content_hash="h" * 64,
                summary={
                    "what_they_are": "A used-car dealer in Dubai.",
                    "size": {"label": "two showrooms", "basis": "company record", "finding_ids": []},
                    "how_they_operate_now": "Reviews are answered by the owner, now and then.",
                    "operate_finding_ids": [fid],
                    "pain_points": [
                        {
                            "text": PAIN,
                            "category": "Unanswered reviews",
                            "severity": "high",
                            "finding_ids": [fid],
                            "how_we_help": "Every review gets a reply.",
                        }
                    ],
                    "how_we_help": "We answer for them.",
                    "basics": {"location": "Dubai, AE", "channels": ["whatsapp"], "website": ""},
                    "unknowns": ["Monthly enquiry volume."],
                },
                finding_ids=[fid],
                top_pain_point=PAIN,
            )
        )
        s.commit()
        return cc.campaign_id


def test_company_page_shows_the_summary(sclient, factory, clock, tmp_path) -> None:
    w = research_world(factory, clock, tmp_path)
    cc_id = w["ccs"][0]
    page = sclient.get(f"/campaigns/{w['campaign_id']}/research/{cc_id}")
    assert page.status_code == 200 and "No company summary yet" in page.text
    _summarize(factory, cc_id)
    page = sclient.get(f"/campaigns/{w['campaign_id']}/research/{cc_id}")
    text = _visible_text(page.text)
    assert "Company summary" in text and PAIN in text and "How we help: Every review gets a reply." in text
    assert "public channels: whatsapp" in text and "Monthly enquiry volume." in text
    assert 'href="#f-' in page.text  # the cited finding links to its row below
    assert not UUID.search(text)


def test_target_list_approval_and_analytics_show_the_pain_point(sclient, factory, clock, tmp_path) -> None:
    w = research_world(factory, clock, tmp_path)
    cc_id = w["ccs"][0]
    campaign_id = _summarize(factory, cc_id)
    with factory() as s:
        request_target_list_approval(
            s, campaign_id=campaign_id, campaign_company_ids=[cc_id], requested_by="test", clock=clock
        )
        s.commit()
    page = sclient.get("/approvals?kind=target_list")
    assert page.status_code == 200
    assert "Company summary" in page.text and PAIN in page.text
    analytics = sclient.get(f"/analytics?campaign_id={campaign_id}")
    assert analytics.status_code == 200 and "Unanswered reviews" in analytics.text
