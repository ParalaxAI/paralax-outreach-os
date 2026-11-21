"""QL-039 on the web: the brief's "What makes a good target?" box, the campaign page's Ranking criteria card
and its owner edit, and the fit line on the target-list approval."""

from __future__ import annotations

import html
import re

from sqlalchemy import select

from paralax.db.models import Approval, Brief, Campaign, CampaignCompany, Company, Event
from paralax.db.models.chat import ChatMessage
from paralax.services.ranking_criteria import KEY
from paralax.web.approval_views import target_list_view
from tests.web.helpers import post

BRIEF = {
    "direction": "Hotels lose direct bookings because WhatsApp enquiries wait hours for a reply",
    "offer": "AI agent that answers every booking enquiry in seconds",
    "geography": "UAE",
    "goal_number": "10",
    "goal_metric": "meetings booked",
    "goal_date": "2026-12-15",
    "channels": ["email"],
    "languages": ["en"],
    "sender_name": "Sam Rivers",
    "good_target": "3- or 4-star hotels, not 5-star\nMid-sized, about 50 to 200 rooms",
}


def _campaign(factory, users) -> str:  # type: ignore[no-untyped-def]
    with factory() as s:
        c = Campaign(name="Hotels", owner_user_id=users["admin"].id)
        s.add(c)
        s.commit()
        return c.id


def test_the_brief_stores_what_makes_a_good_target(member_client, factory, users) -> None:
    cid = _campaign(factory, users)
    page = member_client.get(f"/campaigns/{cid}").text
    assert "What makes a good target?" in page and 'name="good_target"' in page
    r = post(member_client, f"/campaigns/{cid}/brief", BRIEF, page=f"/campaigns/{cid}")
    assert r.status_code == 303
    with factory() as s:
        brief = s.scalars(select(Brief).where(Brief.campaign_id == cid)).one()
        assert brief.limits["good_target"] == BRIEF["good_target"]
    page = html.unescape(member_client.get(f"/campaigns/{cid}").text)
    assert "Mid-sized, about 50 to 200 rooms" in page  # pre-filled for the next version and shown on the card
    too_long = post(
        member_client,
        f"/campaigns/{cid}/brief",
        {**BRIEF, "good_target": "x" * 1001},
        page=f"/campaigns/{cid}",
    )
    assert too_long.status_code == 422 and "under 1000 characters" in too_long.text


def test_an_empty_good_target_keeps_the_old_limits_shape(member_client, factory, users) -> None:
    cid = _campaign(factory, users)
    post(member_client, f"/campaigns/{cid}/brief", {**BRIEF, "good_target": ""}, page=f"/campaigns/{cid}")
    with factory() as s:
        assert "good_target" not in s.scalars(select(Brief).where(Brief.campaign_id == cid)).one().limits


def test_admin_edits_the_ranking_criteria(admin_client, factory, users) -> None:
    cid = _campaign(factory, users)
    page = admin_client.get(f"/campaigns/{cid}").text
    assert "Ranking criteria" in page and "Not set yet" in page and "Save criteria" in page
    data = {"must_haves": "3- or 4-star hotel\n\n3- or 4-star hotel", "preferences": "50-200 rooms"}
    r = post(admin_client, f"/campaigns/{cid}/ranking-criteria", data, page=f"/campaigns/{cid}")
    assert r.status_code == 303
    with factory() as s:
        stored = s.get(Campaign, cid).options[KEY]
        assert [c["text"] for c in stored["must_haves"]] == ["3- or 4-star hotel"]  # duplicates dropped
        assert [c["text"] for c in stored["preferences"]] == ["50-200 rooms"] and stored["source"] == "owner"
        assert s.scalars(select(Event).where(Event.type == "ranking_criteria.owner_edited")).one()
        msg = s.scalars(select(ChatMessage).where(ChatMessage.agent == "qualifier")).one()
        assert msg.campaign_id == cid and "1) 3- or 4-star hotel" in msg.body
    page = html.unescape(admin_client.get(f"/campaigns/{cid}").text)
    assert "Set by you" in page and "50-200 rooms" in page
    bad = post(
        admin_client,
        f"/campaigns/{cid}/ranking-criteria",
        {"must_haves": "y" * 200},
        page=f"/campaigns/{cid}",
    )
    assert bad.status_code == 422 and "under 160 characters" in bad.text


