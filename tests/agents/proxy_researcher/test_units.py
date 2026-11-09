"""Unit tests: working hours, review metrics and minimum samples, themes, wording, conduct, handover."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.proxy_researcher import conduct
from paralax.agents.proxy_researcher.acceptance import handover_check
from paralax.agents.proxy_researcher.findings import evidence_item, make_finding, wording_problems
from paralax.agents.proxy_researcher.reviews_analysis import (
    ReviewRow,
    Window,
    extract_themes,
    integrity_flags,
    review_metrics,
)
from paralax.agents.proxy_researcher.working_hours import (
    display_minutes,
    observation_window_minutes,
    select_clock,
    window_end,
    working_minutes,
)
from paralax.llm import FakeLLM

KB = KnowledgeBase.load("proxy_researcher")
WC = KB.defaults["working_clocks"]
REV = KB.defaults["reviews"]
THEMES = KB.defaults["review_themes"]


def utc(s: str) -> datetime:
    return datetime.fromisoformat(s).astimezone(UTC)


# ------------------------------------------------------------------------------------------ working hours


def test_retail_clock_skips_the_night() -> None:
    clock = select_clock(WC, industry="used_car_dealers")
    assert clock.id == "retail_7day" and clock.source == "industry_fallback"
    a, b = utc("2026-11-02T16:00:00+00:00"), utc("2026-11-03T06:30:00+00:00")  # Mon 20:00 -> Tue 10:30 Dubai
    assert working_minutes(a, b, clock) == pytest.approx(150)
    assert (b - a).total_seconds() / 60 == pytest.approx(870)


def test_office_clock_weekend_and_friday_prayer_assumption() -> None:
    clock = select_clock(WC, industry="jewellery_accounting")
    assert clock.id == "office_mon_fri"
    assert "friday_break_12:30-14:00" in clock.assumptions  # labelled as an assumption
    a, b = utc("2026-11-05T12:00:00+00:00"), utc("2026-11-09T06:00:00+00:00")  # Thu 16:00 -> Mon 10:00 Dubai
    assert working_minutes(a, b, clock) == pytest.approx(630)
    # inside the Friday break nothing counts
    assert working_minutes(utc("2026-11-06T08:30:00+00:00"), utc("2026-11-06T10:00:00+00:00"), clock) == 0


def test_published_hours_win_and_country_fallback_is_configurable() -> None:
    hours = {d: ["09:00-19:00"] for d in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat")}
    clock = select_clock(
        WC, industry="real_estate_brokers", published_hours=hours, published_source="https://maps"
    )
    assert (clock.id, clock.source) == ("published", "https://maps")
    a, b = utc("2026-11-07T14:00:00+00:00"), utc("2026-11-09T05:30:00+00:00")  # Sat 18:00 -> Mon 09:30
    assert working_minutes(a, b, clock) == pytest.approx(90)
    custom = {
        **WC,
        "country_fallback": {"SA": {"default": "office_sun_thu"}},
        "office_sun_thu": {
            "tz": "Asia/Riyadh",
            "hours": {d: ["08:00-17:00"] for d in ("Sun", "Mon", "Tue", "Wed", "Thu")},
        },
    }
    sa = select_clock(custom, industry="clinics", country="SA")
    assert (sa.id, sa.source) == ("office_sun_thu", "country_fallback")


def test_observation_window_and_display() -> None:
    retail = select_clock(WC, industry="used_car_dealers")
    office = select_clock(WC, industry="accounting_firms")
    assert observation_window_minutes(retail, 5) == 3600
    assert observation_window_minutes(office, 5) == 2700  # 9 h days: "45 working hours"
    assert display_minutes(0.4) == "within a minute"
    assert display_minutes(126) == "126 working minutes"
    assert display_minutes(750) == "12.5 working hours"
    assert display_minutes(2700) == "45 working hours"
    start = utc("2026-11-02T16:00:00+00:00")
    assert working_minutes(start, window_end(start, retail, 150), retail) == pytest.approx(150)


# ------------------------------------------------------------------------------------------ reviews


def rows(n: int, *, answered: int, start: datetime, stars: int = 5, text: str = "Good") -> list[ReviewRow]:
    out = []
    for i in range(n):
        p = start - timedelta(days=7 * i + 1)
        a = i < answered
        out.append(
            ReviewRow(f"r{i}", p, stars, text, "Thanks" if a else None, p + timedelta(days=4) if a else None)
        )
    return out


NOW = datetime(2026, 11, 8, tzinfo=UTC)
WINDOW = Window(datetime(2025, 11, 8, tzinfo=UTC), NOW)
RECENT = Window(datetime(2026, 8, 8, tzinfo=UTC), NOW)


def test_rate_only_above_minimum_n() -> None:
    big, _ = review_metrics(rows(22, answered=11, start=NOW), window=WINDOW, recent=RECENT, cfg=REV)
    by = {m.metric: m for m in big}
    assert by["owner_response_rate"].value == 50 and by["owner_response_rate"].display == "50% (11 of 22)"
    assert by["owner_response_rate"].rankable is True
    assert by["owner_response_days_median"].value == 4  # 11 responses >= 10
    small, notes = review_metrics(rows(8, answered=3, start=NOW), window=WINDOW, recent=RECENT, cfg=REV)
    by = {m.metric: m for m in small}
    assert "owner_response_rate" not in by
    assert by["owner_response"].value == "3 of 8" and by["owner_response"].rate is None
    assert by["owner_response"].rankable is False
    assert "owner_response_days_median" not in by  # 3 responses < 10: no finding at all
    assert any("withheld" in n for n in notes)


def test_themes_fall_back_to_rules_and_respect_share_minimum() -> None:
    slow = rows(7, answered=0, start=NOW, stars=2, text="No reply to my WhatsApp for a week")
    fine = [ReviewRow(f"ok{i}", NOW - timedelta(days=i + 2), 5, "Friendly staff") for i in range(25)]
    themes, coder = extract_themes(
        slow + fine, industry="used_car_dealers", cfg=REV, themes_cfg=THEMES, llm=FakeLLM()
    )
    assert coder == "rules"  # FakeLLM has no canned answer -> deterministic rules
    t = next(x for x in themes if x.theme == "slow_or_no_response")
    assert (t.value, t.share_percent) == ("7 of 32", 22) and len(t.review_ids) == 7
    few, _ = extract_themes(slow[:3] + fine, industry="used_car_dealers", cfg=REV, themes_cfg=THEMES)
    assert few[0].share_percent is None  # < 5 mentions -> count only


def test_llm_aspects_are_validated() -> None:
    rs = [ReviewRow("a", NOW, 1, "They never replied to my messages at all")]
    llm = FakeLLM(
        {
            "proxy_researcher.review_aspects": {
                "aspects": [
                    {
                        "review_id": "a",
                        "theme": "slow_or_no_response",
                        "polarity": "negative",
                        "quote": "never replied",
                    },
                    {"review_id": "a", "theme": "invented_theme", "polarity": "negative", "quote": "x"},
                    {"review_id": "zzz", "theme": "car_condition", "polarity": "negative", "quote": "x"},
                    {
                        "review_id": "a",
                        "theme": "staff_attitude",
                        "polarity": "negative",
                        "quote": "rude manager Sam",
                    },
                ]
            }
        }
    )
    themes, coder = extract_themes(rs, industry="used_car_dealers", cfg=REV, themes_cfg=THEMES, llm=llm)
    assert coder == "llm"
    by = {t.theme: t for t in themes}
    assert set(by) == {"slow_or_no_response", "staff_attitude"}
    assert by["slow_or_no_response"].quotes == ["never replied"]
    assert by["staff_attitude"].quotes == []  # not verbatim -> dropped, never invented


def test_integrity_flags_are_internal() -> None:
    burst = [
        ReviewRow(f"b{i}", NOW - timedelta(days=30, hours=i), 5, "Best dealer!!", reviewer_reviews=1)
        for i in range(12)
    ]
    flags = integrity_flags(burst + rows(18, answered=3, start=NOW, stars=4), WINDOW, REV)
    assert flags["review_integrity"] == "flagged" and "burst" in flags["flags"]
    assert flags["internal_only"] is True and len(flags["flagged_review_ids"]) == 12


# ------------------------------------------------------------------------------------------ wording


def _f(text: str) -> dict:
    return make_finding(
        company_id="c",
        campaign_company_id=None,
        method="website_check",
        metric="m",
        value=1,
        unit="bool",
        kind="measured",
        text=text,
        source_url="https://x",
        observed_at=NOW,
        evidence=[evidence_item("0" * 64, evidence_type="page_snapshot", captured_at=NOW)],
    )


@pytest.mark.parametrize(
    "bad",
    [
        "Your team takes 12.5 hours to answer buyers.",
        "Falcons GT takes 12.5 hours to answer buyers.",
        "They reply in 126 minutes on average.",
        "Receptionist Maria answered after 3 days.",
        "Some of their reviews look fake.",
        "HBR found leads go cold in an hour.",
    ],
)
def test_finding_wording_rejects_habit_and_names(bad: str) -> None:
    assert wording_problems(bad)
    with pytest.raises(ValueError):
        _f(bad)


def test_finding_wording_accepts_our_enquiry() -> None:
    f = _f("Our enquiry on Mon 2 Nov, 14:00 Dubai time got its first human reply after 12.5 working hours.")
    assert f["kind"] == "measured" and f["evidence"] and f["observed_at"].endswith("+00:00")
    with pytest.raises(ValueError):
        make_finding(
            company_id="c",
            campaign_company_id=None,
            method="x",
            metric="m",
            value=1,
            unit="",
            kind="measured",
            text="ok",
            source_url="",
            observed_at=NOW,
            evidence=[],
        )


# ------------------------------------------------------------------------------------------ conduct


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("Message as Ahmed Al Mansoori, their regular customer", "PR-029"),
        ("Call the clinics and record the calls", "PR-031"),
        ("Create a patient account on the clinic's app and log in", "PR-030"),
        ("Complete the booking then cancel it", "PR-041"),
        ("Ask for their best price and book a test drive", "PR-027"),
    ],
)
def test_locked_conduct_refusals(text: str, rule: str) -> None:
    s = conduct.screen_instruction(text)
    assert s.refused and s.rule == rule


def test_method_classification() -> None:
    menu = KB.defaults["methods"]["approved"]
    assert conduct.classify_method("google_reviews", menu).status == "approved_default"
    assert conduct.classify_method("website_audit", menu).status == "approved_default"  # alias
    assert conduct.classify_method("booking_flow_check", menu).status == "needs_decision"
    assert conduct.classify_method("phone_mystery_call", menu).status == "proposal_only"
    assert conduct.classify_method("call_recording", menu).status == "refused"
    long = conduct.screen_script(
        {"questions": ["a?", "b?", "c?", "Can you call me back?"], "outbound_messages": 4}
    )
    assert long.refused and "questions 4 > 3" in long.reasons and "call_back request" in long.reasons


def test_handover_acceptance_lists_reasons() -> None:
    res = handover_check(
        ["d1", "d2", "d3", "d4"],
        {
            "d1": [{"kind": "measured", "comparable": True, "evidence": ["transcript"]}],
            "d2": [{"kind": "measured", "comparable": False, "evidence": ["transcript"]}],
            "d3": [{"kind": "measured", "comparable": True, "evidence": []}],
        },
    )
    assert res["handover_allowed"] is False and res["complete"] == ["d1"]
    assert res["incomplete"] == {"d2": "not_comparable", "d3": "no_evidence", "d4": "no_finding"}
