"""Locked (owner, 2 Dec 2026: the LinkedIn account is permanent). Profile reads look like a person browsing:
none in testing mode unless the campaign opts in, weekdays 09:00-18:00 Dubai only, at most 3 people per
company a day, a pause between two reads; and a newly connected account warms up (10, 20, 35 actions a
day, then its full volume from day 21)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from paralax.db.models import KillSwitch
from paralax.orchestrator import linkedin_budget as lb
from tests.guardrails.builders import build_world

pytestmark = pytest.mark.guardrail
GAP = "Sales Navigator lead data has no tenure"


@pytest.fixture
def li(session, clock):
    w = build_world(session, clock, channel="linkedin")
    w.account.current_daily_volume = 200
    session.flush()
    return w


def _read(li):
    return lb.reserve_profile_read(
        li.session,
        agent="person_profiler",
        campaign_id=li.campaign.id,
        lead_id=li.lead.id,
        sn_gap=GAP,
        clock=li.clock,
    )


def _refused(li, reason: str) -> None:
    with pytest.raises(lb.ProfileReadRefused) as exc:
        _read(li)
    assert exc.value.reason == reason


def test_no_reads_in_testing_mode_unless_the_campaign_opts_in(li) -> None:
    li.session.add(KillSwitch(scope="go_live_hold", engaged=True, reason="testing"))
    li.session.flush()
    _refused(li, "testing_mode_no_reads")
    li.campaign.options = {**(li.campaign.options or {}), lb.READS_IN_TESTING_KEY: True}
    li.session.flush()
    assert _read(li) is not None


@pytest.mark.parametrize(
    "at",
    [
        datetime(2026, 11, 14, 8, 0, tzinfo=UTC),  # Saturday 12:00 Dubai
        datetime(2026, 11, 15, 8, 0, tzinfo=UTC),  # Sunday 12:00 Dubai
        datetime(2026, 11, 9, 4, 30, tzinfo=UTC),  # Monday 08:30 Dubai
        datetime(2026, 11, 9, 14, 0, tzinfo=UTC),  # Monday 18:00 Dubai
    ],
)
def test_no_reads_outside_weekday_working_hours(li, at) -> None:
    li.clock.set(at)
    _refused(li, "outside_reading_hours")


def test_at_most_three_people_per_company_a_day(li, monkeypatch) -> None:
    from paralax.db.models import AccountAction

    for _ in range(3):
        li.session.add(
            AccountAction(
                sending_account_id=li.account.id,
                kind="profile_read",
                status="done",
                agent="person_profiler",
                campaign_id=li.campaign.id,
                lead_id=li.lead.id,
                occurred_at=li.clock.now() - timedelta(minutes=30),
            )
        )
    li.session.flush()
    _refused(li, "company_daily_read_cap")


def test_two_reads_are_spaced(li, monkeypatch) -> None:
    waits: list[float] = []
    monkeypatch.setattr(lb, "_sleep", waits.append)
    _read(li)
    _read(li)
    assert len(waits) == 1 and 30.0 <= waits[0] <= 90.0


def test_a_new_account_warms_up(li) -> None:
    acc = li.account
    acc.current_daily_volume = 60
    start = li.clock.now()
    acc.health = {**(acc.health or {}), lb.WARMUP_KEY: start.isoformat()}
    assert lb.daily_cap(acc, start) == 10
    assert lb.daily_cap(acc, start + timedelta(days=8)) == 20
    assert lb.daily_cap(acc, start + timedelta(days=15)) == 35
    assert lb.daily_cap(acc, start + timedelta(days=21)) == 60
    acc.health = {}
    assert lb.daily_cap(acc, start) == 60  # an account without the marker (older test worlds): no ramp


def test_the_acceptance_rate_is_measured_from_our_own_invitations(li) -> None:
    from paralax.orchestrator.account_health import linkedin_acceptance, refresh_linkedin_acceptance

    m = li.message
    m.linkedin_kind, m.status, m.sending_account_id = "connection_note", "sent", li.account.id
    m.contact_point_id = li.cp.id
    m.sent_at = li.clock.now() - timedelta(days=10)
    li.session.flush()
    refresh_linkedin_acceptance(li.session, li.account, li.clock.now())
    assert linkedin_acceptance(li.account) == (0, 1)
    li.cp.linkedin_connected_at = li.clock.now() - timedelta(days=5)
    li.session.flush()
    refresh_linkedin_acceptance(li.session, li.account, li.clock.now())
    assert linkedin_acceptance(li.account) == (1, 1)
