"""Agent trail: the Market Mapper records why it searched (the query setting or approved decision, the tiling
rules), why each listing was rejected (its rule, with the listing's public name), and why it read each
company's website (owner, 29 Nov 2026)."""

from __future__ import annotations

from sqlalchemy import select

from paralax.agents.market_mapper import agent as mm_agent  # noqa: F401  (registers the agent)
from paralax.agents.registry import agent_job_handler
from paralax.core.config import Settings
from paralax.db.models import TrailOutput, TrailStep
from paralax.orchestrator import (
    pipeline,  # noqa: F401  (registers the after-run hook that persists)
    queue,
)
from paralax.orchestrator.handlers import JobContext
from tests.agents.market_mapper import world


def test_live_run_records_why(session, clock, monkeypatch) -> None:
    monkeypatch.setattr("paralax.training.is_qualified", lambda *a, **k: True)
    handle = agent_job_handler(
        "market_mapper",
        llm_factory=lambda jctx, job: world.llm(),
        adapters_factory=lambda jctx, job: world.adapters(clock),
    )
    try:
        camp = world.campaign(session)
        job = queue.enqueue(
            session,
            kind="agent.market_mapper",
            idempotency_key=f"mm-trail:{camp.id}",
            payload={"input": {"campaign_id": camp.id}},
            campaign_id=camp.id,
            clock=clock,
        )
        jctx = JobContext(
            session=session, clock=clock, settings=Settings(_env_file=None, paralax_env="test"), worker_id="w"
        )
        handle(jctx, job)
    finally:
        agent_job_handler("market_mapper")
    steps = session.scalars(select(TrailStep).where(TrailStep.job_id == job.id).order_by(TrailStep.seq)).all()
    searches = [s for s in steps if s.kind == "search"]
    assert searches and all({"MM-012", "MM-014"} <= {c["ref"] for c in s.causes} for s in searches)
    skips = {s.label: s for s in steps if s.kind == "skip"}
    assert skips and all(s.causes and s.causes[0]["type"] == "rule" for s in skips.values())
    reads = [s for s in steps if s.kind == "read"]
    assert reads and all("MM-041" in {c["ref"] for c in s.causes} for s in reads)
    assert any("MM-029" in {c["ref"] for c in s.causes} for s in reads)  # its own website, read for contacts
    outs = session.scalars(select(TrailOutput).where(TrailOutput.job_id == job.id)).all()
    assert outs and all(o.output_type == "company" and o.output_id for o in outs)
