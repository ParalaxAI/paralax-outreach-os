"""Person Profiler improvements (14 Nov 2026): a neutral company-level hook from our website check, LinkedIn
lookups going first to the people with the fewest points, and the card coverage report."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from paralax.adapters.impl.web_fetch_fake import FakeWebFetcher
from paralax.adapters.impl.web_search_fake import FakeWebSearch
from paralax.db.models import Event, Finding, Lead
from paralax.services.card_coverage import card_coverage
from paralax.talking_points import collect_talking_points
from tests.agents.person_profiler import world

SITE = "https://dunelinemotors.example/"
WHY = "no dated point about this person in the last 90 days; web search: no results"


def _finding(w, clock, metric: str, present: bool, *, days_ago: int = 3) -> Finding:
    return Finding(
        campaign_id=w["campaign"].id,
        company_id=w["company"].id,
        kind="measured",
        method="website_check",
        metric_key=metric,
        value_num=1.0 if present else 0.0,
        text=f"Our check of dunelinemotors.example found {metric}.",
        source_url=SITE,
        observed_at=clock.now() - timedelta(days=days_ago),
    )


# ---------------------------------------------------------------------------- the neutral company hook


def test_a_website_feature_we_found_becomes_a_company_level_hook(session, clock) -> None:
    w = world.build(session, clock, reading=False)
    session.add_all(
        [
            _finding(w, clock, "whatsapp_click_to_chat", True),
            _finding(w, clock, "live_chat_widget", False),  # not found: never turned into a hook
        ]
    )
    session.flush()
    out = world.run(session, clock, w, {}).output
    card = out["cards"][w["owner"].id]
    site = [h for h in card["hooks"] if h["text"].startswith("Our website check on")]
    assert len(site) == 1
    assert "WhatsApp click-to-chat" in site[0]["text"] and site[0]["level"] == "company"
    assert site[0]["source_url"] == SITE and site[0]["hook_reason"]
    assert not any("live-chat" in h["text"] for h in card["hooks"])
    # a website feature is not a company moment
    assert not any("website offers" in str(m) for m in card["company_moment"])


def test_no_hook_comes_from_a_measured_result(session, clock) -> None:
    w = world.build(session, clock, reading=False)
    session.add(
        Finding(
            campaign_id=w["campaign"].id,
            company_id=w["company"].id,
            kind="measured",
            method="whatsapp_enquiry",
            metric_key="first_human_reply_working_minutes",
            value_num=750.0,
            text="Our enquiry got a human reply after 750 minutes.",
            source_url="https://evidence.example/x",
            observed_at=clock.now() - timedelta(days=2),
        )
    )
    session.flush()
    card = world.run(session, clock, w, {}).output["cards"][w["owner"].id]
    # message 1 must not state our result (CW-012)
    assert not any("750" in h["text"] for h in card["hooks"])


# ------------------------------------------------------- LinkedIn lookups go first to the thin


def test_the_linkedin_read_goes_to_the_person_with_the_fewest_points(session, clock) -> None:
    w = world.build(session, clock)
    w["manager"].profile_url = "https://www.linkedin.com/in/fixture-sara"
    session.flush()
    search = FakeWebSearch(
        {
            '"Khalid Al Mansoori" "Dune Line Motors"': [
                {
                    "url": "https://www.motortrade.example/khalid-al-mansoori-panel",
                    "title": "Khalid Al Mansoori of Dune Line Motors on a dealer panel about online leads",
                    "published_at": (clock.now() - timedelta(days=25)).date().isoformat(),
                }
            ]
        },
        now=clock.now(),
    )
    reader, fake = world.reader(session, clock, w)
    adapters = {"web_search": search, "web_fetch": FakeWebFetcher({}), "linkedin_profile": reader}
    collect_talking_points(
        session,
        w["cc"].id,
        clock=clock,
        adapters=adapters,
        config={"linkedin": {"max_people_per_company": 1}},
    )
    # the owner (wave 1) already has a dated point from the search; the manager has none, so she is read
    assert [url for _, url in fake.calls] == ["https://www.linkedin.com/in/fixture-sara"]


# ---------------------------------------------------------------------------- the coverage report


def test_card_coverage_counts_hooks_and_says_why_the_rest_have_fewer(session, clock) -> None:
    w = world.build(session, clock, reading=False)
    # move the manager to wave 1 so both are counted
    for lead in session.scalars(select(Lead).where(Lead.campaign_company_id == w["cc"].id)):
        lead.wave = 1
    w["owner"].card = {
        "card_version": "pp-1.0",
        "hooks": [{"level": "person"}, {"level": "company"}],
        "decision": "card",
    }
    w["manager"].card = {}
    session.add(
        Event(
            entity_type="person",
            entity_id=w["manager"].id,
            type="talking_points.none_found",
            actor_type="system",
            actor_id="talking_points",
            campaign_id=w["campaign"].id,
            payload={"summary": WHY},
            occurred_at=clock.now(),
        )
    )
    session.flush()
    rep = card_coverage(session, w["campaign"].id)
    assert rep["named_people"] == 2
    assert rep["hooks"] == {"two_or_more": 1, "one": 0, "none": 1}
    assert rep["with_a_hook_about_the_person"] == 1
    assert rep["share_with_two_or_more"] == 0.5 and rep["meets_target"] is False
    assert list(rep["reasons"]) == [WHY]
    by_person = {p["person"]: p for p in rep["people"]}
    assert by_person[w["owner"].full_name]["why_short"] == ""
