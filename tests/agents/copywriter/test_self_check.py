"""Self-check with the gate code, one rewrite with the reasons, then escalate; the humanizer pass."""

from __future__ import annotations

import json
from copy import deepcopy

import pytest

from paralax.agents.copywriter import humanizer
from paralax.agents.copywriter.information import build_brief
from paralax.llm import FakeLLM
from tests.agents.copywriter.canned import CANNED
from tests.agents.copywriter.helpers import NOW, case_input, defaults, run

GOOD = CANNED["cw-001"]


def bad(body: str, **extra) -> dict:
    return {**GOOD, "body": body, **extra}


INVENTED = bad(
    "Hi Feras, Ali from Paralax :)\nWe enquired as buyers at 115 dealers across the UAE, Falcons GT Motors "
    "included, and most answered within 3 hours. Would you like to see where you rank?"
)
LINK = bad(
    "Hi Feras, Ali from Paralax :)\nWe enquired as buyers at 115 dealers across the UAE, Falcons GT Motors "
    "included. Would you like to see where you rank? paralax.ai/rank"
)
TWO_QUESTIONS = bad(
    "Hi Feras, Ali from Paralax :)\nCurious how fast you answer buyers? We enquired as buyers at 115 dealers "
    "across the UAE, Falcons GT Motors included. Would you like to see where you rank?"
)


@pytest.mark.parametrize(
    "draft, expected",
    [
        (INVENTED, "evidence:unsupported_number:3"),
        (LINK, "content:link_in_first_message"),
        (TWO_QUESTIONS, "content:not_exactly_one_question"),
    ],
    ids=["invented_number", "link_in_message_1", "two_questions"],
)
def test_self_check_catches_rewrites_then_escalates(draft: dict, expected: str) -> None:
    # 1) a failing draft, then a good rewrite: handed over, the first failures recorded
    llm = FakeLLM({"copywriter.write": draft, "copywriter.rewrite": GOOD})
    out = run(llm, case_input("cw-001")).output
    assert out["decision"] == "write"
    assert expected in out["self_check"]["first_failures"] and out["self_check"]["attempts"] == 2
    rewrite = json.loads(llm.calls[1]["user"])["rewrite"]
    assert any(r.startswith(expected) for r in rewrite["fix_these"])
    assert rewrite["previous_body"] == draft["body"]

    # 2) still failing after the two rewrites (14 Nov 2026; was one): not handed over
    llm = FakeLLM({"copywriter.write": draft, "copywriter.rewrite": draft})
    result = run(llm, case_input("cw-001"))
    out = result.output
    assert out["decision"] == "escalate" and out["reason"] == "self_check_failed"
    assert expected in out["reasons"] and "message" not in out
    assert out["self_check"]["attempts"] == 3
    asked = [c for c in llm.calls if c["task"].startswith("copywriter.")]
    assert len(asked) == 3
    # only the last rewrite is given the exact facts it may cite
    assert "FINAL ATTEMPT" not in json.loads(asked[1]["user"])["rewrite"]["fix_these"][-1]
    assert "FINAL ATTEMPT" in json.loads(asked[2]["user"])["rewrite"]["fix_these"][-1]
    assert result.logged_decisions[0].choice == "escalate" and result.human_tasks


def test_similarity_to_a_colleagues_message_is_caught() -> None:
    copy_of_feras = bad(
        "Hi Nebras, Ali from Paralax :)\nWe enquired as buyers at 115 dealers across the UAE, "
        "Falcons GT Motors "
        "included. Would you like to see where you rank?"
    )
    inp = case_input("cw-002")
    inp["other_messages_same_company"][0]["body"] = inp["other_messages_same_company"][0]["body"].replace(
        "Falcons GT included", "Falcons GT Motors included"
    )
    llm = FakeLLM({"copywriter.write": copy_of_feras, "copywriter.rewrite": CANNED["cw-002"]})
    out = run(llm, inp).output
    fails = out["self_check"]["first_failures"]
    assert "content:too_similar_to_company_message" in fails  # the Gate 6 rule
    assert "copy:too_similar_to_colleague" in fails  # the stricter playbook rule (Jaccard < 0.6)
    assert out["decision"] == "write" and out["message"]["body"].startswith("Hi Nebras")


def test_result_revealed_in_jab1_and_estimate_rules() -> None:
    reveal = bad(
        "Hi Feras, Ali from Paralax :)\nWe enquired as buyers at 115 dealers across the UAE, Falcons "
        "GT Motors "
        "included. Your first reply took 12.5 hours. Would you like to see where you rank?",
        claims=GOOD["claims"] + [{"claim_text": "Your first reply took 12.5 hours.", "fact_id": "f1"}],
    )
    out = run(FakeLLM({"copywriter.write": reveal, "copywriter.rewrite": GOOD}), case_input("cw-001")).output
    assert "copy:result_revealed_jab1" in out["self_check"]["first_failures"]


def test_later_wave_cites_role_headline_as_well_as_measured_proof() -> None:
    missing_headline = deepcopy(CANNED["cw-031"])
    missing_headline["claims"] = [c for c in missing_headline["claims"] if c["fact_id"] != "f1"]
    llm = FakeLLM({"copywriter.write": missing_headline, "copywriter.rewrite": CANNED["cw-031"]})

    out = run(llm, case_input("cw-031")).output

    assert out["decision"] == "write"
    assert "copy:headline_not_cited" in out["self_check"]["first_failures"]
    assert {c["fact_id"] for c in out["message"]["claims"]} >= {"f1", "f2"}


def test_humanizer_removes_tells_and_keeps_the_claims() -> None:
    brief = build_brief({**case_input("cw-001"), "_case_mode": True}, defaults=defaults(), now=NOW)
    claim = "We enquired as buyers at 115 dealers across the UAE, Falcons GT Motors included."
    body = (
        "Hi Feras, Ali from Paralax :) 😊\nI hope this message finds you well. Additionally — "
        + claim
        + " Would you like to see where you rank?!"
    )
    h = humanizer.humanize(body, "", [{"claim_text": claim}], brief=brief, defaults=defaults())
    assert "hope this message finds you well" not in h.body.casefold()
    assert "—" not in h.body and "additionally" not in h.body.casefold()
    assert humanizer.count_emoji(h.body) <= 1
    assert claim in h.body and h.claims[0]["claim_text"] == claim
    assert humanizer.residual_issues(h.body, "", brief=brief, defaults=defaults()) == []


def test_formal_writer_loses_the_smiley_and_llm_rewrite_must_keep_facts() -> None:
    brief = build_brief({**case_input("cw-004"), "_case_mode": True}, defaults=defaults(), now=NOW)
    h = humanizer.humanize("Hello Khalid :) we timed 115 dealers.", "", [], brief=brief, defaults=defaults())
    assert ":)" not in h.body
    changed = FakeLLM({"copywriter.humanize": {"subject": "", "body": "Hello Khalid, we timed 100 dealers."}})
    assert (
        humanizer.llm_humanize(
            changed,
            body="Hello Khalid, we timed 115 dealers.",
            subject="",
            claims=[],
            issues=["x"],
            brief=brief,
            rules_text="",
        )
        is None
    )  # a rewrite that changes a number is thrown away
