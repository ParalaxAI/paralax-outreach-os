"""Eval smoke: run_eval on 3 cases with FakeLLM and a fixed judge; every rubric check is registered."""

from __future__ import annotations

from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.proxy_researcher import checks  # noqa: F401
from paralax.agents.proxy_researcher.agent import ProxyResearcher
from paralax.llm import FakeLLM
from paralax.training import run_eval
from paralax.training.hard_checks import registered_checks

AGENT = "proxy_researcher"
CASES = [
    "pr_t03_falcons_12_5_working_hours",
    "pr_t16_review_owner_response_metrics",
    "pr_t20_website_audit_presence",
]


class FixedJudge:
    def score(self, *, agent, case, output, criteria, kb):
        return {c.id: (5, "fixed") for c in criteria}


def test_every_rubric_and_case_check_is_registered() -> None:
    kb = KnowledgeBase.load(AGENT)
    names = set(kb.rubric["hard_checks"]) | {c for case in kb.cases for c in case.get("hard_checks") or []}
    assert names <= set(registered_checks(AGENT)), names - set(registered_checks(AGENT))


def test_eval_three_cases(session, clock) -> None:
    run = run_eval(
        session, AGENT, llm=FakeLLM(), clock=clock, judge=FixedJudge(), agent=ProxyResearcher(), cases=CASES
    )
    by_id = {c["id"]: c for c in run.results["cases"]}
    assert set(by_id) == set(CASES)
    for cid, c in by_id.items():
        assert c["hard"], cid
        assert all(h["passed"] for h in c["hard"]), (cid, c["hard"])
        assert not any("unknown hard check" in h["message"] for h in c["hard"])
    assert run.passed is True and run.results["partial"] is True  # a subset never qualifies the agent
