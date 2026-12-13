"""The sending-limits resolver: unset = today's values, owner values win, no ceilings, legal floor holds."""

from __future__ import annotations

from dataclasses import fields
from datetime import UTC, datetime, time, timedelta
from typing import Any

import pytest

from paralax.db.models import Campaign, SendingAccount
from paralax.orchestrator.linkedin_budget import WARMUP_KEY, WARMUP_WAIVED_KEY
from paralax.services import campaign_limits as cl

NOW = datetime(2026, 11, 9, 8, 0, tzinfo=UTC)  # Monday, as FrozenClock


def _account(channel: str = "linkedin", **kw: Any) -> SendingAccount:
    base: dict[str, Any] = {
        "channel": channel,
        "provider": "fake",
        "address": f"{channel}-1",
        "current_daily_volume": 60,
        "config": {},
        "health": {},
        "prewarmed": False,
        "timezone": "Asia/Dubai",
    }
    base.update(kw)
    return SendingAccount(**base)


def _campaign(limits: dict[str, Any] | None = None) -> Campaign:
    return Campaign(name="c", options={} if limits is None else {cl.CAMPAIGN_KEY: limits})


def test_unset_equals_today() -> None:
    acc = cl.account_limits(_account(health={WARMUP_KEY: NOW.isoformat()}), NOW)
    assert acc.mode == "warmup"
    assert acc.invites_per_day == 25
    assert acc.invites_per_week == 80
    assert acc.pending_max == 150
    assert acc.profile_reads_per_day == 50
    assert acc.reads_per_company_per_day == 3
    assert acc.daily_actions == 60
    assert acc.whatsapp_new_chats_per_day is None
    assert acc.min_gap_seconds == 120
    assert acc.throttled is False

    camp = cl.campaign_limits(_campaign())
    assert camp == cl.campaign_limits(None)
    for ch in ("whatsapp", "linkedin"):
        h = camp.hours[ch]
        assert h.days == frozenset({0, 1, 2, 3, 4})
        assert h.first == (time(9, 0), time(18, 0))
        assert h.friday_end == time(11, 30)
        assert h.reply == (time(9, 0), time(21, 0))
    assert camp.hours["email"].days == frozenset(range(7))
    assert camp.whatsapp_per_person_day == 1
    assert camp.whatsapp_per_person_week == 2
    assert camp.whatsapp_max_unanswered == 2
    assert camp.linkedin_max_unanswered == 1
    assert camp.gaps["linkedin_invite"] == (180, 600)
    assert camp.gaps["linkedin_message"] == (120, 360)
    assert camp.gaps["whatsapp"] == (180, 720)
    assert camp.gaps["email"] == (0, 0)
    assert camp.read_days == frozenset({0, 1, 2, 3, 4})
    assert camp.read_hours == (time(9, 0), time(18, 0))
    assert camp.read_gap_seconds == (30, 90)

    assert cl.account_limits(_account("whatsapp"), NOW).min_gap_seconds == 20


def test_mode_default() -> None:
    li = _account
    assert cl.account_limits(li(), NOW).mode == "full"  # no warm-up start recorded
    assert (
        cl.account_limits(li(health={WARMUP_KEY: (NOW - timedelta(days=21)).isoformat()}), NOW).mode == "full"
    )
    assert cl.account_limits(li(health={WARMUP_KEY: (NOW - timedelta(days=20)).isoformat()}), NOW).mode == (
        "warmup"
    )
    waived = {WARMUP_KEY: NOW.isoformat(), WARMUP_WAIVED_KEY: {"at": NOW.isoformat(), "by": "u"}}
    assert cl.account_limits(li(health=waived), NOW).mode == "full"

    assert cl.account_limits(_account("whatsapp"), NOW).mode == "warmup"
    assert cl.account_limits(_account("whatsapp", prewarmed=True), NOW).mode == "full"
    assert cl.account_limits(_account("whatsapp", approved_raise_decision_id="d1"), NOW).mode == "full"

    later = (NOW + timedelta(days=5)).date().isoformat()
    earlier = (NOW - timedelta(days=1)).date().isoformat()
    assert cl.account_limits(_account("email", config={"cold_sends_from": later}), NOW).mode == "warmup"
    assert cl.account_limits(_account("email", config={"cold_sends_from": earlier}), NOW).mode == "full"
    assert cl.account_limits(_account("email"), NOW).mode == "full"

    # the stored mode overrides every default
    assert (
        cl.account_limits(
            li(health={WARMUP_KEY: NOW.isoformat()}, config={"limits": {"mode": "full"}}), NOW
        ).mode
        == "full"
    )
    assert cl.account_limits(
        _account("whatsapp", prewarmed=True, config={"limits": {"mode": "warmup"}}), NOW
    ).mode == ("warmup")
    assert (
        cl.account_limits(
            _account("email", config={"cold_sends_from": later, "limits": {"mode": "full"}}), NOW
        ).mode
        == "full"
    )


