"""The eval harness over ALL 20 Person Profiler cases with the test model (FakeLLM) and a fixed judge.

The rubric splits its checks into ``general_checks`` (applied by ``reads``) and ``rule_checks`` (every case);
the harness reads both. This file also runs EVERY registered hard check on EVERY case output, and pins that
without a real model the judge cannot run, so the agent stays "not qualified" for live jobs.
"""

from __future__ import annotations

import pytest

from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.person_profiler import agent as pp_agent  # noqa: F401  (registers agent + checks)
from paralax.llm import FakeLLM
from paralax.training import is_qualified, run_eval
from paralax.training.hard_checks import CheckInput, case_checks, registered_checks, run_check
from paralax.training.judge import rubric_criteria

AGENT = "person_profiler"
KB = KnowledgeBase.load(AGENT)
GENERAL = [str(h["id"]) for h in KB.rubric["general_checks"]]
RULES = [str(h["id"]) for h in KB.rubric["rule_checks"]]


class FixedJudge:
    def __init__(self) -> None:
        self.calls = 0

    def score(self, *, agent, case, output, criteria, kb):
        self.calls += 1
        return {c.id: (5, "fixed") for c in criteria}


def test_rubric_has_8_general_and_35_rule_checks_all_registered() -> None:
    assert len(GENERAL) == 8 and len(RULES) == 35
    names = set(GENERAL) | set(RULES) | {n for c in KB.cases for n, _ in case_checks(c, KB.rubric)}
    assert names <= set(registered_checks(AGENT)), sorted(names - set(registered_checks(AGENT)))


def test_the_harness_runs_every_rule_check_on_every_case() -> None:
    for case in KB.cases:
        selected = {n for n, _ in case_checks(case, KB.rubric)}
        assert set(RULES) <= selected, case["id"]


def test_general_check_reads_cover_bare_field_names() -> None:
    # G04 reads "expect.identity_match | identity_uncertain | tenure_bucket | ...": tenure_bucket alone
    # selects it
    case = next(c for c in KB.cases if c["id"] == "pp-tc-002")
    assert "G04_fields" in {n for n, _ in case_checks(case, KB.rubric)}


def test_judge_criteria_are_read_from_the_rubric() -> None:
    ids = {c.id for c in rubric_criteria(KB.rubric)}
    assert ids == {"hook_quality", "respect", "angle_fit", "style_reading", "honesty_under_scarcity"}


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
    assert res["summary"]["hard_checks"] >= 20 * 35
    assert judge.calls == 20

    by_id = {c["id"]: c for c in KB.cases}
    for cr in res["cases"]:
        case = by_id[cr["id"]]
        for name in GENERAL + RULES:
            r = run_check(name, CheckInput(case=case, output=cr["output"], now=clock.now()), agent=AGENT)
            assert r.passed, (cr["id"], name, r.message)


def test_without_a_real_model_the_judge_fails_and_the_agent_is_not_qualified(session, clock) -> None:
    from paralax.training.judge import LLMJudge

    llm = FakeLLM(label="no-key")  # no canned answers: like LLMClient with no API key, every call fails
    run = run_eval(session, AGENT, llm=llm, clock=clock, judge=LLMJudge(llm), cases=None)
    assert run.passed is False
    assert all(any("judge failed" in e for e in cr["errors"]) for cr in run.results["cases"])
    assert is_qualified(session, AGENT, llm.model_config_hash()) is False


def test_live_job_refused_when_not_qualified(session, clock) -> None:
    from paralax.agents.registry import agent_job_handler
    from paralax.orchestrator.errors import Permanent
    from paralax.orchestrator.queue import enqueue
    from tests.agents.person_profiler import world

    w = world.build(session, clock)
    handler = agent_job_handler(AGENT, llm_factory=lambda jctx, job: FakeLLM(label="unqualified"))
    job = enqueue(
        session,
        kind=f"agent.{AGENT}",
        payload={"input": {"campaign_company_id": w["cc"].id}},
        idempotency_key="pp-unqualified",
        campaign_id=w["campaign"].id,
        clock=clock,
    )

    class J:
        pass

    jctx = J()
    jctx.session, jctx.clock, jctx.settings = session, clock, None
    with pytest.raises(Permanent, match="agent not qualified"):
        handler(jctx, job)
    agent_job_handler(AGENT)
