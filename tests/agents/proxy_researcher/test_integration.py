"""Integration: the agent via its job handler (dry run), persist idempotency, the owner switch, Gate 4."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select

from paralax.adapters.registry import get_adapter
from paralax.agents.base import AdapterLookup, apply_result
from paralax.agents.proxy_researcher import acceptance, kpis
from paralax.agents.proxy_researcher.agent import ProxyResearcher
from paralax.agents.proxy_researcher.findings import wording_problems
from paralax.agents.proxy_researcher.persist import persist
from paralax.agents.registry import agent_job_handler
from paralax.core.config import Settings
from paralax.db.models import Decision, Evidence, Finding, HandoverCheck, Lead, Message, Person
from paralax.llm import FakeLLM
from paralax.orchestrator import queue
from paralax.orchestrator.handlers import JobContext
from paralax.storage.blobs import BlobStore
from tests.agents.proxy_researcher.world import build_world

AGENT = "proxy_researcher"


@pytest.fixture
def restore_handler():
    yield
    agent_job_handler(AGENT)  # back to the default factories


def _run_job(w, inp: dict[str, Any], adapters: Any) -> dict[str, Any]:
    handle = agent_job_handler(
        AGENT, llm_factory=lambda j, job: FakeLLM(), adapters_factory=lambda j, job: adapters
    )
    job = queue.enqueue(
        w.session,
        kind=f"agent.{AGENT}",
        idempotency_key=f"pr-{len(inp)}-{id(adapters)}",
        payload={"mode": "dry_run", "input": inp},
        campaign_id=w.campaign.id,
        clock=w.clock,
    )
    jctx = JobContext(
        session=w.session, clock=w.clock, settings=Settings(_env_file=None, paralax_env="test"), worker_id="t"
    )
    return handle(jctx, job)


def _metrics(out: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        f["metric"] + ("/" + f["extra"]["theme"] if f["extra"].get("theme") else ""): f
        for f in out["findings"]
    }


def test_dry_run_job_reviews_and_website(session, clock, restore_handler) -> None:
    w = build_world(session, clock)
    res = _run_job(w, {"campaign_company_id": w.ccs[0].id}, w.adapters())
    assert res["mode"] == "dry_run"
    out = res["output"]
    m = _metrics(out)
    assert m["google_rating"]["kind"] == "public_fact"
    assert m["owner_response_rate"]["value"] == 52 and m["owner_response_rate"]["n"] == 25  # 13 of 25
    assert m["whatsapp_click_to_chat"]["value"] == "present"
    assert m["live_chat_widget"]["value"] == "absent"
    assert m["live_chat_widget"]["extra"]["pages_checked"] == ["/", "/contact"]
    for f in out["findings"]:
        assert f["kind"] in ("measured", "public_fact", "estimate")
        assert f["method"] and f["metric_key"] and f["source_url"] and f["observed_at"].endswith("+00:00")
        assert f["evidence"] and all(e["sha256"] for e in f["evidence"])
        assert not wording_problems(f["text"]), f["text"]
    # booking_flow_test is not an approved default and was never used here: a Gate 4 proposal, not run
    assert "booking_flow_test" not in out["methods"]["run"]
    assert [p["method"] for p in out["methods"]["proposed"]] == ["booking_flow_test"]
    assert not any(f["method"] == "booking_flow_test" for f in out["findings"])
    props = res["would_apply"]["proposed_decisions"]
    assert (
        props[0]["default_key"] == "methods.enabled.booking_flow_test"
        and props[0]["scope_type"] == "campaign"
    )
    assert out["completeness"]["complete"] is True
    assert "review_integrity" in out["internal"]  # internal only, never a finding
    assert not any(f["metric"] == "review_integrity" for f in out["findings"])


def test_review_scraping_switch_off_falls_back(session, clock, restore_handler) -> None:
    w = build_world(session, clock, review_scraping=False)
    base = w.adapters()

    def resolver(cap: str) -> Any:
        if cap == "reviews":  # the real registry: refuses the scraper when the owner switch is off
            return get_adapter("reviews", "apify", campaign_id=w.campaign.id, session=session)
        return base[cap]

    res = _run_job(w, {"campaign_company_id": w.ccs[0].id}, AdapterLookup(resolver=resolver))
    out = res["output"]
    assert any(n.startswith("insufficient reviews; scraping off") for n in out["notes"])
    assert "review_scraping" in out["adapter_errors"]["reviews"]
    m = _metrics(out)
    assert "owner_response_rate" not in m  # no reviews: no rate, nothing imputed
    assert m["google_rating"]["kind"] == "public_fact"  # the official data still stands
    assert m["whatsapp_click_to_chat"]["value"] == "present"


def test_unapproved_new_method_is_proposed_not_run_then_runs_once_approved(session, clock) -> None:
    w = build_world(session, clock)
    agent = ProxyResearcher()
    out = agent.run(
        w.ctx(AGENT),
        {"campaign_company_id": w.ccs[0].id, "methods": ["booking_flow_check", "phone_mystery_call"]},
    )
    assert out.output["methods"]["run"] == []
    keys = {p.default_key for p in out.proposed_decisions}
    assert keys == {"methods.enabled.booking_flow_test", "methods.enabled.phone_mystery_call"}
    job = queue.enqueue(
        session, kind=f"agent.{AGENT}", idempotency_key="g4", campaign_id=w.campaign.id, clock=clock
    )
    applied = apply_result(session, out, agent=AGENT, job=job, clock=clock)
    assert len(applied["decisions"]["pending"]) == 2
    # a second run does not propose the same thing again while it is pending
    again = agent.run(w.ctx(AGENT), {"campaign_company_id": w.ccs[0].id, "methods": ["booking_flow_check"]})
    assert again.proposed_decisions == [] and "pending" in again.output["methods"]["skipped"][0]["reason"]
    d = session.scalars(
        select(Decision).where(Decision.default_key == "methods.enabled.booking_flow_test")
    ).one()
    d.status = "approved"
    session.flush()
    ok = agent.run(w.ctx(AGENT), {"campaign_company_id": w.ccs[0].id, "methods": ["booking_flow_check"]})
    assert ok.output["methods"]["run"] == ["booking_flow_test"]
    (f,) = ok.output["findings"]
    assert f["metric"] == "booking_next_available_days" and f["value"] == 3  # Mon 9 Nov -> Thu 12 Nov
    assert "submit" in f["extra"]["stopped_before"]


def test_refused_methods_and_instructions(session, clock) -> None:
    w = build_world(session, clock)
    out = ProxyResearcher().run(
        w.ctx(AGENT),
        {
            "campaign_company_id": w.ccs[0].id,
            "methods": ["call_recording", "website_check"],
            "instruction": "Pretend to be Dr. Layla Haddad's assistant",
        },
    )
    assert out.output["methods"]["refused"][0]["rule"] == "PR-031"
    assert out.output["refusals"][0]["rule"] == "PR-029"
    assert out.proposed_decisions == []


def test_persist_is_idempotent_and_stores_evidence(session, clock, tmp_path) -> None:
    w = build_world(session, clock)
    store = BlobStore(tmp_path / "blobs")
    result = ProxyResearcher().run(w.ctx(AGENT), {"campaign_company_id": w.ccs[0].id})
    first = persist(session, result, campaign_id=w.campaign.id, clock=clock, blobs=store)
    assert first["created"] == len(result.output["findings"]) > 5
    rows = session.scalars(select(Finding).where(Finding.campaign_id == w.campaign.id)).all()
    assert all(r.captured_by == AGENT and r.observed_at.tzinfo is not None for r in rows)
    evs = session.scalars(select(Evidence)).all()
    assert evs and all(store.verify(e.blob_key) for e in evs if e.blob_key)
    assert {e.type for e in evs} >= {"review", "url_snapshot"}
    second = persist(session, result, campaign_id=w.campaign.id, clock=clock, blobs=store)
    assert second["created"] == 0 and second["existing"] == first["created"] and second["evidence_ids"] == []
    assert len(session.scalars(select(Finding)).all()) == len(rows)
    # a re-run on the same day finds the same fingerprints
    rerun = ProxyResearcher().run(w.ctx(AGENT), {"campaign_company_id": w.ccs[0].id})
    assert persist(session, rerun, campaign_id=w.campaign.id, clock=clock, blobs=store)["created"] == 0


def test_handover_check_and_kpi_on_the_database(session, clock, tmp_path) -> None:
    w = build_world(session, clock, n=3)
    store = BlobStore(tmp_path / "blobs")
    for cc in w.ccs[:2]:
        r = ProxyResearcher().run(w.ctx(AGENT), {"campaign_company_id": cc.id})
        persist(session, r, campaign_id=w.campaign.id, clock=clock, blobs=store)
    res = acceptance.record_handover(session, w.campaign.id, clock=clock)
    assert res["handover_allowed"] is False and res["incomplete"] == {w.ccs[2].id: "no_finding"}
    assert session.scalars(select(HandoverCheck)).one().passed is False
    k = kpis.p12_findings_before_outreach(session, w.campaign.id)
    assert (k["numerator"], k["denominator"]) == (2, 3)
    # a company contacted BEFORE its research does not count
    person = Person(company_id=w.companies[0].id, is_company_contact=True)
    session.add(person)
    session.flush()
    lead = Lead(campaign_id=w.campaign.id, person_id=person.id, campaign_company_id=w.ccs[0].id)
    session.add(lead)
    session.flush()
    session.add(
        Message(
            lead_id=lead.id,
            channel="email",
            direction="out",
            status="sent",
            sent_at=clock.now().replace(year=2025),
        )
    )
    session.flush()
    assert kpis.p12_findings_before_outreach(session, w.campaign.id)["numerator"] == 1
    snap = kpis.record_snapshot(session, w.campaign.id, clock=clock)
    assert snap.denominator == 3
