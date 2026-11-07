from __future__ import annotations

from datetime import date

import pytest

from paralax.agents.market_mapper.brief_validation import validate_brief

TODAY = date(2026, 11, 9)
GOOD = {
    "direction": "Dealers lose leads because WhatsApp enquiries wait hours for a reply",
    "offer": "WhatsApp lead-handling system: instant first reply, inventory lookup, reply suggestions",
    "geography": "UAE",
    "goal_number": "10",
    "goal_metric": "meetings booked",
    "goal_date": "2026-12-15",
    "limits": {"budget": 500, "channels": ["email", "whatsapp"], "languages": ["en", "ar"]},
}


def run(**overrides):  # type: ignore[no-untyped-def]
    args = {**GOOD, **overrides}
    return validate_brief(
        args["direction"],
        args["offer"],
        args["geography"],
        args["goal_number"],
        args["goal_metric"],
        args["goal_date"],
        args["limits"],
        today=TODAY,
    )


def test_good_brief_is_ok() -> None:
    v = run()
    assert v.ok, v.reasons
    assert v.reasons == []
    assert v.goal_number == 10.0
    assert v.goal_date == date(2026, 12, 15)


def test_date_object_and_numeric_goal_accepted() -> None:
    assert run(goal_number=10, goal_date=date(2027, 1, 1)).ok


def test_arabic_direction_with_pain_word_ok() -> None:
    assert run(direction="الوكلاء يخسرون العملاء بسبب انتظار الرد على واتساب لساعات طويلة").ok


def test_missing_direction() -> None:
    v = run(direction="  ")
    assert not v.ok
    assert any("Direction is missing" in r for r in v.reasons)


@pytest.mark.parametrize("direction", ["Car dealers", "Automotive dealerships in the UAE region market"])
def test_vague_direction_is_returned(direction: str) -> None:
    v = run(direction=direction)
    assert not v.ok
    assert any("does not name a problem" in r or "too short" in r for r in v.reasons)


def test_industry_name_only_gives_both_reasons() -> None:
    v = run(direction="Real estate")
    assert any("too short" in r for r in v.reasons)
    assert any("does not name a problem" in r for r in v.reasons)


def test_missing_goal_date() -> None:
    v = run(goal_date="")
    assert not v.ok
    assert any("Goal date is missing" in r for r in v.reasons)


@pytest.mark.parametrize("when", ["2026-11-09", "2026-01-01"])
def test_past_or_today_goal_date(when: str) -> None:
    v = run(goal_date=when)
    assert not v.ok
    assert any("not in the future" in r for r in v.reasons)


def test_bad_goal_date_format() -> None:
    v = run(goal_date="next month")
    assert any("not a valid date" in r for r in v.reasons)


@pytest.mark.parametrize("number", ["ten", "10 meetings", "nan"])
def test_non_numeric_goal(number: str) -> None:
    v = run(goal_number=number)
    assert not v.ok
    assert any("is not a number" in r for r in v.reasons)


@pytest.mark.parametrize("number", ["0", "-3"])
def test_non_positive_goal(number: str) -> None:
    assert any("greater than zero" in r for r in run(goal_number=number).reasons)


def test_missing_goal_number_metric_offer_geography() -> None:
    v = run(goal_number="", goal_metric="", offer="", geography="")
    joined = " | ".join(v.reasons)
    assert "Goal number is missing" in joined
    assert "Goal metric is missing" in joined
    assert "Offer is missing" in joined
    assert "Geography is missing" in joined


def test_limits_checked() -> None:
    v = run(limits={"budget": "lots", "channels": ["fax"], "languages": ["fr"]})
    joined = " | ".join(v.reasons)
    assert "Budget 'lots' is not a number" in joined
    assert "Unknown channel(s): fax" in joined
    assert "Unsupported language(s): fr" in joined


def test_no_channels() -> None:
    assert any("at least one allowed channel" in r for r in run(limits={"channels": []}).reasons)
