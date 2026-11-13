from __future__ import annotations

from sqlalchemy import select

from paralax.db.models import Campaign, CampaignCompany, ContactPoint, Event
from paralax.services.campaign_options import campaign_options, pilot_cap
from tests.web.helpers import get_csrf, post


def _campaign(factory, users) -> str:  # type: ignore[no-untyped-def]
    with factory() as s:
        c = Campaign(name="Switches", owner_user_id=users["admin"].id)
        s.add(c)
        s.commit()
        return c.id


def test_admin_turns_a_switch_off_and_it_is_recorded(admin_client, factory, users) -> None:
    cid = _campaign(factory, users)
    page = admin_client.get(f"/campaigns/{cid}").text
    assert "Accepted-risk switches" in page and "Save switches" in page
    # Unchecked boxes are not submitted: leave everything on except LinkedIn.
    data = {"whatsapp_cold_first_touch": "on", "review_scraping": "on", "arabic_auto_send": "on"}
    r = post(admin_client, f"/campaigns/{cid}/options", data, page=f"/campaigns/{cid}")
    assert r.status_code == 303
    with factory() as s:
        opts = campaign_options(s.get(Campaign, cid))
        assert opts["linkedin_automation"] is False and opts["whatsapp_cold_first_touch"] is True
        assert s.scalars(select(Event).where(Event.type == "campaign.options_changed")).one()


def test_member_cannot_change_switches(member_client, factory, users) -> None:
    cid = _campaign(factory, users)
    assert "Only an admin can change these" in member_client.get(f"/campaigns/{cid}").text
    r = post(member_client, f"/campaigns/{cid}/options", {}, page=f"/campaigns/{cid}")
    assert r.status_code == 403
    with factory() as s:
        assert campaign_options(s.get(Campaign, cid))["linkedin_automation"] is True


def test_admin_sets_pilot_cap_and_sees_a_plain_error_for_an_invalid_cap(admin_client, factory, users) -> None:
    cid = _campaign(factory, users)
    r = post(admin_client, f"/campaigns/{cid}/pilot-cap", {"cap": "6"}, page=f"/campaigns/{cid}")
    assert r.status_code == 303
    with factory() as s:
        assert pilot_cap(s.get(Campaign, cid)) == 6
        event = s.scalars(select(Event).where(Event.type == "campaign.pilot_cap_changed")).one()
        assert event.payload == {"from": None, "to": 6}

    bad = post(admin_client, f"/campaigns/{cid}/pilot-cap", {"cap": "61"}, page=f"/campaigns/{cid}")
    assert bad.status_code == 422
    assert "whole number from 1 to 60" in bad.text


def test_company_import_preview_then_confirmed_import_stores_no_outreach(
    admin_client, factory, users
) -> None:
    cid = _campaign(factory, users)
    url = f"/campaigns/{cid}/import-companies"
    csv = (
        b"Company,New Number,Email,Email Label,Why,Status\n"
        b"Orchid Motors,+971 50 123 4567,owner@orchid.example,Useful,Owner site,Not contacted\n"
    )

    preview = admin_client.post(
        url,
        data={"csrf_token": get_csrf(admin_client, f"/campaigns/{cid}"), "action": "preview"},
        files={"file": ("owners.csv", csv, "text/csv")},
    )
    assert preview.status_code == 200 and "Preview" in preview.text and "1 companies" in preview.text
    with factory() as s:
        assert s.scalars(select(CampaignCompany).where(CampaignCompany.campaign_id == cid)).all() == []

    imported = admin_client.post(
        url,
        data={
            "csrf_token": get_csrf(admin_client, f"/campaigns/{cid}"),
            "action": "import",
            "confirm_import": "on",
            "numbers_public": "on",
        },
        files={"file": ("owners.csv", csv, "text/csv")},
        follow_redirects=False,
    )
    assert imported.status_code == 303
    with factory() as s:
        companies = s.scalars(select(CampaignCompany).where(CampaignCompany.campaign_id == cid)).all()
        contacts = s.scalars(select(ContactPoint).where(ContactPoint.source.like("owners.csv%"))).all()
        assert len(companies) == 1 and len(contacts) == 2
        assert not s.scalars(select(Event).where(Event.type == "message.sent")).all()


def test_admin_sets_and_clears_the_company_cap(admin_client, factory, users) -> None:
    from paralax.services.campaign_options import map_cap

    cid = _campaign(factory, users)
    page = admin_client.get(f"/campaigns/{cid}").text
    assert "Lead finding in waves" in page and "Now: no cap" in page
    r = post(admin_client, f"/campaigns/{cid}/map-cap", {"cap": "12"}, page=f"/campaigns/{cid}")
    assert r.status_code == 303
    with factory() as s:
        assert map_cap(s.get(Campaign, cid)) == 12
        ev = s.scalars(select(Event).where(Event.type == "campaign.map_cap_changed")).one()
        assert ev.payload == {"from": None, "to": 12}
    assert "Now: one wave of at most 12 companies." in admin_client.get(f"/campaigns/{cid}").text

    bad = post(admin_client, f"/campaigns/{cid}/map-cap", {"cap": "abc"}, page=f"/campaigns/{cid}")
    assert bad.status_code == 422 and "whole number" in bad.text
    r = post(admin_client, f"/campaigns/{cid}/map-cap", {"cap": ""}, page=f"/campaigns/{cid}")
    assert r.status_code == 303
    with factory() as s:
        assert map_cap(s.get(Campaign, cid)) is None


def test_member_cannot_change_the_company_cap(member_client, factory, users) -> None:
    cid = _campaign(factory, users)
    assert "Only an admin can change the waves" in member_client.get(f"/campaigns/{cid}").text
    r = post(member_client, f"/campaigns/{cid}/map-cap", {"cap": "5"}, page=f"/campaigns/{cid}")
    assert r.status_code == 403


def test_admin_sets_waves_and_the_testing_mode_auto_approval(admin_client, factory, users) -> None:
    from paralax.services.campaign_options import auto_target_list, map_cap, map_total

    cid = _campaign(factory, users)
    data = {"cap": "12", "total": "120", "auto_targets": "on"}
    r = post(admin_client, f"/campaigns/{cid}/map-cap", data, page=f"/campaigns/{cid}")
    assert r.status_code == 303
    with factory() as s:
        camp = s.get(Campaign, cid)
        assert (map_cap(camp), map_total(camp), auto_target_list(camp)) == (12, 120, True)
        types = {e.type for e in s.scalars(select(Event).where(Event.campaign_id == cid))}
        assert {"campaign.map_total_changed", "campaign.auto_target_list_changed"} <= types
    page = admin_client.get(f"/campaigns/{cid}").text
    assert "Now: waves of 12 companies, up to 120 in all." in page
    assert "Target lists approve themselves while testing mode is on." in page
    # unticking turns it off again
    off = {"cap": "12", "total": "120"}
    r = post(admin_client, f"/campaigns/{cid}/map-cap", off, page=f"/campaigns/{cid}")
    assert r.status_code == 303
    with factory() as s:
        assert auto_target_list(s.get(Campaign, cid)) is False
