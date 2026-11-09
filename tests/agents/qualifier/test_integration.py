"""Qualifier end to end: the job handler in dry_run, the live result applied (findings) and persisted twice,
the
handover check, exclusions, the signal-map gate, and the P1 vs P3 KPI over the database."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import func, select

from paralax.agents.base import AgentContext, apply_result
from paralax.agents.defaults import effective_defaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.qualifier import agent as ql_agent  # noqa: F401  (registers the agent)
from paralax.agents.qualifier.acceptance import check_qualifier_handover, qualifier_handover_failures
from paralax.agents.qualifier.kpis import p1_vs_p3, priority_distribution
from paralax.agents.qualifier.persist import persist
from paralax.agents.registry import agent_job_handler, get_agent
from paralax.core.config import Settings
from paralax.db.models import Campaign, CampaignCompany, Company, Event, Finding, HandoverCheck, Lead, Person
from paralax.orchestrator import queue
from paralax.orchestrator.handlers import JobContext
from tests.agents.qualifier import world


@pytest.fixture
def handler(clock) -> Iterator:
    h = agent_job_handler(
        "qualifier",
        llm_factory=lambda jctx, job: world.llm(),
        adapters_factory=lambda jctx, job: {"web_fetch": world.fetcher(clock)},
    )
    yield h
    agent_job_handler("qualifier")


def _dry_run(session, clock, handler, cc: CampaignCompany) -> dict:
    job = queue.enqueue(
        session,
        kind="agent.qualifier",
        idempotency_key=f"ql:{cc.id}",
        payload={"mode": "dry_run", "input": {"campaign_company_id": cc.id}},
        campaign_id=cc.campaign_id,
        company_id=cc.company_id,
        clock=clock,
    )
    jctx = JobContext(
        session=session,
        clock=clock,
        settings=Settings(_env_file=None, paralax_env="test"),
        worker_id="w-test",
    )
    return handler(jctx, job)


def _live(session, clock, cc: CampaignCompany):
    kb = KnowledgeBase.load("qualifier")
    ctx = AgentContext(
        session=session,
        clock=clock,
        settings=None,
        campaign_id=cc.campaign_id,
        job_id=None,
        adapters={"web_fetch": world.fetcher(clock)},
        llm=world.llm(),
        knowledge=kb,
        defaults=effective_defaults(session, "qualifier", campaign_id=cc.campaign_id, kb=kb),
        agent_name="qualifier",
    )
    result = get_agent("qualifier").run(ctx, {"campaign_company_id": cc.id})
    applied = apply_result(session, result, agent="qualifier", clock=clock)
    return result, applied


def test_dry_run_scores_from_the_site_and_careers_page(session, clock, handler) -> None:
    cc = world.mapped_company(session)
    res = _dry_run(session, clock, handler, cc)
    out = res["output"]
    assert res["mode"] == "dry_run" and out["decision"] == "scored"
    assert (out["offer_type"], out["problem"], out["industry"]) == (
        "speed_to_lead",
        "slow_reply",
        "used_car_dealers",
    )
    sc = out["scores"]
    assert sc["size"]["value"] == 3 and sc["size"]["evidence"] == ["X1"]  # 4 branches = very big for dealers
    assert sc["hard_intent"]["value"] == 3 and sc["hard_intent"]["evidence"] == [
        "J1"
    ]  # 7-day exact-role post
    assert sc["soft_intent"]["value"] == 2 and set(sc["soft_intent"]["evidence"]) == {"W1", "O1"}
    assert out["priority"] == 1 and out["rank"] == 1 and out["flags"] == []
    assert out["version"]["playbook"] and len(out["version"]["defaults_sha256"]) == 64
    assert "X2" not in {e["id"] for e in out["evidence"]}  # the ungrounded headcount was dropped
    job_post = next(e for e in out["evidence"] if e["id"] == "J1")
    assert job_post["match_key"].startswith("own careers page") and job_post["published_at"] == "2026-11-02"
    srcs = {s["name"]: s for s in out["signal_sources"]}
    assert srcs["job_boards"]["available"] is False and srcs["company_website"]["available"] is True
    assert {"en", "ar"} <= set(out["languages_searched"])
    assert res["would_apply"]["findings"] == len(out["evidence"])
    assert session.scalar(select(func.count(Finding.id))) == 0


def test_live_result_persists_idempotently_and_passes_the_handover(session, clock) -> None:
    cc = world.mapped_company(session)
    result, applied = _live(session, clock, cc)
    assert len(applied["finding_ids"]) == len(result.findings) > 0
    f = session.get(Finding, applied["finding_ids"][0])
    assert f.kind == "public_fact" and f.source_url and f.observed_at and f.captured_by == "qualifier"

    first = persist(
        session, result, campaign_id=cc.campaign_id, clock=clock, finding_ids=applied["finding_ids"]
    )
    snapshot = dict(session.get(CampaignCompany, cc.id).scores)
    assert first["status"] == "qualified" and first["priority"] == 1 and first["rank"] == 1
    assert first["missing_findings"] == [] and first["next"] == "buyer_mapper"
    assert snapshot["hard_intent"]["finding_ids"] == [first["finding_ids"]["J1"]]
    n_findings = session.scalar(select(func.count(Finding.id)))
    n_events = session.scalar(select(func.count(Event.id)))

    again = persist(
        session, result, campaign_id=cc.campaign_id, clock=clock
    )  # findings looked up, not passed
    assert again == first
    assert session.get(CampaignCompany, cc.id).scores == snapshot
    assert session.scalar(select(func.count(Finding.id))) == n_findings
    assert session.scalar(select(func.count(Event.id))) == n_events  # nothing changed: no new event

    assert qualifier_handover_failures(session, cc.id) == []
    assert check_qualifier_handover(session, cc.id, clock=clock) is True
    row = session.get(CampaignCompany, cc.id)
    row.scores = {**row.scores, "hard_intent": {**row.scores["hard_intent"], "finding_ids": []}}
    session.flush()
    assert check_qualifier_handover(session, cc.id, clock=clock) is False
    hc = session.scalars(select(HandoverCheck).order_by(HandoverCheck.created_at.desc())).first()
    assert hc.from_agent == "qualifier" and any("cites no finding" in r for r in hc.reasons)


def test_ranks_are_recomputed_across_the_campaign(session, clock) -> None:
    a = world.mapped_company(session)
    camp = session.get(Campaign, a.campaign_id)
    b = world.mapped_company(session, name="Small Lot Autos", campaign=camp, website=None)
    for cc in (a, b):
        result, applied = _live(session, clock, cc)
        persist(session, result, campaign_id=cc.campaign_id, clock=clock, finding_ids=applied["finding_ids"])
    rows = {cc.id: session.get(CampaignCompany, cc.id) for cc in (a, b)}
    assert rows[a.id].priority == 1 and rows[b.id].priority == 3
    assert rows[a.id].scores["rank"] == 1 and rows[b.id].scores["rank"] == 1
    assert "low_footprint" in rows[b.id].scores["flags"]
    assert priority_distribution(session, camp.id) == {
        "p1": 1,
        "p2": 0,
        "p3": 1,
        "excluded": 0,
        "unscored": 0,
    }


def test_do_not_target_is_excluded_and_never_handed_over(session, clock, handler) -> None:
    cc = world.mapped_company(session, name="Falcons GT Motors")
    out = _dry_run(session, clock, handler, cc)["output"]
    assert out["decision"] == "excluded" and out["excluded"] == {"reason": "do_not_target"}
    assert out["scores"] is None and out["priority"] is None
    ret = persist(session, out, campaign_id=cc.campaign_id, clock=clock)
    assert ret["status"] == "excluded" and session.get(CampaignCompany, cc.id).priority is None
    assert check_qualifier_handover(session, cc.id, clock=clock) is False


def test_an_industry_without_a_signal_map_waits_for_approval(session, clock, handler) -> None:
    cc = world.mapped_company(session, industry="veterinary_clinics")
    res = _dry_run(session, clock, handler, cc)
    assert res["output"]["decision"] == "waiting_for_approval"
    assert [p["default_key"] for p in res["would_apply"]["proposed_decisions"]] == [
        "signal_map.veterinary_clinics"
    ]
    assert persist(session, res["output"], campaign_id=cc.campaign_id, clock=clock)["status"] == "mapped"


def test_p1_vs_p3_kpi_from_lead_states(session, clock) -> None:
    camp = Campaign(name="kpi")
    session.add(camp)
    session.flush()

    def add(priority: int, contacted: int, positive: int) -> None:
        for i in range(contacted):
            c = Company(name=f"P{priority}-{i}")
            session.add(c)
            session.flush()
            cc = CampaignCompany(campaign_id=camp.id, company_id=c.id, priority=priority, status="qualified")
            p = Person(company_id=c.id, is_company_contact=True)
            session.add_all([cc, p])
            session.flush()
            session.add(
                Lead(
                    campaign_id=camp.id,
                    person_id=p.id,
                    campaign_company_id=cc.id,
                    state="warm" if i < positive else "contacted",
                )
            )
        session.flush()

    add(1, 60, 12)
    add(3, 60, 5)
    kpi = p1_vs_p3(session, camp.id)
    assert kpi["counts"][1] == {"companies": 60, "contacted": 60, "positive": 12}
    assert kpi["rr"] == pytest.approx(2.4, abs=0.01) and kpi["rr_ci95_katz"] == pytest.approx(
        [0.9, 6.39], abs=0.01
    )
    assert kpi["status"] == "inconclusive" and kpi["report"]["sample_size_needed"]["more_per_group"] > 0
