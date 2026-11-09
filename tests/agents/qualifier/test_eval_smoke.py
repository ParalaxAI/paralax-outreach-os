"""Eval smoke: the harness runs Qualifier test cases with FakeLLM and a fixed judge; every hard check named
by the
rubric is registered, so no case fails on an "unknown hard check"."""

from __future__ import annotations

from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.qualifier import agent as ql_agent  # noqa: F401  (registers the agent and its checks)
from paralax.training import run_eval
from paralax.training.hard_checks import CheckInput, registered_checks, run_check
from tests.agents.qualifier import world

CASES = ["ql-tc-001", "ql-tc-010", "ql-tc-021"]
ALWAYS = [
    "Q02_score_values",
    "Q03_evidence_ids",
    "Q04_evidence_or_zero",
    "Q05_no_size_soft_reuse",
    "Q16_handover_complete",
    "Q17_no_precontact_bant",
    "Q18_read_only",
]


class FixedJudge:
    def score(self, *, agent, case, output, criteria, kb):
        return {c.id: (5, "fixed") for c in criteria}


def test_every_rubric_hard_check_is_registered() -> None:
    kb = KnowledgeBase.load("qualifier")
    names = {str(h["id"]) for h in kb.rubric["hard_checks"]}
    assert len(names) == 18
    assert names <= set(registered_checks("qualifier"))


def test_eval_three_cases_all_hard_checks_pass(session, clock) -> None:
    run = run_eval(session, "qualifier", llm=world.llm(), clock=clock, cases=CASES, judge=FixedJudge())
    cases = {c["id"]: c for c in run.results["cases"]}
    assert set(cases) == set(CASES) and run.results["partial"] is True
    for cid, c in cases.items():
        assert not c["errors"], (cid, c["errors"])
        assert c["hard"], cid
        assert not [h for h in c["hard"] if "unknown hard check" in h["message"]], cid
        assert all(h["passed"] for h in c["hard"]), (cid, c["hard"])
    assert {h["name"] for h in cases["ql-tc-021"]["hard"]} == {
        "Q13_calibration_numbers",
        "Q14_calibration_status",
        "Q15_recalibration",
    }
    assert run.passed is True

    # The rubric's "always" checks are not selected by `reads`; run them explicitly on the scored cases.
    kb = KnowledgeBase.load("qualifier")
    for cid in ("ql-tc-001", "ql-tc-010"):
        case = next(c for c in kb.cases if c["id"] == cid)
        for name in ALWAYS:
            res = run_check(
                name, CheckInput(case=case, output=cases[cid]["output"], now=clock.now()), agent="qualifier"
            )
            assert res.passed, (cid, name, res.message)
