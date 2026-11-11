"""Owner switches (decision record 2026-11-09): each accepted risk can be turned off per campaign, and
none of them can relax a hard guardrail or be changed by an agent proposal."""

from __future__ import annotations

import pytest

from paralax.services.campaign_options import DEFAULT_OPTIONS, campaign_options, set_options
from tests.guardrails.builders import assert_blocked, assert_passes, build_world

pytestmark = pytest.mark.guardrail


@pytest.fixture
def li(session, clock):
    return build_world(session, clock, channel="linkedin")


@pytest.fixture
def em(session, clock):
    return build_world(session, clock, channel="email")


def test_owner_defaults_are_all_on_except_the_pilot_switch() -> None:
    assert DEFAULT_OPTIONS == {
        "whatsapp_cold_first_touch": True,
        "linkedin_automation": True,
        "review_scraping": True,
        "arabic_auto_send": True,
        "linkedin_profile_reading": True,
        "mystery_shop_pilot": False,  # real enquiries in testing mode: off until the owner switches it on
    }
    assert campaign_options(None) == DEFAULT_OPTIONS


def test_linkedin_automation_off_blocks_linkedin(li) -> None:
    li.campaign.options = {"linkedin_automation": False}
    assert_blocked(
        li.run(linkedin_connected=True), "campaign_options", "campaign_options:linkedin_automation_off"
    )


def test_arabic_auto_send_off_blocks_arabic(em) -> None:
    em.campaign.options = {"arabic_auto_send": False}
    em.message.language = "ar"
    report = em.run()
    assert not report.allowed
    assert any(b.reason == "campaign_options:arabic_auto_send_off" for b in report.blocks)


def test_arabic_auto_send_off_does_not_touch_english(em) -> None:
    em.campaign.options = {"arabic_auto_send": False}
    assert_passes(em.run())


def test_switches_cannot_be_proposed_by_agents(session, clock) -> None:
    from paralax.services.decisions import is_locked_key

    for key in DEFAULT_OPTIONS:
        assert is_locked_key(f"campaign.{key}")


def test_set_options_records_an_event(em, session, clock) -> None:
    from sqlalchemy import select

    from paralax.db.models import Event

    set_options(session, em.campaign, {"linkedin_automation": False}, user_id="admin-1", clock=clock)
    session.flush()
    ev = session.scalars(select(Event).where(Event.type == "campaign.options_changed")).one()
    assert ev.payload["changes"] == {"linkedin_automation": {"from": True, "to": False}}
    with pytest.raises(KeyError):
        set_options(session, em.campaign, {"skip_opt_out": True}, user_id="admin-1", clock=clock)


def test_review_scraping_off_refuses_scrapers(em, session) -> None:
    from paralax.adapters.registry import AdapterNotConfigured, get_adapter

    session.flush()
    em.campaign.options = {"review_scraping": False}
    session.flush()
    for impl in ("apify", "outscraper"):
        with pytest.raises(AdapterNotConfigured, match="review_scraping is off"):
            get_adapter("reviews", impl, campaign_id=em.campaign.id, session=session)
    # The fake (stand-in for the official API path) is unaffected.
    assert get_adapter("reviews", "fake", campaign_id=em.campaign.id, session=session) is not None


def test_linkedin_profile_reading_off_refuses_profile_readers(em, session) -> None:
    from paralax.adapters.registry import _owner_switch_blocks

    session.flush()
    assert (
        _owner_switch_blocks("linkedin_profile", "unipile", campaign_id=em.campaign.id, session=session)
        is None
    )
    em.campaign.options = {"linkedin_profile_reading": False}
    session.flush()
    for impl in ("unipile", "apify"):
        reason = _owner_switch_blocks("linkedin_profile", impl, campaign_id=em.campaign.id, session=session)
        assert reason == "linkedin_profile_reading is off for this campaign"
    assert _owner_switch_blocks(
        "linkedin_profile", "unipile", campaign_id=em.campaign.id, session=None
    )  # fail closed


def test_contact_without_source_is_never_used(em) -> None:
    em.cp.source = ""
    report = em.run()
    assert not report.allowed
    assert any(b.reason == "target:contact_point_no_source" for b in report.blocks)
