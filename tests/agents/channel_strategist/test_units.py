"""Channel Strategist engine units: statistics, timing (A2 + G6), sequences and caps, per-person choice."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from paralax.agents.channel_strategist import engine as en
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase

D = EffectiveDefaults(
    agent="channel_strategist", base=dict(KnowledgeBase.load("channel_strategist").defaults)
)
ON = {"whatsapp_cold_first_touch": True, "linkedin_automation": True}


def person(**details) -> en.PersonFacts:  # noqa: ANN003
    p = en.PersonFacts(id="p")
    for key, raw in details.items():
        p.details.append(en.detail_from_case(key, raw))
    return p


# ------------------------------------------------------------------------------------------- statistics


def test_wilson_matches_the_playbook() -> None:
    lo, hi = en.wilson(10, 200)
    assert (round(lo, 3), round(hi, 3)) == (0.027, 0.090)  # CS-032: 5% at 200 sends -> 2.7%-9.0%


def test_garwood_matches_the_playbook() -> None:
    lo, hi = en.garwood(10)
    assert (round(lo, 1), round(hi, 1)) == (4.8, 18.4)  # CS-028: 10 meetings -> 4.8-18.4
    assert en.garwood(0)[0] == 0.0


def test_power_matches_the_playbook() -> None:
    assert round(en.sends_per_arm(0.05, 0.10)) == 434 or round(en.sends_per_arm(0.05, 0.10)) == 435
    assert 2200 < en.sends_per_arm(0.05, 0.07) < 2220
    assert 0.32 < en.detectable_rate(0.05, 30) < 0.34  # 30 vs 30 -> about 33%


def test_kpi_status_lines() -> None:
    assert en.kpi_status(8, 520, 55, d=D)["status"] == "insufficient_data"
    assert en.kpi_status(70, 4270, 55, d=D)["status"] == "pass"
    assert en.kpi_status(12, 2400, 55, d=D)["status"] == "fail"
    assert en.kpi_status(30, 1500, 55, d=D)["status"] == "inconclusive"


# ------------------------------------------------------------------------------------------- timing


@pytest.mark.parametrize(
    ("utc", "want_local"),
    [
        (datetime(2026, 11, 9, 8, 0, tzinfo=UTC), "2026-11-09 12:00"),  # Mon 12:00 -> now
        (datetime(2026, 11, 9, 3, 0, tzinfo=UTC), "2026-11-09 09:00"),  # Mon 07:00 -> 09:00
        (datetime(2026, 11, 12, 15, 0, tzinfo=UTC), "2026-11-13 09:00"),  # Thu 19:00 -> Fri 09:00
        (datetime(2026, 11, 13, 7, 0, tzinfo=UTC), "2026-11-13 11:00"),  # Fri 11:00 -> now
        (datetime(2026, 11, 13, 8, 0, tzinfo=UTC), "2026-11-16 09:00"),  # Fri 12:00 -> Mon (G6)
        (datetime(2026, 11, 14, 6, 0, tzinfo=UTC), "2026-11-16 09:00"),  # Sat -> Mon (G6)
        (datetime(2026, 11, 15, 6, 0, tzinfo=UTC), "2026-11-16 09:00"),  # Sun -> Mon (G6)
    ],
)
def test_first_touch_never_weekend_and_friday_only_before_1130(utc, want_local) -> None:
    got = en.first_touch_not_before(utc)
    assert got.strftime("%Y-%m-%d %H:%M") == want_local


def test_campaign_hours_move_the_first_touch_and_touch_dates() -> None:
    """Campaign limits (owner, 12 Dec 2026): the campaign's days and hours replace Mon-Fri 09:00-18:00."""
    from paralax.services.campaign_limits import channel_hours

    week = channel_hours("whatsapp", {"days": [0, 1, 2, 3, 4, 5, 6], "first": ["10:00", "20:00"]})
    sat = datetime(2026, 11, 14, 6, 0, tzinfo=UTC)  # Sat 10:00 Dubai
    assert en.first_touch_not_before(sat, hours=week).strftime("%Y-%m-%d %H:%M") == "2026-11-14 10:00"
    fri_noon = datetime(2026, 11, 13, 8, 0, tzinfo=UTC)  # Fri 12:00 Dubai: the Friday cut still applies
    assert en.first_touch_not_before(fri_noon, hours=week).strftime("%Y-%m-%d %H:%M") == "2026-11-14 10:00"
    seq = [
        {"day": 0, "channel": "whatsapp"},
        {"day": 1, "channel": "whatsapp"},
        {"day": 2, "channel": "email"},
    ]
    first = datetime(2026, 11, 13, 10, 0, tzinfo=UTC)  # a Friday
    dates = [t["not_before_date"] for t in en.touch_dates(seq, first, hours={"whatsapp": week})]
    assert dates == ["2026-11-13", "2026-11-14", "2026-11-16"]  # WhatsApp on Saturday; email keeps Mon-Fri
    assert [t["not_before_date"] for t in en.touch_dates(seq, first)] == [
        "2026-11-13",
        "2026-11-16",
        "2026-11-16",
    ]


