"""Integration: Agent 4 findings -> Report Builder job (dry run) -> versioned reports, handover and KPI."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from paralax.agents.proxy_researcher.agent import ProxyResearcher
from paralax.agents.proxy_researcher.persist import persist as persist_findings
from paralax.agents.registry import agent_job_handler
from paralax.agents.report_builder import acceptance, kpis
from paralax.agents.report_builder.agent import ReportBuilder
from paralax.agents.report_builder.pages import one_sentence
from paralax.agents.report_builder.persist import persist
from paralax.core.config import Settings
from paralax.db.models import Finding, HandoverCheck, Lead, Message, Person, Report
from paralax.llm import FakeLLM
from paralax.orchestrator import queue
from paralax.orchestrator.handlers import JobContext
from paralax.storage.blobs import BlobStore
from tests.agents.proxy_researcher.world import build_world

AGENT = "report_builder"


@pytest.fixture
def store(tmp_path) -> BlobStore:
    return BlobStore(tmp_path / "blobs")


@pytest.fixture
def restore_handler():
    yield
    agent_job_handler(AGENT)


def research(w, store: BlobStore, ccs=None) -> None:
    for cc in ccs or w.ccs:
        r = ProxyResearcher().run(w.ctx("proxy_researcher"), {"campaign_company_id": cc.id})
        persist_findings(w.session, r, campaign_id=w.campaign.id, clock=w.clock, blobs=store)


def test_dry_run_job_builds_ranked_pages(session, clock, store, restore_handler) -> None:
    w = build_world(session, clock, n=6)
    research(w, store)
    handle = agent_job_handler(AGENT, llm_factory=lambda j, job: FakeLLM())
    job = queue.enqueue(
        session,
        kind=f"agent.{AGENT}",
        idempotency_key="rb1",
        campaign_id=w.campaign.id,
        payload={"mode": "dry_run", "input": {"campaign_id": w.campaign.id}},
        clock=clock,
    )
    res = handle(
        JobContext(
            session=session, clock=clock, settings=Settings(_env_file=None, paralax_env="test"), worker_id="t"
        ),
        job,
    )
    out = res["output"]
    assert res["mode"] == "dry_run" and session.scalars(select(Report)).all() == []  # nothing written
    assert len(out["companies"]) == 6
    view = out["industry_views"]["clinics"]
    assert (
        view["metric"] == "owner_response_rate" and view["n"] == 6 and view["label"] == "Early read (n = 6)"
    )
    for c in out["companies"]:
        assert c["status"] == "ready" and c["rank_mode"] == "count" and c["peers"] == 6
        assert one_sentence(c["headline"]) and len(c["headline"].split()) <= 30
        assert c["self_check"]["verdict"] == "accept", c["self_check"]
        page = c["page"]
        assert page["data_as_of"] == "2026-11-09" and "Data as of 9 Nov 2026" in page["footer"]
        assert "Clinic" not in page["best_peers"]["text"]  # peers stay anonymous
        others = [x.name for x in w.companies if x.id != c["company_id"]]
        blob = str(page)
        assert not any(name in blob for name in others)
        f = session.get(Finding, c["headline_finding_id"])
        assert f is not None and f.metric_key == "owner_response_rate"


def test_too_few_peers_says_so_and_returns_to_agent_4(session, clock, store) -> None:
    w = build_world(session, clock, n=3)
    research(w, store)
    out = ReportBuilder().run(w.ctx(AGENT), {"campaign_id": w.campaign.id}).output
    for c in out["companies"]:
        assert c["status"] == "insufficient_peers" and c["returned_to"] == "agent_4"
        assert c["rank"] is None and "No rank yet" in c["rank_text"]
        assert "too few to rank" in c["headline"]
    persist(
        session,
        ReportBuilder().run(w.ctx(AGENT), {"campaign_id": w.campaign.id}),
        campaign_id=w.campaign.id,
        clock=clock,
        blobs=store,
    )
    reports = session.scalars(select(Report)).all()
    assert len(reports) == 3 and all(r.rank is None and r.peers == 3 for r in reports)
    assert all("No rank yet" in r.body_html for r in reports)
    res = acceptance.check_campaign(session, w.campaign.id)
    assert res["handover_allowed"] is True  # an explicit "insufficient peers" counts for Agent 9


def test_company_without_findings_is_blocked(session, clock, store) -> None:
    w = build_world(session, clock, n=6)
    research(w, store, ccs=w.ccs[:5])
    out = ReportBuilder().run(w.ctx(AGENT), {"campaign_id": w.campaign.id}).output
    blocked = [c for c in out["companies"] if c["status"] == "blocked"]
    assert [c["campaign_company_id"] for c in blocked] == [w.ccs[5].id]
    assert blocked[0]["page"] is None and blocked[0]["returned_to"] == "agent_4"
    check = acceptance.check_output(out)
    assert check["handover_allowed"] is False and w.ccs[5].id in check["incomplete"]


def test_persist_versions_idempotent_and_living(session, clock, store) -> None:
    w = build_world(session, clock, n=6)
    research(w, store, ccs=w.ccs[:5])
    first = persist(
        session,
        ReportBuilder().run(w.ctx(AGENT), {"campaign_id": w.campaign.id}),
        campaign_id=w.campaign.id,
        clock=clock,
        blobs=store,
    )
    assert first["created"] == 5 and set(first["versions"].values()) == {1}
    rows = session.scalars(select(Report)).all()
    assert all(r.body_html.startswith("<!doctype html>") and store.verify(r.blob_key) for r in rows)
    assert all(r.headline and r.headline_finding_id and "Data as of 9 Nov 2026" in r.body_html for r in rows)
    again = persist(
        session,
        ReportBuilder().run(w.ctx(AGENT), {"campaign_id": w.campaign.id}),
        campaign_id=w.campaign.id,
        clock=clock,
        blobs=store,
    )
    assert again["created"] == 0 and again["unchanged"] == 5
    # a new comparable finding arrives later: every page moves to v2, v1 is kept, a change note is written
    clock.advance(days=1)
    research(w, store, ccs=w.ccs[5:])
    third = persist(
        session,
        ReportBuilder().run(w.ctx(AGENT), {"campaign_id": w.campaign.id}),
        campaign_id=w.campaign.id,
        clock=clock,
        blobs=store,
    )
    assert third["versions"][w.ccs[0].id] == 2 and third["versions"][w.ccs[5].id] == 1
    v = session.scalars(
        select(Report).where(Report.campaign_company_id == w.ccs[0].id).order_by(Report.version)
    ).all()
    assert [r.version for r in v] == [1, 2] and v[0].peers == 5 and v[1].peers == 6
    assert "Changes since the last version: peers 5 -&gt; 6" in v[1].body_html and "v2" in v[1].body_html


def test_handover_check_and_kpi(session, clock, store) -> None:
    w = build_world(session, clock, n=6)
    research(w, store)
    persist(
        session,
        ReportBuilder().run(w.ctx(AGENT), {"campaign_id": w.campaign.id}),
        campaign_id=w.campaign.id,
        clock=clock,
        blobs=store,
    )
    res = acceptance.record_handover(session, w.campaign.id, clock=clock)
    assert res["handover_allowed"] is True and len(res["complete"]) == 6
    assert session.scalars(select(HandoverCheck).where(HandoverCheck.from_agent == AGENT)).one().passed
    k = kpis.p12_report_before_first_message(session, w.campaign.id)
    assert (k["numerator"], k["denominator"]) == (6, 6)
    person = Person(company_id=w.companies[0].id, is_company_contact=True)
    session.add(person)
    session.flush()
    lead = Lead(campaign_id=w.campaign.id, person_id=person.id, campaign_company_id=w.ccs[0].id)
    session.add(lead)
    session.flush()
    first_report = session.scalars(select(Report).where(Report.campaign_company_id == w.ccs[0].id)).one()
    session.add(
        Message(
            lead_id=lead.id,
            channel="email",
            direction="out",
            status="sent",
            sent_at=first_report.created_at - timedelta(days=1),
        )
    )
    session.flush()
    assert kpis.p12_report_before_first_message(session, w.campaign.id)["numerator"] == 5
    assert kpis.record_snapshot(session, w.campaign.id, clock=clock).value == pytest.approx(5 / 6)
