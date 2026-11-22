"""Archiving a campaign: it leaves every list and stops, nothing is deleted, and an admin can restore it."""

from __future__ import annotations

from sqlalchemy import select

from paralax.db.models import Approval, Campaign, CampaignCompany, Company, Event, Job
from paralax.services import analytics
from tests.web.helpers import post


def _campaign(factory, clock, users, name="khu", status="active") -> str:  # type: ignore[no-untyped-def]
    with factory() as s:
        c = Campaign(name=name, owner_user_id=users["admin"].id, status=status)
        s.add(c)
        s.flush()
        co = Company(name=f"{name} company", country="AE")
        s.add(co)
        s.flush()
        s.add(CampaignCompany(campaign_id=c.id, company_id=co.id))
        key = f"mm:{c.id}"
        s.add(Job(kind="agent.market_mapper", idempotency_key=key, campaign_id=c.id, run_after=clock.now()))
        s.add(Approval(kind="brief", campaign_id=c.id, subject_type="brief", subject_id="b1"))
        s.commit()
        return c.id


def test_admin_archives_and_restores_a_campaign(admin_client, factory, clock, users) -> None:
    cid = _campaign(factory, clock, users)
    keep = _campaign(factory, clock, users, name="Real campaign")
    page = admin_client.get(f"/campaigns/{cid}").text
    assert "Archive this campaign" in page

    r = post(admin_client, f"/campaigns/{cid}/archive", page=f"/campaigns/{cid}")
    assert r.status_code == 303 and r.headers["location"] == "/campaigns"
    with factory() as s:
        c = s.get(Campaign, cid)
        assert c is not None and c.status == "archived"  # still there: nothing deleted
        assert s.scalars(select(Job).where(Job.campaign_id == cid)).one().status == "cancelled"
        assert s.scalars(select(Approval).where(Approval.campaign_id == cid)).one().status == "superseded"
        assert s.scalars(select(Job).where(Job.campaign_id == keep)).one().status == "queued"
        ev = s.scalars(select(Event).where(Event.type == "campaign.archived")).one()
        assert ev.payload["previous_status"] == "active"

    listing = admin_client.get("/campaigns").text
    main, _, archived = listing.partition("Archived campaigns (1)")
    assert "Real campaign" in main and f'href="/campaigns/{cid}"' not in main
    assert f'href="/campaigns/{cid}"' in archived
    for path in ("/analytics", "/leads", "/research", "/pipeline"):
        assert f'value="{cid}"' not in admin_client.get(path).text, path
    detail = admin_client.get(f"/campaigns/{cid}").text
    assert "This campaign is archived" in detail and "Archive this campaign" not in detail

    r = post(admin_client, f"/campaigns/{cid}/restore", page=f"/campaigns/{cid}")
    assert r.status_code == 303
    with factory() as s:
        assert s.get(Campaign, cid).status == "active"  # type: ignore[union-attr]
    assert "Archived campaigns" not in admin_client.get("/campaigns").text


def test_member_cannot_archive(member_client, factory, clock, users) -> None:
    cid = _campaign(factory, clock, users)
    assert "Archive this campaign" not in member_client.get(f"/campaigns/{cid}").text
    r = post(member_client, f"/campaigns/{cid}/archive", page=f"/campaigns/{cid}")
    assert r.status_code == 403
    with factory() as s:
        assert s.get(Campaign, cid).status == "active"  # type: ignore[union-attr]


def test_archived_campaigns_are_left_out_of_all_campaign_totals(admin_client, factory, clock, users) -> None:
    cid = _campaign(factory, clock, users)
    _campaign(factory, clock, users, name="Real campaign")
    with factory() as s:
        assert analytics.summary(s)["headline"]["discovered"] == 2
    post(admin_client, f"/campaigns/{cid}/archive", page=f"/campaigns/{cid}")
    with factory() as s:
        assert analytics.summary(s)["headline"]["discovered"] == 1
        assert analytics.summary(s, cid)["headline"]["discovered"] == 1  # still there when asked for directly
