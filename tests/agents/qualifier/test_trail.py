"""Agent trail: the Qualifier records which source each page read served, the AI's own reasons, and what the
score was based on (owner, 29 Nov 2026)."""

from __future__ import annotations

from sqlalchemy import select

from paralax.agents.qualifier import agent as ql_agent  # noqa: F401  (registers the agent)
from paralax.agents.registry import agent_job_handler
from paralax.core.config import Settings
from paralax.db.models import TrailOutput, TrailStep
from paralax.orchestrator import queue
from paralax.orchestrator.handlers import JobContext
from tests.agents.qualifier import world


def test_live_run_records_why(session, clock, monkeypatch) -> None:
    monkeypatch.setattr("paralax.training.is_qualified", lambda *a, **k: True)
    handle = agent_job_handler(
        "qualifier",
        llm_factory=lambda jctx, job: world.llm(),
        adapters_factory=lambda jctx, job: {"web_fetch": world.fetcher(clock)},
    )
    try:
        cc = world.mapped_company(session)
        job = queue.enqueue(
            session,
            kind="agent.qualifier",
            idempotency_key=f"ql-trail:{cc.id}",
            payload={"input": {"campaign_company_id": cc.id}},
            campaign_id=cc.campaign_id,
            company_id=cc.company_id,
            clock=clock,
        )
        jctx = JobContext(
            session=session, clock=clock, settings=Settings(_env_file=None, paralax_env="test"), worker_id="w"
        )
        handle(jctx, job)
    finally:
        agent_job_handler("qualifier")
    steps = session.scalars(select(TrailStep).where(TrailStep.job_id == job.id).order_by(TrailStep.seq)).all()
    reads = [s for s in steps if s.kind == "read"]
    assert reads and all({"QL-009", "ql.source"} <= {c["ref"] for c in s.causes} for s in reads), [
        (s.target, s.causes) for s in reads
    ]
    ais = [s for s in steps if s.kind == "ai"]
    assert ais  # every AI judgement is a step; its own reason only when it gave one
    for s in ais:
        assert all(c["type"] == "ai_reason" and c["quote"] for c in s.causes if c["type"] == "ai_reason")
    (out,) = session.scalars(select(TrailOutput).where(TrailOutput.job_id == job.id)).all()
    assert out.output_type == "score" and out.output_id == cc.id
    assert {b["ref"] for b in out.based_on} == {"QL-004", "QL-022", "QL-023", "QL-039"}
