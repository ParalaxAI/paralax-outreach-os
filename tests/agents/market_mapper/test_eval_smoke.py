"""Eval smoke: the harness runs Market Mapper test cases with FakeLLM and a fixed judge; every hard check
named by
the rubric is registered, so no case fails on an "unknown hard check"."""

from __future__ import annotations

from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.market_mapper import agent as mm_agent  # noqa: F401  (registers the agent and its checks)
from paralax.training import run_eval
from paralax.training.hard_checks import registered_checks
from tests.agents.market_mapper import world

CASES = ["mm-tc-001", "mm-tc-008", "mm-tc-015"]


class FixedJudge:
    def score(self, *, agent, case, output, criteria, kb):
        return {c.id: (5, "fixed") for c in criteria}


def test_every_rubric_hard_check_is_registered() -> None:
    kb = KnowledgeBase.load("market_mapper")
    names = {str(h["id"]) for h in kb.rubric["hard_checks"]}
    assert len(names) == 20
    assert names <= set(registered_checks("market_mapper"))


def test_eval_three_cases_all_hard_checks_pass(session, clock) -> None:
    run = run_eval(session, "market_mapper", llm=world.llm(), clock=clock, cases=CASES, judge=FixedJudge())
    cases = {c["id"]: c for c in run.results["cases"]}
    assert set(cases) == set(CASES) and run.results["partial"] is True
    for cid, c in cases.items():
        assert not c["errors"], (cid, c["errors"])
        assert c["hard"], cid
        assert not [h for h in c["hard"] if "unknown hard check" in h["message"]], cid
        assert all(h["passed"] for h in c["hard"]), (cid, c["hard"])
    assert {h["name"] for h in cases["mm-tc-008"]["hard"]} == {
        "H08_dedupe_groups",
        "H09_distinct_pairs",
        "H11_merge_logged",
        "H13_row_count_and_fields",
    }
    assert run.passed is True