def test_member_cannot_edit_the_ranking_criteria(member_client, factory, users) -> None:
    cid = _campaign(factory, users)
    assert "Only an admin can change these." in member_client.get(f"/campaigns/{cid}").text
    r = post(
        member_client, f"/campaigns/{cid}/ranking-criteria", {"must_haves": "x"}, page=f"/campaigns/{cid}"
    )
    assert r.status_code == 403
    with factory() as s:
        assert KEY not in (s.get(Campaign, cid).options or {})


def test_the_target_list_approval_page_renders_the_fit(member_client, factory, clock) -> None:
    from paralax.services.target_lists import request_target_list_approval

    with factory() as s:
        camp = Campaign(name="Hotels")
        s.add(camp)
        s.flush()
        co = Company(name="Creek Inn", country="AE")
        s.add(co)
        s.flush()
        fit = {
            "criteria": [
                {"text": "3- or 4-star hotel", "kind": "must_have", "verdict": "fails", "why": "5-star"}
            ],
            "must_met": 0,
            "must_total": 1,
            "still_trading": {"verdict": "unclear", "why": "nothing public shows recent activity"},
        }
        cc = CampaignCompany(
            campaign_id=camp.id,
            company_id=co.id,
            status="qualified",
            priority=1,
            scores={"fit": fit, "rank": 1},
        )
        s.add(cc)
        s.flush()
        request_target_list_approval(
            s, campaign_id=camp.id, campaign_company_ids=[cc.id], requested_by="test", clock=clock
        )
        s.commit()
    page = " ".join(
        re.sub(r"<[^>]+>", "", html.unescape(member_client.get("/approvals?kind=target_list").text)).split()
    )
    assert "Fit:" in page and "must-haves 0 of 1 met" in page
    assert "Must-have: 3- or 4-star hotel: fails" in page and "(5-star)" in page
    assert "May have closed: nothing public shows recent activity." in page


def test_target_list_shows_the_fit_line_and_may_have_closed(session) -> None:
    camp = Campaign(name="Hotels")
    session.add(camp)
    session.flush()
    co = Company(name="Creek Inn", country="AE")
    session.add(co)
    session.flush()
    fit = {
        "criteria": [
            {
                "text": "3- or 4-star hotel",
                "kind": "must_have",
                "verdict": "meets",
                "why": "the site says 3-star",
            },
            {
                "text": "50-200 rooms",
                "kind": "preference",
                "verdict": "unknown",
                "why": "no room count found",
            },
        ],
        "must_met": 1,
        "must_total": 1,
        "preferences_met": 0,
        "preferences_total": 1,
        "still_trading": {"verdict": "unclear", "why": "its website did not answer"},
    }
    cc = CampaignCompany(
        campaign_id=camp.id,
        company_id=co.id,
        status="qualified",
        priority=2,
        scores={"fit": fit, "flags": ["may_have_closed"], "rank": 1},
    )
    session.add(cc)
    session.flush()
    ap = Approval(
        kind="target_list",
        campaign_id=camp.id,
        subject_type="campaign",
        subject_id=camp.id,
        snapshot_hash="h",
        snapshot={"companies": [{"campaign_company_id": cc.id, "company_id": co.id, "priority": 2}]},
    )
    session.add(ap)
    session.flush()
    item = target_list_view(session, ap)[0]["companies"][0]
    assert item["fit"]["line"] == "must-haves 1 of 1 met · preferences 0 of 1 met · 1 unknown"
    assert [(f["kind"], f["verdict"]) for f in item["fit"]["criteria"]] == [
        ("Must-have", "meets"),
        ("Preference", "unknown"),
    ]
    assert item["fit"]["may_have_closed"] == "its website did not answer"
    assert "may have closed" in item["flags"]
