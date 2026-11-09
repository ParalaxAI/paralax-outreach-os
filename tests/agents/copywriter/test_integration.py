"""Through the generic job handler: ``agent.copywriter`` in dry_run (no qualification needed,
nothing applied),
and live blocked until the agent is qualified."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from paralax.agents.registry import agent_job_handler, list_agents
from paralax.core.config import Settings
from paralax.db.models import DecisionLog, Job, Message
from paralax.llm import FakeLLM
from paralax.orchestrator import queue
from paralax.orchestrator.worker import Worker
from tests.agents.copywriter.helpers import acme_draft, acme_input, add_peer_finding
from tests.guardrails.builders import build_world


@pytest.fixture
def handler_with_fake_llm():
    holder: dict = {}
    agent_job_handler("copywriter", llm_factory=lambda jctx, job: holder["llm"])
    yield holder
    agent_job_handler("copywriter")  # restore the default factories


def _run_job(factory, clock, key: str, payload: dict, lead_id: str, campaign_id: str) -> Job:
    with factory() as s:
        job = queue.enqueue(
            s,
            kind="agent.copywriter",
            idempotency_key=key,
            payload=payload,
            lead_id=lead_id,
            campaign_id=campaign_id,
            clock=clock,
        )
        s.commit()
        job_id = job.id
    worker = Worker(
        factory,
        worker_id="w-cw",
        clock=clock,
        settings=Settings(_env_file=None, paralax_env="test", worker_poll_seconds=0.01),
    )
    assert worker.run_once()
    with factory() as s:
        return s.get_one(Job, job_id)


def test_dry_run_job_writes_nothing_and_live_needs_qualification(
    factory, clock, handler_with_fake_llm
) -> None:
    assert "copywriter" in list_agents()
    with factory() as s:
        w = build_world(s, clock)
        add_peer_finding(w)
        s.commit()
        ids = (w.lead.id, w.campaign.id, w.finding.id)
        inp = acme_input(w)
        before = len(s.scalars(select(Message)).all())
    handler_with_fake_llm["llm"] = FakeLLM({"*": acme_draft(ids[2])})

    job = _run_job(factory, clock, "cw-dry-1", {"mode": "dry_run", "input": inp}, ids[0], ids[1])
    assert job.status == "succeeded", job.last_error
    assert job.result["mode"] == "dry_run"
    out = job.result["output"]
    assert out["decision"] == "write" and out["message"]["body"].endswith("Reply STOP to opt out.")
    assert job.result["would_apply"]["logged_decisions"] == 1
    with factory() as s:
        assert s.scalars(select(DecisionLog)).all() == []  # a dry run applies nothing
        assert len(s.scalars(select(Message)).all()) == before

    live = _run_job(factory, clock, "cw-live-1", {"input": inp}, ids[0], ids[1])
    assert live.status == "failed" and "agent not qualified" in (live.last_error or "")