def test_empty_means_default_zero_means_none() -> None:
    assert (
        cl.account_limits(_account(config={"limits": {"invites_per_day": None}}), NOW).invites_per_day == 25
    )
    assert cl.account_limits(_account(config={"limits": {"invites_per_day": ""}}), NOW).invites_per_day == 25
    assert cl.account_limits(_account(config={"limits": {"invites_per_day": 0}}), NOW).invites_per_day == 0
    assert cl.account_limits(_account(config={"limits": {"invites_per_day": 40}}), NOW).invites_per_day == 40
    assert cl.account_limits(_account(config={"limits": {"daily_actions": 0}}), NOW).daily_actions == 0
    camp = cl.campaign_limits(_campaign({"whatsapp_per_person_day": None, "whatsapp_per_person_week": 0}))
    assert camp.whatsapp_per_person_day == 1
    assert camp.whatsapp_per_person_week == 0


def test_campaign_values_override_defaults() -> None:
    camp = cl.campaign_limits(
        _campaign(
            {
                "hours": {"whatsapp": {"days": [0, 1, 2, 3, 4, 5, 6], "first": ["08:30", "20:00"]}},
                "gaps": {"whatsapp": [60, 90]},
                "read_days": [5, 6],
            }
        )
    )
    wa = camp.hours["whatsapp"]
    assert wa.days == frozenset(range(7))
    assert wa.first == (time(8, 30), time(20, 0))
    assert wa.friday_end == time(11, 30)  # not set: the default
    assert camp.hours["linkedin"] == cl.campaign_limits(None).hours["linkedin"]
    assert camp.gaps["whatsapp"] == (60, 90)
    assert camp.read_days == frozenset({5, 6})


def test_stored_hours_are_held_inside_the_legal_floor() -> None:
    camp = cl.campaign_limits(_campaign({"hours": {"whatsapp": {"first": ["06:00", "23:00"]}}}))
    assert camp.hours["whatsapp"].first == (cl.LEGAL_EARLIEST, cl.LEGAL_LATEST)


def test_hours_outside_legal_floor_are_refused() -> None:
    def errors(first: list[str]) -> dict[str, str]:
        return cl.check_campaign_values({"hours": {"whatsapp": {"first": first}}})

    assert "hours.whatsapp.first" in errors(["07:30", "18:00"])
    assert "hours.whatsapp.first" in errors(["09:00", "21:30"])
    assert "hours.whatsapp.first" in errors(["18:00", "09:00"])
    assert errors(["08:00", "21:00"]) == {}
    assert "hours.linkedin.reply" in cl.check_campaign_values(
        {"hours": {"linkedin": {"reply": ["07:00", "20:00"]}}}
    )


def test_other_campaign_value_checks() -> None:
    assert cl.check_campaign_values({"gaps": {"whatsapp": [90, 60]}}) == {
        "gaps.whatsapp": "Enter a shortest and a longest gap in seconds, shortest first."
    }
    assert "whatsapp_per_person_day" in cl.check_campaign_values({"whatsapp_per_person_day": -1})
    assert "hours.whatsapp.days" in cl.check_campaign_values({"hours": {"whatsapp": {"days": [7]}}})
    assert "hours.email.holidays" in cl.check_campaign_values({"hours": {"email": {"holidays": ["13-01"]}}})
    assert "bogus" in cl.check_campaign_values({"bogus": 1})
    assert (
        cl.check_campaign_values(
            {
                "whatsapp_per_person_day": 5,
                "hours": {"linkedin": {"days": [0, 6], "friday_end": "none", "holidays": ["01-01"]}},
                "read_hours": ["07:00", "22:00"],
                "read_gap_seconds": [10, 20],
                "gaps": {"linkedin_invite": None},
            }
        )
        == {}
    )


def test_no_ceiling_only_warnings() -> None:
    assert cl.check_account_values("linkedin", {"invites_per_week": 500}) == {}
    acc = cl.account_limits(_account(config={"limits": {"invites_per_week": 500}}), NOW)
    assert acc.invites_per_week == 500
    lines = cl.warnings_for("linkedin", acc, None, account_age_days=None)
    assert any("100" in line for line in lines)
    assert cl.warnings_for("linkedin", cl.account_limits(_account(), NOW), None, account_age_days=None) == []


def test_account_value_checks() -> None:
    assert "mode" in cl.check_account_values("linkedin", {"mode": "fast"})
    assert "invites_per_day" in cl.check_account_values("linkedin", {"invites_per_day": "a lot"})
    assert "invites_per_day" in cl.check_account_values("whatsapp", {"invites_per_day": 5})
    assert "min_gap_seconds" in cl.check_account_values("email", {"min_gap_seconds": -1})
    assert cl.check_account_values("whatsapp", {"mode": "full", "whatsapp_new_chats_per_day": 80}) == {}
    assert cl.check_account_values("email", {"email_per_inbox_per_day": None}) == {}


