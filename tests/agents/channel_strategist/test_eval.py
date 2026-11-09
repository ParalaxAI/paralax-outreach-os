"""The eval harness over ALL 20 Channel Strategist cases with the test model (FakeLLM) and a fixed judge.

Also runs EVERY registered hard check on EVERY case output, and pins that without a real model the judge
cannot run, so the agent stays "not qualified" for live jobs (and ``plan_channels`` returns None).
"""

from __future__ import annotations

import pytest

from paralax.agents.channel_strategist import agent as cs_agent  # noqa: F401  (registers agent + checks)
from paralax.agents.knowledge import KnowledgeBase
from paralax.llm import FakeLLM
from paralax.training import is_qualified, run_eval
from paralax.training.hard_checks import CheckInput, case_checks, registered_checks, run_check
from paralax.training.judge import rubric_criteria

AGENT = "channel_strategist"
KB = KnowledgeBase.load(AGENT)


class FixedJudge:
    def __init__(self) -> None:
        self.calls = 0

    def score(self, *, agent, case, output, criteria, kb):  # noqa: ANN001, ANN201
        self.calls += 1
        return {c.id: (5, "fixed") for c in criteria}


def test_rubric_lists_47_hard_checks_and_every_one_is_registered() -> None:
    names = {str(h["id"]) for h in KB.rubric["hard_checks"]}
    assert len(names) == 9 + 38
    assert names <= set(registered_checks(AGENT)), sorted(names - set(registered_checks(AGENT)))


def test_every_case_selects_its_general_checks_and_all_rule_checks() -> None:
    for case in KB.cases:
        names = {n for n, _ in case_checks(case, KB.rubric)}
        assert {n for n in names if n.startswith("C")} == {
            str(h["id"]) for h in KB.rubric["hard_checks"] if str(h["id"]).startswith("C")
        }, case["id"]
        assert any(n.startswith("G") for n in names), case["id"]


def test_judge_criteria_are_read_from_the_rubric() -> None:
    ids = {c.id for c in rubric_criteria(KB.rubric)}
    assert ids == {"channel_fit", "evidence_ranking", "forecast_honesty", "test_honesty", "compliance_care"}


def test_eval_over_all_20_cases_passes_on_the_test_model(session, clock) -> None:
    judge = FixedJudge()
    run = run_eval(session, AGENT, llm=FakeLLM(), clock=clock, judge=judge)
    res = run.results
    assert res["summary"]["cases"] == 20 and not res["partial"]
    failed = {
        cr["id"]: (cr["errors"], [h for h in cr["hard"] if not h["passed"]])
        for cr in res["cases"]
        if not cr["passed"]
    }
    assert failed == {}
    assert res["summary"]["hard_pass_rate"] == 1.0 and run.passed is True
    assert res["summary"]["hard_checks"] >= 20 * 39
    assert judge.calls == 20

    names = sorted(str(h["id"]) for h in KB.rubric["hard_checks"])
    by_id = {c["id"]: c for c in KB.cases}
    for cr in res["cases"]:
        case = by_id[cr["id"]]
        for name in names:
            r = run_check(name, CheckInput(case=case, output=cr["output"], now=clock.now()), agent=AGENT)
            assert r.passed, (cr["id"], name, r.message)


@pytest.mark.parametrize("case_id", ["cs-tc-002", "cs-tc-005", "cs-tc-009", "cs-tc-018"])
def test_a_broken_output_fails_the_checks(session, clock, case_id) -> None:
    """The checks are not vacuous: corrupting the output of a passing case makes them fail."""
    from paralax.agents.base import AdapterLookup, AgentContext
    from paralax.agents.defaults import EffectiveDefaults
    from paralax.agents.registry import get_agent

    case = next(c for c in KB.cases if c["id"] == case_id)
    ctx = AgentContext(
        session=None,
        clock=clock,
        settings=None,
        campaign_id=None,
        job_id=None,
        adapters=AdapterLookup({}),
        llm=FakeLLM(),
        knowledge=KB,
        defaults=EffectiveDefaults(agent=AGENT, base=dict(KB.defaults)),
        agent_name=AGENT,
        mode="dry_run",
    )
    out = get_agent(AGENT).run(ctx, dict(case["input"])).output
    if case_id == "cs-tc-002":
        out["people"][0]["channels"].append("whatsapp")
        out["person_channels"]["md1"].append("whatsapp")
    elif case_id == "cs-tc-005":
        out["people"][0]["sequence"].append(
            {
                "day": 3,
                "channel": "email",
                "step": 9,
                "status": "ready",
                "needs_detail": "email_verified",
                "window": "09:00-18:00",
            }
        )
    elif case_id == "cs-tc-009":
        out["allowed_slots"].append("Wed 11:00")
    else:
        out["daily_volume_per_sender"]["wa-ali"] = 30
    failed = [
        n
        for n, p in case_checks(case, KB.rubric)
        if not run_check(n, CheckInput(case=case, output=out, now=clock.now(), params=p), agent=AGENT).passed
    ]
    assert failed, case_id


def test_without_a_real_model_the_judge_fails_and_the_agent_is_not_qualified(session, clock) -> None:
    from paralax.training.judge import LLMJudge

    llm = FakeLLM(label="no-key")
    run = run_eval(session, AGENT, llm=llm, clock=clock, judge=LLMJudge(llm))
    assert run.passed is False
    assert all(any("judge failed" in e for e in cr["errors"]) for cr in run.results["cases"])
    assert is_qualified(session, AGENT, llm.model_config_hash()) is False
    assert cs_agent.strategist_qualified(session, model_config_hash=llm.model_config_hash()) is False


def test_live_job_refused_when_not_qualified(session, clock) -> None:
    from paralax.agents.registry import agent_job_handler
    from paralax.orchestrator.errors import Permanent
    from paralax.orchestrator.queue import enqueue
    from tests.agents.channel_strategist import world

    w = world.build(session, clock)
    handler = agent_job_handler(AGENT, llm_factory=lambda jctx, job: FakeLLM(label="unqualified"))
    job = enqueue(
        session,
        kind=f"agent.{AGENT}",
        payload={"input": {"lead_id": w.lead.id}},
        idempotency_key="cs-unqualified",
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
