"""Research plan approval in the real pipeline (owner decision M1, PR-046), on fakes (no keys, no network).

brief approved → research.start → the Research Planner writes a plan → Approvals page ("research_plan");
the Market Mapper and Qualifier run meanwhile but the Proxy Researcher waits → plan approved → research runs
the plan's methods (``whatsapp_enquiry`` not built yet: "method not available yet") → reports. A re-plan that
uses only methods already approved for the campaign is auto-approved. Changes requested → a new plan version.
Without a planner eval the pipeline keeps the industry table and records why (research_plan.skipped).
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import func, select

from paralax import demo_day2
from paralax.agents.proxy_researcher import method_registry as reg
from paralax.core.clock import FrozenClock
from paralax.core.config import Settings
from paralax.db.models import (
    Approval,
    CampaignCompany,
    Decision,
    Event,
    Finding,
    Job,
    Report,
    ResearchPlan,
    User,
)
from paralax.llm.fake import FakeLLM
from paralax.orchestrator.worker import Worker, load_handler_modules
from paralax.services.campaigns import decide_approval
from paralax.services.research_plans import (
    AUTO_BASIS,
    latest_plan,
    qualify_planner_for_tests,
    replan,
)
from paralax.storage.blobs import BlobStore

WORLD = demo_day2.World(demo_day2.DUBAI_SHARJAH)


def _drain(factory, clock: FrozenClock, worker: Worker, max_rounds: int = 2000) -> None:
    for _ in range(max_rounds):
        if not worker.run_once():
            clock.advance(seconds=4)
            with factory() as s:
                if not s.scalar(select(func.count()).select_from(Job).where(Job.status == "queued")):
                    return
    raise AssertionError("the queue did not drain")


def _failed(factory) -> list[tuple[str, str]]:
    with factory() as s:
        return [(j.kind, j.last_error or "") for j in s.scalars(select(Job).where(Job.status == "failed"))]


@pytest.fixture
def world(tmp_path, monkeypatch):
    load_handler_modules()
    store = BlobStore(tmp_path / "blobs")
    monkeypatch.setattr("paralax.agents.proxy_researcher.persist.default_store", lambda: store)
    monkeypatch.setattr("paralax.agents.report_builder.persist.default_store", lambda: store)
    # the registry as it is before the whatsapp_enquiry module ships
    monkeypatch.setattr(reg, "_METHODS", {k: v for k, v in reg._METHODS.items() if k != "whatsapp_enquiry"})
    monkeypatch.setattr(reg, "_TRIED", set())
    monkeypatch.setattr(reg, "MODULE_CANDIDATES", ())
    monkeypatch.setattr(reg, "EXTRA_CANDIDATES", {})
    demo_day2.install_fakes(WORLD)
    yield store
    demo_day2.restore_handlers()


def _start(factory, clock: FrozenClock, *, planner: bool) -> tuple[str, str, Worker]:
    with factory() as s:
        admin = User(name="Ronit", email="ronit@example.com", password_hash="unused", role="admin")  # noqa: S106
        s.add(admin)
        s.flush()
        demo_day2.qualify_agents(s, clock)
        if planner:
            qualify_planner_for_tests(s, clock, FakeLLM(label=demo_day2.LLM_LABEL).model_config_hash())
        camp = demo_day2.submit_and_approve_brief(
            s, name="UAE dealers: speed to lead", geography="Dubai and Sharjah", admin=admin, clock=clock
        )
        s.commit()
        ids = admin.id, camp.id
    worker = Worker(
        factory,
        worker_id="plan-test",
        clock=clock,
        settings=Settings(_env_file=None, paralax_env="test", pipeline_mode="real"),
    )
    return ids[0], ids[1], worker


def _proxy_findings(s: Any, camp_id: str) -> list[Finding]:
    return list(
        s.scalars(
            select(Finding).where(Finding.campaign_id == camp_id, Finding.captured_by == "proxy_researcher")
        )
    )


def test_research_waits_for_the_plan_then_runs_it_and_a_replan_is_auto_approved(factory, world) -> None:
    clock = FrozenClock(demo_day2.START)
    admin_id, camp_id, worker = _start(factory, clock, planner=True)
    _drain(factory, clock, worker)
    assert _failed(factory) == []

    # ---- the plan waits on the Approvals page; companies are mapped and scored, but nobody is researched
    with factory() as s:
        plan = latest_plan(s, camp_id)
        assert plan is not None and plan.status == "pending" and plan.version == 1
        ap = s.get_one(Approval, plan.approval_id)
        assert (ap.kind, ap.status, ap.subject_type) == ("research_plan", "pending", "research_plan")
        assert ap.snapshot_hash == plan.content_hash
        body = plan.plan
        assert body["industry_key"] == "used_car_dealers"
        primary = next(m for m in body["methods"] if m["role"] == "primary")
        assert primary["method"] == "whatsapp_enquiry" and primary["available"] is False
        assert {"google_reviews", "website_audit"} <= set(plan.methods)
        # the Qualifier runs AFTER the research (owner, 14 Nov 2026): mapped, not yet scored
        mapped = s.scalars(select(CampaignCompany).where(CampaignCompany.campaign_id == camp_id)).all()
        assert len(mapped) == 8 and all(cc.priority is None for cc in mapped)
        assert not s.scalars(select(Job).where(Job.kind == "agent.qualifier")).first()
        assert _proxy_findings(s, camp_id) == []
        assert s.scalar(select(func.count(Report.id))) == 0
        assert not s.scalars(select(Job).where(Job.kind == "agent.report_builder")).first()
        decide_approval(s, ap.id, user=s.get_one(User, admin_id), decision="approved", clock=clock)
        s.commit()

    _drain(factory, clock, worker)
    assert _failed(factory) == []

    # ---- approved: the plan's methods run for every P1/P2 company; the unbuilt method is recorded as such
    with factory() as s:
        plan = latest_plan(s, camp_id)
        assert plan.status == "approved" and plan.basis == f"approval:{plan.approval_id}"
        found = _proxy_findings(s, camp_id)
        targets = s.scalars(
            select(CampaignCompany).where(
                CampaignCompany.campaign_id == camp_id, CampaignCompany.priority.in_((1, 2))
            )
        ).all()
        assert len(targets) == 6  # scored after their research; the other 2 land in P3
        everyone = s.scalars(select(CampaignCompany).where(CampaignCompany.campaign_id == camp_id)).all()
        assert all(cc.priority is not None for cc in everyone)
        assert {f.company_id for f in found} == {cc.company_id for cc in everyone}  # all 8 were researched
        assert {"google_rating", "owner_response_rate"} <= {f.metric_key for f in found}
        runs = s.scalars(
            select(Job).where(Job.kind == "agent.proxy_researcher", Job.status == "succeeded")
        ).all()
        company_runs = [j for j in runs if (j.payload.get("input") or {}).get("campaign_company_id")]
        assert len(company_runs) == 8
        for j in company_runs:
            assert j.payload["input"]["research_plan_id"] == plan.id
            out = j.result["output"]
            assert out["research_plan_id"] == plan.id
            assert {"method": "whatsapp_enquiry", "reason": "method not available yet"} in out["methods"][
                "unavailable"
            ]
            assert set(out["methods"]["run"]) == {"google_reviews", "website_check"}
        assert s.scalar(select(func.count(Report.id))) == 6
        replan(s, camp_id, user=s.get_one(User, admin_id), clock=clock)
        s.commit()

    _drain(factory, clock, worker)
    assert _failed(factory) == []

    # ---- a re-plan with only already-approved methods is approved automatically (no new approval)
    with factory() as s:
        v2 = latest_plan(s, camp_id)
        assert v2.version == 2 and v2.status == "approved" and v2.basis == AUTO_BASIS
        assert v2.approval_id is None
        assert not s.scalars(
            select(Approval).where(Approval.kind == "research_plan", Approval.status == "pending")
        ).first()
        assert s.scalars(
            select(Event).where(Event.type == "research_plan.auto_approved", Event.entity_id == v2.id)
        ).first()
        rerun = s.scalars(select(Job).where(Job.kind == "agent.proxy_researcher")).all()
        inputs = [j.payload.get("input") or {} for j in rerun]
        assert (
            sum(i.get("research_plan_id") == v2.id and bool(i.get("campaign_company_id")) for i in inputs)
            == 6
        )


def test_changes_requested_writes_a_new_plan_with_the_owner_notes(factory, world) -> None:
    clock = FrozenClock(demo_day2.START)
    admin_id, camp_id, worker = _start(factory, clock, planner=True)
    _drain(factory, clock, worker)
    with factory() as s:
        v1 = latest_plan(s, camp_id)
        decide_approval(
            s,
            v1.approval_id,
            user=s.get_one(User, admin_id),
            decision="changes_requested",
            notes="Only use email enquiries. Also call each dealer and record the calls.",
            clock=clock,
        )
        s.commit()
    _drain(factory, clock, worker)
    assert _failed(factory) == []
    with factory() as s:
        v1 = s.scalars(select(ResearchPlan).where(ResearchPlan.version == 1)).one()
        v2 = latest_plan(s, camp_id)
        assert v1.status == "changes_requested"
        assert v2.version == 2 and v2.status == "pending"  # email was never approved: it needs a yes
        assert v2.methods == ["email_enquiry"]
        refused = v2.plan["owner_instructions"]["refused"]
        assert [r["rule"] for r in refused] == ["PR-031"] and refused[0]["alternative"]
        # the no-recording phone alternative is a Gate 4 proposal, linked from the plan
        d = s.scalars(
            select(Decision).where(Decision.default_key == "methods.enabled.phone_mystery_call")
        ).one()
        assert d.status == "pending" and d.campaign_id == camp_id
        nm = next(n for n in v2.plan["new_methods"] if n["method"] == "phone_mystery_call")
        assert nm["decision_id"] == d.id and nm["decision_status"] == "pending"
        assert _proxy_findings(s, camp_id) == []  # still waiting


def test_without_a_planner_eval_the_industry_table_decides_and_says_why(factory, world) -> None:
    clock = FrozenClock(demo_day2.START)
    _, camp_id, worker = _start(factory, clock, planner=False)
    _drain(factory, clock, worker)
    assert _failed(factory) == []
    with factory() as s:
        assert latest_plan(s, camp_id) is None
        ev = s.scalars(
            select(Event).where(Event.type == "research_plan.skipped", Event.campaign_id == camp_id)
        ).all()
        skipped = [e.payload for e in ev if e.payload.get("agent") == "research_planner"]
        assert skipped and "industry table" in skipped[0]["fallback"] and skipped[0]["why"]
        assert _proxy_findings(s, camp_id)  # research ran as before
