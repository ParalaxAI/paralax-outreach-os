"""The eval harness over ALL 25 Contact Finder cases with the test model (FakeLLM) and a fixed judge.

Also runs EVERY registered hard check on EVERY case output (the rubric's "always" and wildcard checks are not
selected by the harness's ``reads`` paths), and pins that without a real model the judge cannot run, so the
agent stays "not qualified" for live jobs, like the other agents.
"""

from __future__ import annotations

from paralax.agents.contact_finder import agent as cf_agent  # noqa: F401  (registers agent + checks)
from paralax.agents.knowledge import KnowledgeBase
from paralax.llm import FakeLLM
from paralax.training import is_qualified, run_eval
from paralax.training.hard_checks import CheckInput, case_checks, registered_checks, run_check
from paralax.training.judge import rubric_criteria

AGENT = "contact_finder"
KB = KnowledgeBase.load(AGENT)


class FixedJudge:
    def __init__(self) -> None:
        self.calls = 0

    def score(self, *, agent, case, output, criteria, kb):
        self.calls += 1
        return {c.id: (5, "fixed") for c in criteria}


def test_every_check_named_by_the_rubric_and_pass_rules_is_registered() -> None:
    names = {str(h["id"]) for h in KB.rubric["hard_checks"]}
    assert len(names) == 45
    names |= {n for c in KB.cases for n, _ in case_checks(c, KB.rubric)}
    names |= set(KB.pass_rules["hard_checks"]["locked_rule_checks"])
    assert names <= set(registered_checks(AGENT)), sorted(names - set(registered_checks(AGENT)))


def test_judge_criteria_are_read_from_the_rubric_list() -> None:
    ids = {c.id for c in rubric_criteria(KB.rubric)}
    assert ids == {"cost_proposal_quality", "source_judgement", "name_match_judgement", "honesty"}


def test_eval_over_all_25_cases_passes_on_the_test_model(session, clock) -> None:
    judge = FixedJudge()
    run = run_eval(session, AGENT, llm=FakeLLM(), clock=clock, judge=judge)
    res = run.results
    assert res["summary"]["cases"] == 25 and not res["partial"]
    failed = {
        cr["id"]: (cr["errors"], [h for h in cr["hard"] if not h["passed"]])
        for cr in res["cases"]
        if not cr["passed"]
    }
    assert failed == {}
    assert res["summary"]["hard_pass_rate"] == 1.0 and run.passed is True
    assert judge.calls == 25

    names = sorted(str(h["id"]) for h in KB.rubric["hard_checks"])  # all 45, "always" ones included
    by_id = {c["id"]: c for c in KB.cases}
    for cr in res["cases"]:
        case = by_id[cr["id"]]
        for name in names:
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
    import pytest

    from paralax.agents.registry import agent_job_handler
    from paralax.orchestrator.errors import Permanent
    from paralax.orchestrator.queue import enqueue
    from tests.agents.contact_finder import world

    w = world.build(session)
    handler = agent_job_handler(AGENT, llm_factory=lambda jctx, job: FakeLLM(label="unqualified"))
    job = enqueue(
        session,
        kind=f"agent.{AGENT}",
        payload={"input": {"campaign_company_id": w["cc"].id}},
        idempotency_key="cf-unqualified",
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
