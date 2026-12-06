"""Owner decision 16 Nov 2026: no "Reply STOP" line on outgoing messages. This proves the new default and
that what protects the recipient is untouched: a STOP, or any refusal, in a reply is still detected."""

from __future__ import annotations

from types import SimpleNamespace as NS

import pytest

from paralax.agents.conversation_manager import replies as rp
from paralax.agents.copywriter import writer
from paralax.agents.copywriter.information import build_brief
from paralax.compliance.base import get_pack
from paralax.compliance.uae import UAE_RULES, UAEPack
from paralax.domain.optout import detect_inbound_opt_out
from paralax.llm import FakeLLM
from tests.agents.copywriter.canned import CANNED
from tests.agents.copywriter.helpers import NOW, case_input, defaults, run
from tests.unit.test_compliance_uae import octx

SENDER = {"name": "Ali", "company": "Paralax"}


def test_the_uae_pack_does_not_require_the_line_by_default() -> None:
    pack = get_pack("AE")
    assert pack is not None and pack.opt_out_required() is False
    assert UAE_RULES["opt_out"]["required"] is False


def test_a_message_without_the_line_is_not_blocked_for_it() -> None:
    ctx = octx(
        message=NS(
            body="Hi Feras, Ali from Paralax\nWould you like to see where you rank?",
            subject="",
            channel="email",
            language="en",
        )
    )
    reasons = UAEPack().check_outbound(ctx)
    assert "compliance:missing_opt_out" not in reasons and "compliance:missing_arabic_opt_out" not in reasons


def test_the_switch_still_works_when_it_is_turned_back_on() -> None:
    on = UAEPack({**UAE_RULES, "opt_out": {**UAE_RULES["opt_out"], "required": True}})
    assert on.opt_out_required() is True


def test_the_copywriter_appends_nothing() -> None:
    brief = build_brief(case_input("cw-001"), defaults=defaults(), now=NOW)
    assert writer.opt_out_block(brief, "en") == "" and writer.opt_out_block(brief, "ar") == ""
    out = run(FakeLLM({"copywriter.write": CANNED["cw-001"]}), case_input("cw-001")).output
    body = out["message"]["body"]
    assert out["decision"] == "write" and "STOP" not in body and out["message"]["opt_out_line"] == ""


def test_a_line_the_model_writes_itself_never_reaches_the_message() -> None:
    good = CANNED["cw-001"]
    with_line = {**good, "body": good["body"].rstrip() + "\nReply STOP to opt out."}
    out = run(FakeLLM({"copywriter.write": with_line}), case_input("cw-001")).output
    assert out["decision"] == "write" and out["self_check"]["attempts"] == 1  # stripped, not even a rewrite
    assert "STOP" not in out["message"]["body"]


def test_replies_carry_no_line_either() -> None:
    assert rp.opt_out_line("en") == "" and rp.opt_out_line("ar") == ""
    body = rp.finish(rp.template("thanks_optional_why", "en"), SENDER, "en", first_name="Feras")
    assert "STOP" not in body and body.endswith("Ali, Paralax")


def test_fixed_texts_carry_no_line() -> None:
    """Owner, 6 Dec 2026: the line is gone from every message, the fixed test and rehearsal texts included."""
    from paralax.domain.optout import opt_out_spans
    from paralax.orchestrator import linkedin_owner_test as lot
    from paralax.orchestrator import linkedin_rehearsal as lr
    from paralax.orchestrator import owner_test as ot

    texts = [lot.NOTE, lot.MESSAGE, *ot.TEXT.values()]
    texts += [lr.note_body("Leila", "Smile"), lr.bad_note_body("Leila", "Smile")]
    texts += [lr.message_body("Leila", "Smile", 540), lr.chase_body("Leila")]
    for t in texts:
        assert "STOP" not in t and not opt_out_spans(t), t


@pytest.mark.guardrail
@pytest.mark.parametrize(
    "text",
    ["STOP", "Stop. Who is this?", "Please remove my number from your list", "this is spam", "امسح رقمي"],
)
def test_a_refusal_in_a_reply_is_still_detected(text: str) -> None:
    assert detect_inbound_opt_out(text)
    assert get_pack("AE").detect_opt_out(text)
