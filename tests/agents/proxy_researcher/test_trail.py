"""Agent trail: the Proxy Researcher records why it read each page (the approved research plan, or the moment
rules), why it skipped a method, and what each fact was for (owner, 29 Nov 2026)."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from paralax.agents.knowledge import KnowledgeBase, register_version
from paralax.agents.proxy_researcher.agent import ProxyResearcher
from paralax.agents.proxy_researcher.persist import persist
from paralax.db.models import ResearchPlan, TrailOutput, TrailStep
from paralax.services import trail
from paralax.services.trail import TrailAdapters, TrailRecorder
from tests.agents.proxy_researcher.world import build_world

AGENT = "proxy_researcher"


def _run(w, inp, tmp_path):  # type: ignore[no-untyped-def]
    pv = register_version(w.session, KnowledgeBase.load(AGENT), w.clock)
    ctx = w.ctx(AGENT)
    rec = TrailRecorder(
        agent=AGENT,
        clock=w.clock,
        campaign_id=w.campaign.id,
        job_id="job-pr",
        company_id=w.ccs[0].company_id,
        playbook_version_id=pv.id,
        defaults=ctx.defaults,
    )
    ctx.adapters = TrailAdapters(ctx.adapters, rec)
    ctx.trail = rec
    out = ProxyResearcher().run(ctx, {"campaign_company_id": w.ccs[0].id, **inp})
    from paralax.storage.blobs import BlobStore

    stored = persist(w.session, out, campaign_id=w.campaign.id, clock=w.clock, blobs=BlobStore(tmp_path))
    trail.write(w.session, rec, ref_map=stored["by_ref"])
    steps = w.session.scalars(select(TrailStep).order_by(TrailStep.seq)).all()
    outputs = w.session.scalars(select(TrailOutput)).all()
    return out, steps, outputs


def test_without_a_plan_reads_carry_the_moment_rules(session, clock, tmp_path) -> None:
    w = build_world(session, clock)
    out, steps, outputs = _run(w, {}, tmp_path)
    reads = [s for s in steps if s.kind in ("read", "lookup", "search")]
    assert reads, "the agent read something"
    for s in reads:
        assert {c["ref"] for c in s.causes} >= {"PR-001", "PR-003"}
    assert outputs and all(o.output_type == "finding" and o.output_id for o in outputs)
    assert all(o.intent == out.output["moment"]["sentence"] for o in outputs)


def test_with_an_approved_plan_reads_carry_the_plan_entry(session, clock, tmp_path) -> None:
    w = build_world(session, clock)
    plan = ResearchPlan(
        campaign_id=w.campaign.id,
        status="approved",
        methods=["google_reviews", "website_check"],
        plan={
            "methods": [
                {"method": "google_reviews", "reason": "guest reviews mention reply speed"},
                {"method": "website_check", "reason": "see how an enquiry can start"},
            ]
        },
        decided_at=clock.now() - timedelta(hours=1),
    )
    session.add(plan)
    session.flush()
    _, steps, outputs = _run(w, {"research_plan_id": plan.id}, tmp_path)
    reads = [s for s in steps if s.kind in ("read", "lookup", "search")]
    assert reads and all(any(c["type"] == "plan_entry" for c in s.causes) for s in reads)
    refs = {c["ref"] for s in reads for c in s.causes}
    assert refs <= {f"{plan.id}:google_reviews", f"{plan.id}:website_check"}
    assert any(b["type"] == "plan_entry" for o in outputs for b in o.based_on)


def test_skipped_methods_say_why(session, clock, tmp_path) -> None:
    w = build_world(session, clock)
    _, steps, _ = _run(w, {"methods": ["booking_flow_check", "phone_mystery_call"]}, tmp_path)
    skips = [s for s in steps if s.kind == "skip"]
    assert skips and all(s.causes for s in skips)
    assert any(c["ref"] == "PR-045" for s in skips for c in s.causes)
