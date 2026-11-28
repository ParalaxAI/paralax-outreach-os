"""Agent trail, tasks 3-4: every live agent job records what it did and why; dry runs record nothing; a failed
attempt still shows its steps; a trail error never fails the work (owner, 29 Nov 2026)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import BaseModel
from sqlalchemy import select

from paralax.agents.base import AgentResult
from paralax.agents.registry import agent_job_handler, register_agent, unregister_agent
from paralax.core.config import Settings
from paralax.db.models import Event, Job, OwnerNote, TrailOutput, TrailStep
from paralax.llm import FakeLLM
from paralax.orchestrator import queue
from paralax.orchestrator.worker import Worker
from paralax.services import trail

AGENT = "trail_t"


class Verdict(BaseModel):
    label: str
    how_judged: str = ""


class _Web:
    def __init__(self) -> None:
        self.calls = 0

    def fetch(self, url: str) -> str:
        self.calls += 1
        if "boom" in url:
            raise RuntimeError("site down")
        return "<html/>"


class TrailAgent:
    name = AGENT
    version = "test"

    def run(self, ctx, inp):  # type: ignore[no-untyped-def]
        web = ctx.adapters["web_fetch"]
        with ctx.trail.because(trail.rule("TS-001"), trail.rule("TS-404")):
            web.fetch("https://example.ae/")
        web.fetch("https://example.ae/about")  # no cause: "No reason recorded"
        ctx.llm.complete_json("qualifier.classify_offer", system="s", user="u", schema=Verdict)
        if inp.get("fail"):
            web.fetch("https://boom.example/")
        ctx.trail.skip("https://tripadvisor.com/x", trail.condition("job.already_done"))
        ctx.trail.output("score", "out-1", intent="judge size", based_on=[("step", "1")])
        return AgentResult(output={"ok": True})


@pytest.fixture
def kb_root(tmp_path: Path) -> Path:
    folder = tmp_path / AGENT
    (folder / "playbook").mkdir(parents=True)
    (folder / "playbook" / "PLAYBOOK.md").write_text(
        "### TS-001 · Read the home page first\n- Rule: Read it.\n- Default or locked: default\n",
        encoding="utf-8",
    )
    (folder / "playbook" / "CHANGELOG.md").write_text("## v1.0 · 8 Nov 2026\n", encoding="utf-8")
    (folder / "defaults.yaml").write_text("x: 1\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def web(kb_root, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr("paralax.training.is_qualified", lambda *a, **k: True)
    register_agent(AGENT)(TrailAgent)
    w = _Web()
    llm = FakeLLM({"qualifier.classify_offer": {"label": "fit", "how_judged": "the site lists 40 cars"}})
    agent_job_handler(
        AGENT,
        llm_factory=lambda jctx, job: llm,
        adapters_factory=lambda jctx, job: {"web_fetch": w},
        kb_root=kb_root,
    )
    yield w
    unregister_agent(AGENT)


def _run(factory, clock, key: str, payload: dict) -> Job:  # type: ignore[no-untyped-def]
    with factory() as s:
        job = queue.enqueue(s, kind=f"agent.{AGENT}", idempotency_key=key, payload=payload, clock=clock)
        s.commit()
        job_id = job.id
    w = Worker(
        factory,
        worker_id="w",
        clock=clock,
        settings=Settings(_env_file=None, paralax_env="test", worker_poll_seconds=0.01),
    )
    assert w.run_once()
    with factory() as s:
        return s.get_one(Job, job_id)


def _steps(factory, job_id):  # type: ignore[no-untyped-def]
    with factory() as s:
        return s.scalars(select(TrailStep).where(TrailStep.job_id == job_id).order_by(TrailStep.seq)).all()


def test_live_job_records_steps_causes_ai_reason_and_output(factory, clock, web) -> None:
    with factory() as s:
        n = OwnerNote(agent=AGENT, text="don't use TripAdvisor")
        s.add(n)
        s.flush()
        n.created_at = clock.now().replace(year=2026, month=11, day=1)
        s.commit()
        note_id = n.id
    job = _run(factory, clock, "ok", {"input": {}})
    assert job.status == "succeeded", job.last_error
    steps = _steps(factory, job.id)
    assert [(st.kind, st.target) for st in steps] == [
        ("read", "https://example.ae/"),
        ("read", "https://example.ae/about"),
        ("ai", "classify offer"),
        ("skip", "https://tripadvisor.com/x"),
    ]
    assert [c["ref"] for c in steps[0].causes] == ["TS-001"]  # the made-up TS-404 was dropped
    assert steps[1].causes == []
    assert steps[2].causes == [{"type": "ai_reason", "ref": "", "quote": "the site lists 40 cars"}]
    assert steps[2].notes_given == [note_id]
    assert steps[3].outcome == "skipped" and steps[3].causes[0]["ref"] == "job.already_done"
    with factory() as s:
        (out,) = s.scalars(select(TrailOutput).where(TrailOutput.job_id == job.id)).all()
        assert (out.output_type, out.output_id, out.intent) == ("score", "out-1", "judge size")
        bad = s.scalars(select(Event).where(Event.type == "trail.invalid_cause")).all()
        assert [e.payload["ref"] for e in bad] == ["TS-404"]


def test_dry_run_records_nothing(factory, clock, web) -> None:
    job = _run(factory, clock, "dry", {"mode": "dry_run", "input": {}})
    assert job.status == "succeeded"
    assert _steps(factory, job.id) == []


def test_failed_attempt_keeps_its_steps(factory, clock, web) -> None:
    job = _run(factory, clock, "fail", {"input": {"fail": True}})
    assert job.status in ("queued", "failed", "dead")
    steps = _steps(factory, job.id)
    assert [st.target for st in steps][-1] == "https://boom.example/"
    assert steps[-1].outcome == "failed" and steps[-1].detail == "RuntimeError"
    assert all(st.attempt == 1 for st in steps)
    with factory() as s:
        assert s.scalars(select(TrailOutput)).all() == []  # a failed attempt produced nothing kept


def test_trail_error_never_fails_the_job(factory, clock, web, monkeypatch) -> None:
    def broken(*a, **k):  # type: ignore[no-untyped-def]
        raise ValueError("disk full")

    monkeypatch.setattr(trail, "_write_rows", broken)
    job = _run(factory, clock, "broken", {"input": {}})
    assert job.status == "succeeded"
    with factory() as s:
        assert s.scalars(select(Event).where(Event.type == "trail.write_failed")).one()
