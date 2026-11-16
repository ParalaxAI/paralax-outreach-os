"""CW-065 (owner, 10 Nov 2026): when a mystery-shop enquiry to a company ended with the truthful "I'm an AI
assistant" answer, the first message to each person there says that enquiry was ours, honestly, instead of
ignoring it."""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

import paralax.agents.copywriter.checks  # noqa: F401 - registers the copywriter hard checks
from paralax.agents.copywriter import self_check
from paralax.agents.copywriter.information import build_brief
from paralax.agents.copywriter.writer import ensure_disclosure
from paralax.db.models import ResearchEnquiry
from paralax.domain.mystery_shop import DISCLOSURE_LINE, disclosure_for_company
from paralax.domain.optout import OPT_OUT_LINE_EN
from paralax.llm import FakeLLM
from paralax.training.hard_checks import CheckInput, get_check
from tests.agents.copywriter.canned import CANNED
from tests.agents.copywriter.helpers import NOW, case_input, defaults, run

EN = DISCLOSURE_LINE["en"]
FLAG = {"enquiry_id": "enq-1", "channel": "whatsapp", "disclosed_at": "2026-11-04T07:10:00+00:00"}


def _inp(case_id: str = "cw-001", **extra) -> dict:
    return {**copy.deepcopy(case_input(case_id)), "mystery_shop_disclosure": FLAG, **extra}


def test_the_sentence_has_no_number_and_no_result() -> None:
    from paralax.domain.evidence import extract_numbers

    for line in DISCLOSURE_LINE.values():
        assert extract_numbers(line) == []  # nothing for the evidence gate to trace, nothing revealed
    assert "AI assistant" in EN and "was ours" in EN


def test_brief_carries_the_disclosure_and_room_for_it() -> None:
    plain = build_brief({**case_input("cw-001"), "_case_mode": True}, defaults=defaults(), now=NOW)
    brief = build_brief({**_inp(), "_case_mode": True}, defaults=defaults(), now=NOW)
    assert plain.disclosure is None
    assert brief.disclosure == EN and "CW-065" in brief.rule_ids
    assert brief.limits["max_words"] == plain.limits["max_words"] + len(EN.split())


def test_arabic_brief_gets_the_arabic_sentence() -> None:
    brief = build_brief({**_inp("cw-019"), "_case_mode": True}, defaults=defaults(), now=NOW)
    assert brief.disclosure == DISCLOSURE_LINE["ar"]


def test_not_in_a_linkedin_note_and_said_only_once_per_person() -> None:
    note = build_brief(
        {**_inp(), "channel": "linkedin_note", "_case_mode": True}, defaults=defaults(), now=NOW
    )
    assert note.disclosure is None  # the first message after they accept carries it
    said = _inp(prior_thread=[{"from": "us", "channel": "whatsapp", "step": "jab1", "text": f"Hi. {EN} Q?"}])
    again = build_brief({**said, "_case_mode": True}, defaults=defaults(), now=NOW)
    assert again.disclosure is None


def test_message_carries_the_sentence_even_when_the_writer_forgot_it() -> None:
    out = run(
        FakeLLM({"copywriter.write": CANNED["cw-001"]}), _inp()
    ).output  # canned draft has no disclosure
    assert out["decision"] == "write", out
    body = out["message"]["body"]
    lines = body.splitlines()
    assert lines[0].startswith("Hi Feras") and lines[1] == EN  # right after the greeting
    assert body.index(EN) < body.index("?") and OPT_OUT_LINE_EN not in body  # no opt-out line (16 Nov)
    assert body.count(EN) == 1


def test_written_disclosure_is_kept_not_doubled() -> None:
    out = run(FakeLLM({"copywriter.write": CANNED["cw-046"]}), case_input("cw-046")).output
    assert out["decision"] == "write" and out["message"]["body"].count(EN) == 1


def test_without_a_flag_nothing_changes() -> None:
    out = run(FakeLLM({"copywriter.write": CANNED["cw-001"]}), case_input("cw-001")).output
    assert EN not in out["message"]["body"]


def test_ensure_disclosure_one_line_body_goes_after_the_first_sentence() -> None:
    brief = build_brief({**_inp(), "_case_mode": True}, defaults=defaults(), now=NOW)
    got = ensure_disclosure("Hi Feras, Ali from Paralax. Want to see where you rank?", brief)
    assert got == f"Hi Feras, Ali from Paralax. {EN} Want to see where you rank?"


def test_self_check_and_hard_check_catch_a_missing_or_late_sentence() -> None:
    brief = build_brief({**_inp(), "_case_mode": True}, defaults=defaults(), now=NOW)
    msg_missing = {"body": "Hi Feras, Ali from Paralax.\nWant to see where you rank?\n" + OPT_OUT_LINE_EN}
    msg_late = {"body": f"Hi Feras, Ali from Paralax.\nWant to see where you rank?\n{EN}\n" + OPT_OUT_LINE_EN}
    flags = self_check.check(
        {**msg_missing, "channel": "whatsapp", "step": "jab1", "claims": []},
        brief,
        defaults=defaults(),
        now=NOW,
    )
    assert "copy:disclosure_missing" in flags
    flags = self_check.check(
        {**msg_late, "channel": "whatsapp", "step": "jab1", "claims": []}, brief, defaults=defaults(), now=NOW
    )
    assert "copy:disclosure_after_question" in flags
    check = get_check("mystery_shop_disclosed", "copywriter")
    case = {"input": {**_inp(), "_case_mode": True}, "expect": {}}
    assert check(CheckInput(case=case, output={"message": msg_missing}, now=NOW)) == [
        "message 1: the mystery-shop enquiry is not mentioned as ours"
    ]
    ok = {"body": f"Hi Feras, Ali from Paralax.\n{EN}\nWant to see where you rank?\n" + OPT_OUT_LINE_EN}
    assert check(CheckInput(case=case, output={"message": ok}, now=NOW)) == []


def test_load_from_db_reads_the_flag_from_the_enquiry(session) -> None:
    from tests.agents.proxy_researcher.ms_world import build_ms_world

    w = build_ms_world(session)
    assert disclosure_for_company(session, w.company.id) is None
    assert w.start().status == "started"
    w.reply("Are you a bot?", after=timedelta(minutes=2))
    e = session.scalars(select(ResearchEnquiry)).one()
    got = disclosure_for_company(session, w.company.id)
    assert got == {
        "enquiry_id": e.id,
        "channel": "whatsapp",
        "disclosed_at": e.disclosed_at.isoformat(),
    }
    assert datetime.fromisoformat(got["disclosed_at"]).astimezone(UTC) <= w.clock.now()
