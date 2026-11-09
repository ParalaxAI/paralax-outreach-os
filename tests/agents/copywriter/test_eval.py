"""The eval harness over ALL 40 seed cases with a FakeLLM returning a crafted good message per case
and a fixed
judge: every check name is registered and the harness runs end to end.

Four Arabic cases (cw-019..cw-022) list ``must_not_contain: 'Reply STOP'``, but the UAE compliance pack
(``compliance/uae.py``) requires the English opt-out line in EVERY message, Arabic ones included, and the
Copywriter appends exactly what the pack requires. Those four fail on that one check until the owner
settles the
conflict (test set or pack). This test pins the result so any other regression shows up.
"""

from __future__ import annotations

from paralax.training import run_eval
from paralax.training.hard_checks import case_checks, registered_checks
from tests.agents.copywriter.canned import eval_llm
from tests.agents.copywriter.helpers import KB

ARABIC_OPT_OUT_CONFLICT = {"cw-019", "cw-020", "cw-021", "cw-022"}


class FixedJudge:
    def __init__(self) -> None:
        self.calls = 0

    def score(self, *, agent, case, output, criteria, kb):
        self.calls += 1
        return {c.id: (5, "fixed") for c in criteria}


def test_every_check_named_in_the_test_set_is_registered() -> None:
    names = {n for c in KB.cases for n, _ in case_checks(c, KB.rubric)}
    names |= set(KB.pass_rules["hard_checks"])
    missing = names - set(registered_checks("copywriter"))
    assert not missing, f"unregistered hard checks: {sorted(missing)}"


def test_eval_over_all_40_cases(session, clock) -> None:
    judge = FixedJudge()
    run = run_eval(session, "copywriter", llm=eval_llm(KB), clock=clock, judge=judge)
    res = run.results
    assert res["summary"]["cases"] == 40 and not res["partial"]
    unknown = [h for cr in res["cases"] for h in cr["hard"] if "unknown hard check" in h["message"]]
    assert unknown == []
    crashed = [cr["id"] for cr in res["cases"] if any("agent raised" in e for e in cr["errors"])]
    assert crashed == []

    failed = {cr["id"]: [h for h in cr["hard"] if not h["passed"]] for cr in res["cases"] if not cr["passed"]}
    assert set(failed) == ARABIC_OPT_OUT_CONFLICT
    for fails in failed.values():
        assert [(h["name"], h["message"]) for h in fails] == [("must_not_contain", "contains 'Reply STOP'")]
    assert res["summary"]["cases_passed"] == 36
    assert judge.calls == 32  # the 32 write cases (6 escalations, 2 proposals are not judged here)

    decisions = {cr["id"]: cr["output"]["decision"] for cr in res["cases"]}
    for c in KB.cases:
        assert decisions[c["id"]] == c["expect"]["decision"], c["id"]
    assert not run.passed  # the 4 conflicts keep the agent unqualified, as they should
