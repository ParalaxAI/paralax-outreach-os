"""The sales-copy skill: prompt built from the playbook + defaults; opt-out appended exactly; Arabic."""

from __future__ import annotations

import json

import pytest

from paralax.agents.copywriter.information import build_brief
from paralax.agents.copywriter.writer import build_system_prompt
from paralax.domain.optout import OPT_OUT_LINE_AR, OPT_OUT_LINE_EN
from paralax.llm import FakeLLM
from tests.agents.copywriter.canned import CANNED
from tests.agents.copywriter.helpers import KB, NOW, case_input, defaults, run


def test_system_prompt_has_rule_ids_human_messaging_and_effective_defaults() -> None:
    eff = defaults({"content.max_words.whatsapp": (45, "pol-1")})
    brief = build_brief({**case_input("cw-001"), "_case_mode": True}, defaults=eff, now=NOW)
    prompt = build_system_prompt(KB, eff, brief)
    for rid in ("[CW-001]", "[CW-012]", "[CW-024]", "[CW-059]", "[HM-001]", "[HM-012]", "[HU-013]"):
        assert rid in prompt
    assert "Human-messaging skill" in prompt and "Example:" in prompt
    # defaults come from ctx.defaults (a policy overrides defaults.yaml), never hard-coded
    assert "content.max_words.whatsapp = 45 · policy:pol-1" in prompt
    assert "under 45 words" in prompt and brief.limits["max_words"] == 45
    assert "hope this message finds you well" in prompt and "delve" in prompt
    assert "Jab 1, the curiosity gap" in prompt and "WhatsApp (CW-053)" in prompt


def test_writer_gets_only_this_persons_usable_facts() -> None:
    llm = FakeLLM({"copywriter.write": CANNED["cw-014"]})
    run(llm, case_input("cw-014"))
    payload = json.loads(llm.calls[0]["user"])
    assert [f["id"] for f in payload["facts"]] == ["f2", "peers"]
    assert payload["proof_fact_id"] == "f2" and payload["hook"] is None
    assert payload["links"] == {}  # no links before a reply
    assert llm.calls[0]["task"] == "copywriter.write" and llm.calls[0]["tier"] == "strong"


@pytest.mark.usefixtures("opt_out_required")
def test_opt_out_line_is_appended_exactly_once() -> None:
    draft = dict(CANNED["cw-001"])
    draft["body"] = draft["body"] + "\nReply STOP to opt out."  # the LLM added it anyway
    out = run(FakeLLM({"copywriter.write": draft}), case_input("cw-001")).output
    body = out["message"]["body"]
    assert out["decision"] == "write"
    assert body.endswith("\n" + OPT_OUT_LINE_EN) and body.count("STOP") == 1
    assert out["message"]["opt_out_line"] == OPT_OUT_LINE_EN
    assert "http" not in body  # message 1 stays text only, opt-out included


@pytest.mark.usefixtures("opt_out_required")
def test_arabic_message_gets_the_arabic_opt_out_last() -> None:
    out = run(FakeLLM({"copywriter.write": CANNED["cw-019"]}), case_input("cw-019")).output
    msg = out["message"]
    lines = msg["body"].splitlines()
    assert out["decision"] == "write" and msg["language"] == "ar"
    assert lines[-1] == OPT_OUT_LINE_AR
    # Arabic messages carry the Arabic line only (it includes the STOP keyword); never the English line
    assert OPT_OUT_LINE_EN not in msg["body"]
    assert {c["finding_id"] for c in msg["claims"]} >= {"f1"}


def test_email_has_subject_chat_has_none_and_claims_are_mapped() -> None:
    email = run(FakeLLM({"copywriter.write": CANNED["cw-036"]}), case_input("cw-036")).output["message"]
    assert email["subject"] == "" or len(email["subject"]) <= 50
    offer = [c for c in email["claims"] if c["about"] == "offer"]
    assert {c["allowlist_value"] for c in offer} == {2.0, 20.0} and all(
        c["finding_id"] is None for c in offer
    )
    chat = run(FakeLLM({"copywriter.write": CANNED["cw-001"]}), case_input("cw-001")).output["message"]
    assert chat["subject"] == ""
    peers = [c for c in chat["claims"] if c["fact_id"] == "peers"]
    assert peers and peers[0]["claim_text"].startswith("115")
