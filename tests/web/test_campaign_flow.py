from __future__ import annotations

import html

from sqlalchemy import select

from paralax.db.models import Approval, Brief, Campaign, Job, NumberAllowlist
from tests.web.helpers import post

GOOD_FORM = {
    "direction": "Dealers lose leads because WhatsApp enquiries wait hours for a reply",
    "offer": "WhatsApp lead-handling system: first reply in under 2 minutes",
    "offer_price_hint": "AED 2,000 / month",
    "geography": "UAE",
    "goal_number": "10",
    "goal_metric": "meetings booked",
    "goal_date": "2026-12-15",
    "budget": "500",
    "channels": ["email", "whatsapp"],
    "languages": ["en", "ar"],
    "do_not_target": "Acme Motors\nfoo.ae",
    "sender_name": "Sam Rivers",
}


def _create_campaign(client, name="Dealers UAE") -> str:  # type: ignore[no-untyped-def]
    r = post(
        client,
        "/campaigns",
        {"name": name, "timezone": "Asia/Dubai", "target_countries": "AE"},
        page="/campaigns",
    )
    assert r.status_code == 303
    return r.headers["location"].rsplit("/", 1)[-1]


def test_create_campaign_and_invalid_brief_shows_reasons(member_client, factory) -> None:
    cid = _create_campaign(member_client)
    page = member_client.get(f"/campaigns/{cid}")
    assert page.status_code == 200 and "Dealers UAE" in page.text

    # 1. form mistakes are caught on the form: plain message per field, typed values kept, nothing stored
    bad = {**GOOD_FORM, "goal_number": "custom", "goal_number_custom": "ten", "goal_date": ""}
    r = post(member_client, f"/campaigns/{cid}/brief", bad, page=f"/campaigns/{cid}")
    assert r.status_code == 422
    text = html.unescape(r.text)
    assert "Enter the goal as a whole number above zero, for example 10." in text
    assert "Pick the date you want to reach the goal by." in text
    assert 'value="ten"' in r.text  # raw input kept for correction
    with factory() as s:
        assert s.scalars(select(Brief)).all() == []

    # 2. a well-formed but vague brief still goes to Agent 1, which sends it back with reasons
    vague = {**GOOD_FORM, "direction": "Car dealers"}
    r = post(member_client, f"/campaigns/{cid}/brief", vague, page=f"/campaigns/{cid}")
    assert r.status_code == 303
    text = html.unescape(member_client.get(f"/campaigns/{cid}").text)
    assert "Needs changes" in text
    assert "Direction does not name a problem" in text
    with factory() as s:
        assert s.get(Campaign, cid).status == "brief_returned"
        assert s.scalars(select(Approval)).all() == []


def test_valid_brief_then_approve_activates_campaign(member_client, factory, fakes) -> None:
    cid = _create_campaign(member_client)
    r = post(member_client, f"/campaigns/{cid}/brief", GOOD_FORM, page=f"/campaigns/{cid}")
    assert r.status_code == 303
    with factory() as s:
        camp = s.get(Campaign, cid)
        assert camp.status == "brief_pending"
        approval = s.scalars(select(Approval)).one()
        assert approval.status == "pending" and approval.kind == "brief"
        brief = s.get(Brief, approval.subject_id)
        assert brief.limits["channels_allowed"] == ["email", "whatsapp"]
        assert brief.limits["do_not_target"] == ["Acme Motors", "foo.ae"]

    page = member_client.get("/approvals?kind=brief")
    assert page.status_code == 200
    assert "Dealers lose leads because WhatsApp enquiries wait hours" in page.text
    assert f'action="/approvals/{approval.id}"' in page.text

    r = post(
        member_client, f"/approvals/{approval.id}", {"decision": "approved", "notes": "ok"}, page="/approvals"
    )
    assert r.status_code == 303
    # approve a second time: still exactly one research.start
    r = post(member_client, f"/approvals/{approval.id}", {"decision": "approved"}, page="/approvals")
    assert r.status_code == 303

    with factory() as s:
        camp = s.get(Campaign, cid)
        assert camp.status == "active" and camp.approved_brief_id == brief.id
        assert len(s.scalars(select(NumberAllowlist).where(NumberAllowlist.campaign_id == cid)).all()) == 2
        jobs = s.scalars(select(Job).where(Job.kind == "research.start")).all()
        assert len(jobs) == 1 and jobs[0].idempotency_key == f"research.start:{brief.id}"
    assert len(fakes.enqueued) == 1
    assert "approved" in member_client.get(f"/campaigns/{cid}").text


def test_stale_snapshot_refused_in_web(member_client, factory, fakes) -> None:
    cid = _create_campaign(member_client)
    post(member_client, f"/campaigns/{cid}/brief", GOOD_FORM, page=f"/campaigns/{cid}")
    with factory() as s:
        approval = s.scalars(select(Approval)).one()
        brief = s.get(Brief, approval.subject_id)
        brief.offer = "edited after the snapshot"
        s.commit()
    r = post(member_client, f"/approvals/{approval.id}", {"decision": "approved"}, page="/approvals")
    assert r.status_code == 303
    page = html.unescape(member_client.get(r.headers["location"]).text)
    assert "Not approved" in page and "content changed" in page
    with factory() as s:
        assert s.get(Approval, approval.id).status == "pending"
        assert s.get(Campaign, cid).status == "brief_pending"
    assert fakes.enqueued == []


def test_approval_tabs_render_generic_snapshot(member_client, factory) -> None:
    with factory() as s:
        s.add(
            Approval(
                kind="decision",
                subject_type="decision",
                subject_id="d1",
                snapshot_hash="h",
                snapshot={"default_key": "wave2_delay_days", "proposed_value": 1, "reasoning": "hot lead"},
            )
        )
        s.commit()
    page = member_client.get("/approvals?kind=decision").text
    # readable: the key in plain words, the proposed value and the reasoning; the raw key stays in <details>
    assert "Days to wait before contacting the second wave" in page and "Proposed" in page
    assert "hot lead" in page and "wave2_delay_days" in page
    for kind in ("brief", "target_list", "message_sample", "escalation", "bogus"):
        assert member_client.get(f"/approvals?kind={kind}").status_code == 200
