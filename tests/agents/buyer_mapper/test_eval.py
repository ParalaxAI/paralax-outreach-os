"""The eval harness over ALL 20 Buyer Mapper cases with the test model (FakeLLM) and a fixed judge.

Also runs EVERY registered hard check on EVERY case output (the rubric's "always" and wildcard checks are not
selected by the harness's ``reads`` paths), and pins that without a real model the judge cannot run, so the
agent stays "not qualified" for live jobs, like the other agents.
"""

from __future__ import annotations

import pytest

from paralax.agents.buyer_mapper import agent as bm_agent  # noqa: F401  (registers agent + checks)
from paralax.agents.knowledge import KnowledgeBase
from paralax.llm import FakeLLM
from paralax.training import is_qualified, run_eval
from paralax.training.hard_checks import CheckInput, case_checks, registered_checks, run_check
from paralax.training.judge import rubric_criteria

AGENT = "buyer_mapper"
KB = KnowledgeBase.load(AGENT)


class FixedJudge:
    def __init__(self) -> None:
        self.calls = 0

    def score(self, *, agent, case, output, criteria, kb):  # noqa: ANN001, ANN201
        self.calls += 1
        return {c.id: (5, "fixed") for c in criteria}


def test_every_check_named_by_the_rubric_and_pass_rules_is_registered() -> None:
    names = {str(h["id"]) for h in KB.rubric["hard_checks"]}
    assert len(names) == 36
    names |= {n for c in KB.cases for n, _ in case_checks(c, KB.rubric)}
    names |= set(KB.pass_rules["hard_checks"]["locked_rule_checks"])
    assert names <= set(registered_checks(AGENT)), sorted(names - set(registered_checks(AGENT)))


def test_judge_criteria_are_read_from_the_rubric_list() -> None:
    ids = {c.id for c in rubric_criteria(KB.rubric)}
    assert ids == {"role_fit", "source_quality", "matching_quality", "relevance_quality", "evidence_use"}


def test_playbook_version_is_the_changelog_version() -> None:
    assert KB.version == "v1.4"
    assert str(KB.defaults["playbook_version"]) == "1.4"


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
    assert judge.calls == 20

    names = sorted(str(h["id"]) for h in KB.rubric["hard_checks"])  # all 36, "always" ones included
    by_id = {c["id"]: c for c in KB.cases}
    for cr in res["cases"]:
        case = by_id[cr["id"]]
        for name in names:
            r = run_check(name, CheckInput(case=case, output=cr["output"], now=clock.now()), agent=AGENT)
            assert r.passed, (cr["id"], name, r.message)


def test_checks_catch_a_broken_output() -> None:
    """The checks are not vacuous: a padded, capped, wrongly waved output fails them."""
    case = next(c for c in KB.cases if c["id"] == "bm-tc-004")
    bad = {
        "function": "sales",
        "people": [
            {"person_id": "P1", "full_name": "Rashid Al Mansoori", "buying_role": "signer", "wave": 2},
            {
                "person_id": "P7",
                "full_name": "Ben Ito",
                "buying_role": "feels_pain",
                "wave": 2,
                "title": "Property Consultant",
            },
        ],
        "excluded": [],
    }
    failing = {
        n
        for n in (
            "B03_no_cap_no_pad",
            "B04_role_wave_consistent",
            "B09_w2_is_manager",
            "B32_handover_complete",
            "B38_version_and_log",
        )
        if not run_check(n, CheckInput(case=case, output=bad, now=None), agent=AGENT).passed  # type: ignore[arg-type]
    }
    assert failing == {
        "B03_no_cap_no_pad",
        "B04_role_wave_consistent",
        "B09_w2_is_manager",
        "B32_handover_complete",
        "B38_version_and_log",
    }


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
    from tests.agents.buyer_mapper import world

    w = world.build(session)
    handler = agent_job_handler(AGENT, llm_factory=lambda jctx, job: FakeLLM(label="unqualified"))
    job = enqueue(
        session,
        kind=f"agent.{AGENT}",
        payload={"input": {"campaign_company_id": w["cc"].id}},
        idempotency_key="bm-unqualified",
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
