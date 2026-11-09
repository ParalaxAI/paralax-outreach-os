from __future__ import annotations

from sqlalchemy import select

from paralax.db.models import Campaign, Event
from paralax.services.campaign_options import campaign_options
from tests.web.helpers import post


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
