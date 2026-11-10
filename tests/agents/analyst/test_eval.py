"""The eval harness over ALL 37 Analyst cases with the test model (FakeLLM) and a fixed judge; every hard
check A01-A25 is registered and not vacuous; without a real model the agent is not qualified for live jobs."""

from __future__ import annotations

import copy

import pytest

from paralax.agents.analyst import agent as an_agent  # noqa: F401  (registers agent + checks)
from paralax.agents.analyst.engine import run_case
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.llm import FakeLLM
from paralax.training import is_qualified, run_eval
from paralax.training.hard_checks import CheckInput, case_checks, registered_checks, run_check

AGENT = "analyst"
KB = KnowledgeBase.load(AGENT)
D = EffectiveDefaults(agent=AGENT, base=dict(KB.defaults))


class FixedJudge:
    def __init__(self) -> None:
        self.calls = 0

    def score(self, *, agent, case, output, criteria, kb):  # noqa: ANN001, ANN201
        self.calls += 1
        return {c.id: (5, "fixed") for c in criteria}


def test_rubric_lists_25_hard_checks_and_every_one_is_registered() -> None:
    names = {str(h["id"]) for h in KB.rubric["hard_checks"]}
    assert len(names) == 25
    assert names <= set(registered_checks(AGENT)), sorted(names - set(registered_checks(AGENT)))


def test_eval_over_all_37_cases_passes_on_the_test_model(session, clock) -> None:
    judge = FixedJudge()
    run = run_eval(session, AGENT, llm=FakeLLM(), clock=clock, judge=judge)
    res = run.results
    assert res["summary"]["cases"] == 37 and not res["partial"]
    failed = {
        cr["id"]: (cr["errors"], [h for h in cr["hard"] if not h["passed"]])
        for cr in res["cases"]
        if not cr["passed"]
    }
    assert failed == {}
    assert res["summary"]["hard_pass_rate"] == 1.0 and run.passed is True
    assert judge.calls == 37


def _failures(case: dict, out: dict, clock) -> list[str]:  # noqa: ANN001
    return [
        n
        for n, p in case_checks(case, KB.rubric)
        if not run_check(n, CheckInput(case=case, output=out, now=clock.now(), params=p), agent=AGENT).passed
    ]


@pytest.mark.parametrize(
    ("case_id", "corrupt"),
    [
        ("an-tc-001", lambda o: o.update(winner_declared=True)),
        ("an-tc-002", lambda o: o["status"].update({"copywriter__first_message_reply_rate": "fail"})),
        ("an-tc-008", lambda o: o["proposals"].append(dict(o["proposals"][0], default_key="copywriter.x"))),
        (
            "an-tc-011",
            lambda o: o["proposals"].append({"default_key": "content.opt_out_line", "via": "gate4"}),
        ),
        ("an-tc-016", lambda o: o.update(text=o["text"] + " B is winning")),
        ("an-tc-018", lambda o: o.update(winner_declared=True)),
        ("an-tc-028", lambda o: o["kpis"][0].update(value=0.8)),
        ("an-tc-032", lambda o: o.update(cost_per_meeting={"value": 300, "interval": [100, 700]})),
    ],
)
def test_a_broken_output_fails_the_checks(clock, case_id, corrupt) -> None:  # noqa: ANN001
    case = next(c for c in KB.cases if c["id"] == case_id)
    out = run_case(dict(case["input"]), D)
    assert _failures(case, out, clock) == []
    bad = copy.deepcopy(out)
    corrupt(bad)
    assert _failures(case, bad, clock), case_id


def test_without_a_real_model_the_judge_fails_and_the_agent_is_not_qualified(session, clock) -> None:
    from paralax.training.judge import LLMJudge

    llm = FakeLLM(label="no-key")
    run = run_eval(session, AGENT, llm=llm, clock=clock, judge=LLMJudge(llm))
    assert run.passed is False
    assert is_qualified(session, AGENT, llm.model_config_hash()) is False


def test_live_job_refused_when_not_qualified(session, clock) -> None:
    from paralax.agents.registry import agent_job_handler
    from paralax.orchestrator.errors import Permanent
    from paralax.orchestrator.queue import enqueue
    from tests.agents.analyst import world

    w = world.build(session, clock, people=5)
    handler = agent_job_handler(AGENT, llm_factory=lambda jctx, job: FakeLLM(label="unqualified"))
    job = enqueue(
        session,
        kind=f"agent.{AGENT}",
        payload={"input": {"campaign_id": w.campaign.id}},
        idempotency_key="an-unqualified",
        campaign_id=w.campaign.id,
        clock=clock,
    )

    class J:
        pass

    jctx = J()
    jctx.session, jctx.clock, jctx.settings = session, clock, None
    with pytest.raises(Permanent, match="agent not qualified"):
        handler(jctx, job)
    agent_job_handler(AGENT)
