"""The information skill: which facts this person hears; an empty field cuts the line; escalate when
needed."""

from __future__ import annotations

import pytest

from paralax.agents.copywriter.information import build_brief
from paralax.agents.copywriter.writer import brief_payload
from paralax.llm import FakeLLM
from tests.agents.copywriter.helpers import NOW, case, case_input, defaults, run


def brief_of(inp: dict, **kw):
    return build_brief({**inp, "_case_mode": True}, defaults=defaults(**kw), now=NOW)


def test_missing_hook_cuts_the_personal_line() -> None:
    b = brief_of(case_input("cw-001"))
    assert b.hook is None
    assert any(line.startswith("personal line") for line in b.cut_lines)
    assert brief_payload(b)["hook"] is None


def test_unsourced_or_personal_hook_is_cut_not_used() -> None:
    inp = case_input("cw-003")
    inp["person"]["card"]["hooks"] = [
        {"text": "Opened a second showroom", "source_url": ""},
        {"text": "Celebrated his son's graduation", "source_url": "https://example.test/x"},
    ]
    b = brief_of(inp)
    assert b.hook is None
    assert any("unsourced" in line for line in b.cut_lines) and any(
        "personal" in line for line in b.cut_lines
    )


def test_stale_finding_is_not_used() -> None:
    b = brief_of(case_input("cw-014"))
    f1 = b.fact("f1")
    assert "stale" in f1.problems and not f1.usable
    assert b.headline.id == "f2" and b.proof.id == "f2"
    ids = [f["id"] for f in brief_payload(b)["facts"]]
    assert "f1" not in ids and "f2" in ids


def test_sensitive_finding_is_left_out() -> None:
    b = brief_of(case_input("cw-034"))
    assert "sensitive" in b.fact("f2").problems
    assert [f["id"] for f in brief_payload(b)["facts"] if f["id"] != "peers"] == ["f1"]


def test_role_angle_picks_the_finding_closest_to_the_job() -> None:
    finance = brief_of(case_input("cw-031"))  # finance manager: the invoice finding, proof = measured refund
    assert finance.role == "manager" and finance.headline.id == "f1" and finance.proof.id == "f2"
    founder = brief_of(case_input("cw-030"))  # founder: the customer-facing refund finding
    assert founder.headline.id == "f2"
    assert "estimate_in_jab1" in founder.fact("f3").problems


def test_followup_prefers_a_new_fact_and_close_out_when_none_left() -> None:
    b = brief_of(case_input("cw-026"))
    assert b.headline.id == "f2" and "f1" in b.used_ids
    last = brief_of(case_input("cw-028"))
    assert last.closeout and last.new_facts == []


def test_referrer_comes_from_the_thread() -> None:
    b = brief_of(case_input("cw-010"))
    assert b.referrer["name"] == "Omar" and "online enquiries" in b.referrer["said"]


@pytest.mark.parametrize(
    "case_id, reason",
    [
        ("cw-015", "no_measured_finding"),
        ("cw-011", "only_estimate_findings"),
        ("cw-013", "only_stale_findings"),
        ("cw-029", "whatsapp_unanswered_cap"),
        ("cw-035", "pricing_question"),
        ("cw-038", "bot_question"),
    ],
)
def test_escalations_write_nothing(case_id: str, reason: str) -> None:
    llm = FakeLLM()  # any LLM call would raise: escalation happens before writing
    result = run(llm, case(case_id)["input"])
    out = result.output
    assert out["decision"] == "escalate" and out["reason"] == reason
    assert "message" not in out and llm.calls == []
    (log,) = result.logged_decisions
    assert log.choice == "escalate" and "CW-060" in log.rule_ids and reason in log.reasoning
    assert result.human_tasks and reason in result.human_tasks[0]["reason"]
    assert result.proposed_decisions == []


def test_no_measured_finding_even_with_an_observed_one() -> None:
    inp = case_input("cw-001")
    inp["findings"] = [f for f in inp["findings"] if f["id"] == "f2"]  # observed only
    out = run(FakeLLM(), inp).output
    assert out["decision"] == "escalate" and out["reason"] == "no_measured_finding"