def test_warnings_for_danger_lines() -> None:
    camp = cl.campaign_limits(
        _campaign(
            {
                "hours": {
                    "whatsapp": {"days": list(range(7)), "first": ["08:00", "20:00"], "friday_end": "none"}
                },
                "whatsapp_per_person_day": 2,
                "whatsapp_per_person_week": 3,
                "gaps": {"whatsapp": [10, 30]},
            }
        )
    )
    acc = cl.account_limits(
        _account("whatsapp", config={"limits": {"mode": "full", "whatsapp_new_chats_per_day": 80}}), NOW
    )
    lines = cl.warnings_for("whatsapp", acc, camp, account_age_days=3)
    text = "\n".join(lines)
    for needle in (
        "Saturday",
        "56/2024",
        "Friday",
        "a day to one person",
        "a week to one person",
        "80",
        "3 days",
    ):
        assert needle in text, needle
    assert cl.warnings_for("whatsapp", None, cl.campaign_limits(None), account_age_days=None) == []
    assert (
        cl.warnings_for("email", None, cl.campaign_limits(None), account_age_days=None) == []
    )  # weekend email ok


def test_a_throttled_account_is_flagged() -> None:
    assert cl.account_limits(_account(health={"state": "throttled"}), NOW).throttled is True
    assert cl.account_limits(_account(rested_until=NOW + timedelta(hours=1)), NOW).throttled is True
    assert cl.account_limits(
        _account(rested_until=(NOW + timedelta(hours=1)).replace(tzinfo=None)), NOW
    ).throttled
    assert cl.account_limits(_account(rested_until=NOW - timedelta(hours=1)), NOW).throttled is False


@pytest.mark.parametrize("mode", ["warmup", "full"])
def test_recommended_covers_every_field(mode: str) -> None:
    numeric = {f.name for f in fields(cl.AccountLimits)} - {"mode", "throttled"}
    assert set(cl.ACCOUNT_FIELDS["linkedin"]) <= numeric
    rec = cl.RECOMMENDED[("linkedin", mode)]  # type: ignore[index]
    for name in cl.ACCOUNT_FIELDS["linkedin"]:
        assert name in rec, name
    for channel in ("whatsapp", "email"):
        for name in cl.ACCOUNT_FIELDS[channel]:
            if name != "daily_actions":
                assert name in cl.RECOMMENDED[(channel, mode)], (channel, name)  # type: ignore[index]
    # every account field belongs to some channel
    assert numeric == {n for names in cl.ACCOUNT_FIELDS.values() for n in names}


def test_whatsapp_full_new_chats_lift_the_unset_daily_actions() -> None:
    """Final review, Important 1: the owner's new chats a day is never silently capped by the daily volume."""
    from paralax.services import limits_form as lf

    wa = _account("whatsapp", current_daily_volume=15)
    assert cl.account_limits(wa, NOW).daily_actions == 15  # unset: today's figure
    wa.config = {cl.ACCOUNT_KEY: {"mode": "full", "whatsapp_new_chats_per_day": 40}}
    assert cl.account_limits(wa, NOW).daily_actions == 40
    wa.config = {cl.ACCOUNT_KEY: {"mode": "warmup", "whatsapp_new_chats_per_day": 40}}
    assert cl.account_limits(wa, NOW).daily_actions == 15  # warm-up: the ramp, unchanged
    wa.config = {cl.ACCOUNT_KEY: {"mode": "full", "whatsapp_new_chats_per_day": 10}}
    assert cl.account_limits(wa, NOW).daily_actions == 15  # never below the volume
    # "Use recommended" in full sending fills actions a day at or above the new chats a day
    rec = lf.recommended_account_inputs(_account("whatsapp", current_daily_volume=15), "full", NOW)
    assert int(rec["daily_actions"]) >= int(rec["whatsapp_new_chats_per_day"])
    # both set by the owner, new chats above actions: a warning names the gap
    wa.config = {cl.ACCOUNT_KEY: {"mode": "full", "whatsapp_new_chats_per_day": 40, "daily_actions": 25}}
    assert any("40 new chats a day is more than" in w for w in lf.account_warnings(wa, NOW))
    wa.config = {cl.ACCOUNT_KEY: {"mode": "full", "whatsapp_new_chats_per_day": 40}}
    assert not any("is more than" in w for w in lf.account_warnings(wa, NOW))


def test_recommended_hours_are_read_only() -> None:
    hours = cl.RECOMMENDED[("whatsapp", "full")]["hours"]  # type: ignore[index]
    with pytest.raises(TypeError):
        hours["first"] = ("07:00", "23:00")  # type: ignore[index]
    assert cl.RECOMMENDED[("email", "full")]["hours"]["days"] == (0, 1, 2, 3, 4, 5, 6)  # type: ignore[index]