# ------------------------------------------------------------------------------------------- sequence


def test_sequence_caps_whatsapp_at_two_and_linkedin_message_after_accept() -> None:
    p = person(mobile_whatsapp_live=True, email_verified=True, linkedin_profile_active=True)
    plan = en.plan_person(p, en.PlanInputs(switches=ON), D)
    seq = plan["sequence"]
    assert len(seq) == 7 and [t["day"] for t in seq] == [0, 1, 3, 5, 8, 12, 19]
    assert sum(t["channel"] == "whatsapp" for t in seq) == 2
    li = [t for t in seq if t["channel"] == "linkedin"]
    assert li[0]["linkedin_kind"] == "connection_note"
    assert all("after_accept" in t["condition"] for t in li[1:])
    assert all(t["needs_detail"] in en.NEEDS_DETAIL_VALUES for t in seq)
    assert all(seq[i]["channel"] != seq[i + 1]["channel"] for i in range(4))  # switch channel after silence


def test_whatsapp_only_person_gets_two_touches_flag_and_a_contact_finder_request() -> None:
    plan = en.plan_person(person(mobile_whatsapp_live=True), en.PlanInputs(switches=ON), D)
    assert [t["channel"] for t in plan["sequence"]] == ["whatsapp", "whatsapp"]
    assert plan["single_channel_flag"] and plan["handoffs"][0]["to"] == "contact_finder"


def test_wave_two_starts_three_days_later() -> None:
    p = person(mobile_whatsapp_live=True, email_verified=True)
    p.wave = 2
    assert en.plan_person(p, en.PlanInputs(switches=ON), D)["sequence"][0]["day"] == 3


def test_owner_senior_role_puts_the_personal_channel_before_email() -> None:
    p = person(email_verified=True, linkedin_profile_active=True)
    p.title = "Owner"
    assert en.plan_person(p, en.PlanInputs(switches=ON), D)["channels"][0] == "linkedin"


def test_proxy_evidence_order_wins_over_the_sop_table() -> None:
    p = person(mobile_whatsapp_live=True, email_verified=True)
    plan = en.plan_person(p, en.PlanInputs(switches=ON, preferred_order=["email"], evidence_level=2), D)
    assert plan["channels"] == ["email", "whatsapp"]


def test_inmail_only_for_priority_one_with_credits() -> None:
    p = person(email_verified=True, linkedin_profile_active=True)
    p.connection_request_suitable = False
    blocked = en.plan_person(p, en.PlanInputs(switches=ON, company_priority=2, inmail_blocks=[]), D)
    assert "linkedin" not in blocked["channels"]
    ok = en.plan_person(p, en.PlanInputs(switches=ON, company_priority=1, inmail_blocks=[]), D)
    li = [t for t in ok["sequence"] if t["channel"] == "linkedin"]
    assert len(li) == 1 and li[0]["linkedin_kind"] == "inmail"


def test_volume_never_above_capacity_and_asks_the_operator() -> None:
    v = en.volume_plan(
        "whatsapp",
        60,
        [{"account": "a", "healthy_per_day": 20}, {"account": "b", "healthy_per_day": 20}],
        None,
    )
    assert v["daily_volume_per_sender"] == {"a": 20, "b": 20} and v["schedule"] == "stretched"
    assert v["handoffs"][0] == {
        "to": "channel_operator",
        "ask": "capacity_review",
        "channel": "whatsapp",
        "extra_per_day": 20,
    }
    v = en.volume_plan("whatsapp", 10, [{"account": "a", "healthy_per_day": 20}], {"a": 5})
    assert v["daily_volume_per_sender"] == {"a": 5}


def test_forecast_arithmetic() -> None:
    priors = {
        "reply_rate": {"low": 0.0343, "base": 0.055, "high": 0.107},
        "positive_share": {"low": 0.30, "base": 0.50, "high": 0.70},
        "meeting_rate_of_positive": {"low": 0.15, "base": 0.25, "high": 0.35},
    }
    f = en.forecast("email", 1000, 3, priors, 0.0355, hourly_rate=None, d=D)
    want = {"low": 1.54, "base": 6.88, "high": 26.22}  # examples/good/g05 (26.215 rounds either way)
    assert all(f["meetings"][k] == pytest.approx(v, abs=0.011) for k, v in want.items())
    assert f["sending_cost_usd"] == 106.5 and f["meetings_needed_to_judge"] == 62
    assert f["people_needed_to_judge_at_base"] == 9019  # 62 / 0.006875 = 9018.2, rounded up
    assert all(i.get("source") or i["verified"] is False for i in f["cost"]["items"])
