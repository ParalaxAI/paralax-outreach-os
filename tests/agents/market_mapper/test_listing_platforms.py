"""Market Mapper, listing platforms first (MM-041 to MM-046): fake listing platforms + fake Places, the job
handler in dry_run, then persist. Platform rows merge with map rows, platform-only companies with a phone or a
website are kept, listing pages are read for contacts, and with the owner's switch off nothing is read."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import select

from paralax.adapters.capabilities.listings import Listing
from paralax.adapters.capabilities.places import LatLng
from paralax.adapters.impl.listings_fake import FakeListings
from paralax.agents.market_mapper import agent as mm_agent  # noqa: F401  (registers the agent)
from paralax.agents.market_mapper.acceptance import output_handover_failures
from paralax.agents.market_mapper.dedupe import (
    DedupeConfig,
    build_rows,
    dedupe,
    listing_from_platform,
    reject_rows,
)
from paralax.agents.market_mapper.persist import persist
from paralax.agents.registry import agent_job_handler
from paralax.core.config import Settings
from paralax.db.models import Company
from paralax.db.models.chat import ChatMessage
from paralax.orchestrator import queue
from paralax.orchestrator.handlers import JobContext
from paralax.services.campaign_options import set_listing_scraping
from tests.agents.market_mapper import world

DC = "https://www.dubicars.com/dealers"


def _dc(slug: str, name: str, lat: float, lng: float, **kw: Any) -> Listing:
    return Listing(
        platform="dubicars.com",
        name=name,
        listing_url=f"{DC}/dubai-{slug}",
        listing_id=slug.rsplit("-", 1)[-1],
        city="Dubai",
        address="Dubai, United Arab Emirates",
        location=LatLng(latitude=lat, longitude=lng),
        category="Car dealer",
        **kw,
    )


def platform_rows() -> list[Listing]:
    return [
        # the same dealer as the map's Al Saqer (pin ~10 m away), no contacts on the card
        _dc("al-saqer-used-cars-11", "Al Saqer Used Cars", 25.18025, 55.36505, extra={"cars_listed": 85}),
        # only on DubiCars, with a public phone: kept
        _dc(
            "desert-wheels-12",
            "Desert Wheels Motors",
            25.1700,
            55.3800,
            phones=["+97142221111"],
            extra={"cars_listed": 12},
        ),
        # only on DubiCars, no phone on the card; the dealer page has one (and the dealer's own site)
        _dc("hidden-cars-13", "Hidden Cars Trading", 25.1600, 55.3900),
        # only on DubiCars, nothing anywhere: rejected as platform_only
        _dc("ghost-auto-14", "Ghost Auto", 25.1500, 55.4000),
    ]


def listings_source() -> FakeListings:
    hidden = platform_rows()[2]
    details = {
        hidden.listing_url: hidden.model_copy(
            update={
                "phones": ["+97143334444"],
                "website": "https://hiddencars.example/",
                "price_band": "AED 20k+",
            }
        )
    }
    return FakeListings(platform_rows(), details=details, failing_platforms={"dubizzle.com"})


@pytest.fixture
def source() -> FakeListings:
    return listings_source()


@pytest.fixture
def handler(clock, source) -> Iterator:
    def adapters(jctx: Any, job: Any) -> dict[str, Any]:
        return {**world.adapters(clock), "listings": source}

    h = agent_job_handler(
        "market_mapper", llm_factory=lambda jctx, job: world.llm(), adapters_factory=adapters
    )
    yield h
    agent_job_handler("market_mapper")


def _dry_run(session, clock, handler, campaign_id: str) -> dict:
    job = queue.enqueue(
        session,
        kind="agent.market_mapper",
        idempotency_key=f"mm:{campaign_id}",
        payload={"mode": "dry_run", "input": {"campaign_id": campaign_id}},
        campaign_id=campaign_id,
        clock=clock,
    )
    jctx = JobContext(
        session=session,
        clock=clock,
        settings=Settings(_env_file=None, paralax_env="test"),
        worker_id="w-test",
    )
    return handler(jctx, job)


def test_platforms_first_then_map_merge_and_keep_platform_only_companies(
    session, clock, handler, source
) -> None:
    camp = world.campaign(session)
    set_listing_scraping(session, camp, True, user_id="admin", clock=clock)
    out = _dry_run(session, clock, handler, camp.id)["output"]
    assert out["decision"] == "mapped"

    plat = out["platforms"]
    assert plat["status"] == "swept" and plat["configured"] == ["dubicars.com", "dubizzle.com"]
    assert plat["by_platform"]["dubicars.com"]["listings"] == 4
    assert plat["by_platform"]["dubizzle.com"]["errors"]  # one platform failing never stops the run
    assert "listing_platform_errors" in out["flags"]
    assert {r["platform"] for r in source.requests} == {"dubicars.com", "dubizzle.com"}
    assert {r["location"] for r in source.requests} == {"Dubai"}

    # platforms are read BEFORE the map sweep (MM-041)
    caps = [(e["capability"], e["action"]) for e in out["run_log"]]
    assert caps.index(("listings", "search")) < caps.index(("places", "search"))

    # listing pages read only for rows with no phone and no website (MM-045)
    assert sorted(source.detail_requests) == sorted(
        [f"{DC}/dubai-al-saqer-used-cars-11", f"{DC}/dubai-hidden-cars-13", f"{DC}/dubai-ghost-auto-14"]
    )
    assert plat["detail_reads"] == 3

    by_name = {c["name"]: c for c in out["companies"]}
    assert set(by_name) == {
        "Al Saqer Used Cars L.L.C",
        "AutoNova",
        "Desert Wheels Motors",
        "Hidden Cars Trading",
    }

    # dedupe across sources: DubiCars' Al Saqer is the map's Al Saqer (MM-043), with both sources kept
    saqer = by_name["Al Saqer Used Cars L.L.C"]
    kinds = {(s["kind"], s.get("platform")) for s in saqer["sources"]}
    assert ("listing", "dubicars.com") in kinds and ("places", None) in kinds
    assert saqer["website_domain"] == "saqercars.example"  # the platform page is never the own site (MM-029)
    assert f"{DC}/dubai-al-saqer-used-cars-11" in saqer["profile_urls"]
    assert saqer["external_ids"]["listing_urls"] == {"dubicars.com": [f"{DC}/dubai-al-saqer-used-cars-11"]}
    assert {"kind": "listed_inventory", "value": 85}.items() <= next(
        s for s in saqer["size_signal"] if s["kind"] == "listed_inventory"
    ).items()
    assert len(saqer["branches"]) == 1  # a platform row never makes a branch of its own
    merges = [m for m in out["dedupe"]["merges"] if m["rule"] == "MM-043"]
    assert merges and any("platform:dubicars.com" in m["keys"] for m in merges)

    # platform-only companies with a phone (card) or a website (listing page) are kept
    desert = by_name["Desert Wheels Motors"]
    assert desert["phones"][0]["e164"] == "+97142221111" and desert["website"] is None
    assert desert["emirate"] == "Dubai" and desert["sources"][0]["kind"] == "listing"
    hidden = by_name["Hidden Cars Trading"]
    assert hidden["website_domain"] == "hiddencars.example" and hidden["phones"][0]["e164"] == "+97143334444"
    assert {s["kind"] for s in hidden["size_signal"]} >= {"price_band"}

    rejected = {(r["name"], r["reason"]) for r in out["rejected"]}
    assert ("Ghost Auto", "platform_only") in rejected
    assert ("Glow Used Cars", "platform_only") in rejected  # the places-only rule is unchanged

    summary = out["sources_summary"]
    assert summary["by_source"] == {"dubicars.com": 3, "the map": 2} and summary["on_more_than_one"] == 1
    assert summary["message"].startswith(
        "Found 4 used-car dealers: 3 from dubicars.com, 2 from the map, 1 on both"
    )
    assert "Could not read: dubizzle.com" in summary["message"]
    assert out["owner_update"] == summary["message"]
    assert out["stats"]["platform_listings"] == 4
    assert output_handover_failures(out) == []

    # persist: listing URLs kept on the company, the owner told in the Market Mapper's chat, idempotent
    persist(session, out, campaign_id=camp.id, clock=clock)
    persist(session, out, campaign_id=camp.id, clock=clock)
    company = session.scalars(select(Company).where(Company.name == "Desert Wheels Motors")).one()
    assert company.external_ids["listing_urls"] == {"dubicars.com": [f"{DC}/dubai-desert-wheels-12"]}
    assert any(s["kind"] == "listing" for s in company.sources)
    msgs = session.scalars(select(ChatMessage).where(ChatMessage.agent == "market_mapper")).all()
    assert [m.body for m in msgs] == [summary["message"]] and msgs[0].campaign_id == camp.id


def test_switch_off_skips_every_platform_and_says_so(session, clock, handler, source) -> None:
    camp = world.campaign(session)  # listing_scraping is off by default
    out = _dry_run(session, clock, handler, camp.id)["output"]
    assert out["decision"] == "mapped"
    assert out["platforms"]["status"] == "skipped_switch_off"
    assert source.requests == [] and source.detail_requests == []
    assert "listing_platforms_skipped" in out["flags"]
    assert {c["name"] for c in out["companies"]} == {"Al Saqer Used Cars L.L.C", "AutoNova"}  # map only
    assert "were skipped: the listing scraping switch is off" in out["owner_update"]
    assert not any(e["capability"] == "listings" for e in out["run_log"])


def test_suggested_platforms_become_one_gate4_proposal(session, clock, source) -> None:
    llm = world.llm()
    inds = dict(world.INDUSTRIES)
    inds["industries"] = [
        {
            **inds["industries"][0],
            "listing_platforms": ["dubicars.com", "https://www.carswitch.com/", "yallamotor.com"],
        },
        *inds["industries"][1:],
    ]
    llm.responses["market_mapper.industries"] = inds

    def adapters(jctx: Any, job: Any) -> dict[str, Any]:
        return {**world.adapters(clock), "listings": source}

    h = agent_job_handler("market_mapper", llm_factory=lambda jctx, job: llm, adapters_factory=adapters)
    try:
        camp = world.campaign(session)
        set_listing_scraping(session, camp, True, user_id="admin", clock=clock)
        res = _dry_run(session, clock, h, camp.id)
    finally:
        agent_job_handler("market_mapper")
    props = [
        p
        for p in res["would_apply"]["proposed_decisions"]
        if p["default_key"].startswith("listing_platforms.")
    ]
    assert len(props) == 1 and props[0]["default_key"] == "listing_platforms.used_car_dealers"
    value = props[0]["proposed_value"]
    assert [v["platform"] for v in value] == [
        "dubicars.com",
        "dubizzle.com",
        "carswitch.com",
        "yallamotor.com",
    ]
    # never read before approval (MM-046)
    assert {r["platform"] for r in source.requests} == {"dubicars.com", "dubizzle.com"}


def test_dedupe_platform_rows_against_map_rows_unit() -> None:
    from paralax.agents.defaults import EffectiveDefaults
    from paralax.agents.knowledge import KnowledgeBase
    from paralax.agents.market_mapper.dedupe import listing_from_place

    kb = KnowledgeBase.load("market_mapper")
    cfg = DedupeConfig.from_defaults(EffectiveDefaults(agent="market_mapper", base=kb.defaults))
    p = world.places()[0]  # Al Saqer on the map
    near = listing_from_platform(
        cfg, platform_rows()[0], query="used car dealers", industry_id="used_car_dealers", area="Dubai"
    )
    far = listing_from_platform(
        cfg,
        platform_rows()[0].model_copy(
            update={
                "listing_url": f"{DC}/dubai-al-saqer-x-99",
                "location": LatLng(latitude=25.30, longitude=55.50),
            }
        ),
        query="used car dealers",
        industry_id="used_car_dealers",
        area="Dubai",
    )
    res = dedupe([listing_from_place(cfg, p, query="used cars", language="en"), near, far], cfg)
    assert [len(g) for g in res.groups] == [2, 1]  # the near one merged, the far one is not
    assert res.review and res.review[0]["rule"] == "MM-043"  # same name elsewhere -> review, not a merge
    rows = build_rows(res, cfg, retrieved_at="2026-11-09T08:00:00+00:00")
    kept, rejected = reject_rows(rows, do_not_target=[], cfg=cfg)
    assert [r["name"] for r in kept] == ["Al Saqer Used Cars L.L.C"]
    assert [r["reason"] for r in rejected] == ["platform_only"]
