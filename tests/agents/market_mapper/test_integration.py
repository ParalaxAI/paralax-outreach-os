"""Market Mapper end to end on a small fixture: the job handler in dry_run, persist (twice), the handover
check,
and the KPIs over the database."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import func, select

from paralax.agents.market_mapper import agent as mm_agent  # noqa: F401  (registers the agent)
from paralax.agents.market_mapper.acceptance import (
    brief_failures,
    check_brief_handover,
    check_mapper_handover,
    output_handover_failures,
)
from paralax.agents.market_mapper.kpis import companies_listed, coverage, handover_quality
from paralax.agents.market_mapper.persist import persist
from paralax.agents.registry import agent_job_handler
from paralax.core.config import Settings
from paralax.db.models import (
    CampaignCompany,
    Company,
    ContactPoint,
    DecisionLog,
    Event,
    HandoverCheck,
    Industry,
    Lead,
    Person,
)
from paralax.orchestrator import queue
from paralax.orchestrator.handlers import JobContext
from tests.agents.market_mapper import world


@pytest.fixture
def handler(clock) -> Iterator:
    h = agent_job_handler(
        "market_mapper",
        llm_factory=lambda jctx, job: world.llm(),
        adapters_factory=lambda jctx, job: world.adapters(clock),
    )
    yield h
    agent_job_handler("market_mapper")  # restore the default factories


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


def _counts(session) -> dict[str, int]:
    return {
        m.__name__: int(session.scalar(select(func.count(m.id))) or 0)
        for m in (Industry, Company, CampaignCompany, Person, Lead, ContactPoint)
    }


def test_dry_run_maps_dedupes_enriches_and_persists_idempotently(session, clock, handler) -> None:
    camp = world.campaign(session)
    res = _dry_run(session, clock, handler, camp.id)
    out = res["output"]
    assert res["mode"] == "dry_run" and out["decision"] == "mapped"
    assert session.scalars(select(DecisionLog)).all() == []  # a dry run applies nothing
    assert out["brief"]["accepted"] is True and out["chosen_first"] == "used_car_dealers"
    assert [i["id"] for i in out["industries"] if i["status"] == "mapped"] == ["used_car_dealers"]
    assert {q["language"] for q in out["queries"]} == {"en", "ar"}
    adj = res["would_apply"]["proposed_decisions"][0]
    assert adj["default_key"] == "industries.adjacent"
    # the brief's own industry is not in the list, and the reasoning says which rank it took
    chosen_rank = next(i["rank"] for i in out["industries"] if i["id"] == "used_car_dealers")
    assert chosen_rank not in {x["rank"] for x in adj["proposed_value"]}
    assert f"Rank {chosen_rank}," in adj["reasoning"] and "brief's own industry" in adj["reasoning"]
    assert out["cost"]["projected_cost_usd"] == 0.0  # the fake Places adapter is not billed

    rejected = {(r["fixture_id"].split("#")[0], r["reason"]) for r in out["rejected"]}
    assert rejected == {
        ("pl-falcons", "do_not_target"),
        ("pl-closed", "closed"),
        ("pl-insta", "platform_only"),
    }
    by_name = {c["name"]: c for c in out["companies"]}
    assert set(by_name) == {"Al Saqer Used Cars L.L.C", "AutoNova"}
    saqer, nova = by_name["Al Saqer Used Cars L.L.C"], by_name["AutoNova"]
    assert saqer["name_ar"] == "الصقر للسيارات المستعملة" and saqer["website_domain"] == "saqercars.example"
    assert len(nova["branches"]) == 2 and nova["is_group"]
    assert all(c["industry_id"] == "used_car_dealers" for c in out["companies"])

    # contacts: role email verified for the company contact; a personal email is never stored (MM-040)
    contacts = {(x["channel"], x["value"]): x for x in saqer["contacts"]}
    assert contacts[("email", "info@saqercars.example")]["verification"] == "verified"
    assert ("email", "ahmed.k@saqercars.example") not in contacts
    assert contacts[("whatsapp", "+971501234567")]["publicly_listed"] is True
    assert contacts[("phone", "+97143217788")]["source"]
    nova_email = next(x for x in nova["contacts"] if x["channel"] == "email")
    assert nova_email["verification"] == "risky"  # catch-all is never verified by default
    assert out["enrichment"]["personal_emails_skipped"] == 1
    assert output_handover_failures(out) == []

    first = persist(session, out, campaign_id=camp.id, clock=clock)
    counts = _counts(session)
    assert first["created"] == {
        "industries": 1,
        "companies": 2,
        "campaign_companies": 2,
        "people": 2,
        "leads": 2,
        "contact_points": counts["ContactPoint"],
    }
    assert len(first["campaign_company_ids"]) == 2 and len(first["lead_ids"]) == 2
    lead = session.get(Lead, first["lead_ids"][0])
    person = session.get(Person, lead.person_id)
    assert lead.buying_role == "company_contact" and lead.wave == 1 and lead.state == "new"
    assert person.is_company_contact and person.full_name == ""
    cp = session.scalars(
        select(ContactPoint).where(ContactPoint.value_normalized == "info@saqercars.example")
    ).one()
    assert cp.verification == "verified" and cp.verifier == "fake" and cp.verified_at is not None
    company = session.get(Company, first["company_ids"][0])
    assert company.normalized_domain and company.external_ids["google_place_ids"]
    merged = session.scalars(select(Event).where(Event.type == "market_mapper.merged")).all()
    assert merged
    # one summary event per company, never a listing "merged into itself", never repeated per search hit
    assert len({e.entity_id for e in merged}) == len(merged)
    assert all(e.payload["kept"] not in e.payload["merged"] for e in merged)

    second = persist(session, out, campaign_id=camp.id, clock=clock)
    assert _counts(session) == counts
    assert second["created"] == {k: 0 for k in first["created"]}
    assert second["campaign_company_ids"] == first["campaign_company_ids"]
    assert second["lead_ids"] == first["lead_ids"]

    assert check_mapper_handover(session, camp.id, clock=clock) is True
    assert companies_listed(session, camp.id) == {"total": 2, "by_industry": {"used_car_dealers": 2}}
    cov = coverage(
        session,
        camp.id,
        [
            {"name": "Saqer Cars", "website": "https://saqercars.example"},
            {"name": "Nova", "phone": "04 282 9000"},
            {"name": "Grand Auto Plaza", "phone": "04 999 1111"},
        ],
        source={"name": "DubiCars dealer pages", "derived_from_google": False},
    )
    assert cov["matched"] == 2 and cov["sample"] == 3 and cov["unmatched"][0]["status"] == "needs_review"
    assert cov["ci_method"] == "wilson" and cov["ci95"][0] < cov["point"] < cov["ci95"][1]
    assert (
        coverage(session, camp.id, [{"name": "x"}], source={"derived_from_google": True})["status"]
        == "not_measured"
    )


def test_handover_check_fails_on_a_bad_row_and_counts_in_quality(session, clock, handler) -> None:
    camp = world.campaign(session)
    out = _dry_run(session, clock, handler, camp.id)["output"]
    persist(session, out, campaign_id=camp.id, clock=clock)
    bad = Company(name="Nameless Motors", website="", phones=[], city="Dubai", country="AE")
    session.add(bad)
    session.flush()
    session.add(CampaignCompany(campaign_id=camp.id, company_id=bad.id, industry_id=None))
    session.flush()
    assert check_mapper_handover(session, camp.id, clock=clock) is False
    row = session.scalars(select(HandoverCheck).order_by(HandoverCheck.created_at.desc())).first()
    assert row.from_agent == "market_mapper" and row.to_agent == "qualifier"
    assert any("no website and no phone" in r for r in row.reasons) and any(
        "no industry" in r for r in row.reasons
    )
    assert handover_quality(session)["rejection_rate"] == 1.0


def test_a_returned_brief_maps_nothing(session, clock, handler) -> None:
    camp = world.campaign(session, direction="Car dealers in the UAE")
    res = _dry_run(session, clock, handler, camp.id)
    out = res["output"]
    assert out["decision"] == "return_brief" and out["companies"] == [] and out["industries"] == []
    assert any("too short" in r for r in out["brief"]["reasons"])
    assert res["would_apply"]["human_tasks"] == 1
    assert persist(session, out, campaign_id=camp.id, clock=clock)["company_ids"] == []
    assert brief_failures(session, camp.id, clock=clock)
    assert check_brief_handover(session, camp.id, clock=clock) is False


def test_a_geography_outside_the_uae_is_proposed_not_mapped(session, clock, handler) -> None:
    camp = world.campaign(session, geography="Riyadh")
    out = _dry_run(session, clock, handler, camp.id)
    assert out["output"]["decision"] == "blocked_geography"
    keys = [p["default_key"] for p in out["would_apply"]["proposed_decisions"]]
    assert "geography.tiling_area" in keys


def test_the_owners_company_cap_limits_a_pilot_campaign(session, clock, handler) -> None:
    """Owner, 13 Nov 2026: a demo/pilot campaign maps at most N companies (with a website first)."""
    from paralax.services.campaign_options import map_cap, set_map_cap

    camp = world.campaign(session)
    assert set_map_cap(session, camp, 1, user_id="owner") == 1 and map_cap(camp) == 1
    out = _dry_run(session, clock, handler, camp.id)["output"]
    assert out["decision"] == "mapped"
    assert len(out["companies"]) == 1 and out["not_mapped_over_cap"] == 1
    assert out["companies"][0]["website"]  # a company with its own site is kept first
    assert out["enrichment"]["sites"] == 1  # the dropped company's site was never read
    with pytest.raises(ValueError):
        set_map_cap(session, camp, 0, user_id="owner")
    assert set_map_cap(session, camp, None, user_id="owner") is None
