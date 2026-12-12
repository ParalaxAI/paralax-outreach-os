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


def test_only_the_owner_skips_the_warm_up_and_only_up_to_50_actions(li) -> None:
    """Owner, 12 Dec 2026: an account already in use on LinkedIn may skip the warm-up; nothing else
    changes."""
    from paralax.services.account_controls import ControlRefused, mark_linkedin_warmed_up

    acc = li.account
    start = li.clock.now()
    acc.health = {**(acc.health or {}), lb.WARMUP_KEY: start.isoformat()}
    assert lb.in_warmup(acc, start) and lb.daily_cap(acc, start) == 10
    with pytest.raises(ControlRefused):
        mark_linkedin_warmed_up(li.session, acc, user_id="owner", daily_actions=51, clock=li.clock)
    mark_linkedin_warmed_up(li.session, acc, user_id="owner", daily_actions=50, clock=li.clock)
    assert not lb.in_warmup(acc, start) and lb.daily_cap(acc, start) == 50
    # the invite caps are untouched: 80 in 7 days and 150 waiting come from the UAE pack, not the budget
    from paralax.compliance.base import get_pack

    rules = get_pack("AE").rules["linkedin"]
    assert rules["owner_invites_per_week"] == 80 and rules["owner_pending_invites_max"] == 150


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


# --- Sending limits as account and campaign settings (owner, 12 Dec 2026; campaign-limits design) ---


def test_full_mode_has_no_ramp(li) -> None:
    acc = li.account
    start = li.clock.now()
    acc.health = {**(acc.health or {}), lb.WARMUP_KEY: start.isoformat()}
    acc.config = {**(acc.config or {}), "limits": {"mode": "full", "daily_actions": 50}}
    assert not lb.in_warmup(acc, start)
    assert lb.daily_cap(acc, start) == 50


def test_warmup_mode_ramps_the_account_value(li) -> None:
    acc = li.account
    start = li.clock.now()
    acc.health = {**(acc.health or {}), lb.WARMUP_KEY: start.isoformat()}
    acc.config = {**(acc.config or {}), "limits": {"mode": "warmup", "daily_actions": 50}}
    assert lb.in_warmup(acc, start) and lb.daily_cap(acc, start) == 10
    assert lb.daily_cap(acc, start + timedelta(days=21)) == 50


def test_a_throttled_account_keeps_the_lower_number(li) -> None:
    acc = li.account
    start = li.clock.now()
    acc.current_daily_volume = 12
    acc.health = {**(acc.health or {}), lb.WARMUP_KEY: start.isoformat(), "state": "throttled"}
    acc.config = {**(acc.config or {}), "limits": {"mode": "full", "daily_actions": 50}}
    assert lb.daily_cap(acc, start) == 12


def test_profile_reads_a_day_come_from_the_account(li) -> None:
    li.account.config = {**(li.account.config or {}), "limits": {"profile_reads_per_day": 0}}
    li.session.flush()
    _refused(li, "daily_read_cap_reached")


def test_company_reads_count_across_campaigns(li) -> None:
    """Owner, 12 Dec 2026: counts shared across campaigns. Reads of the same company through another
    campaign count towards the company's people a day."""
    from paralax.db.models import AccountAction, Campaign, CampaignCompany, Lead

    other = Campaign(name="Another campaign", status="active", timezone="Asia/Dubai", target_countries=["AE"])
    li.session.add(other)
    li.session.flush()
    occ = CampaignCompany(
        campaign_id=other.id,
        company_id=li.cc.company_id,
        priority=1,
        in_approved_target_list=True,
        status="qualified",
    )
    li.session.add(occ)
    li.session.flush()
    olead = Lead(campaign_id=other.id, person_id=li.person.id, campaign_company_id=occ.id, state="new")
    li.session.add(olead)
    li.session.flush()
    for _ in range(3):
        li.session.add(
            AccountAction(
                sending_account_id=li.account.id,
                kind="profile_read",
                status="done",
                agent="person_profiler",
                campaign_id=other.id,
                lead_id=olead.id,
                occurred_at=li.clock.now() - timedelta(minutes=30),
            )
        )
    li.session.flush()
    _refused(li, "company_daily_read_cap")


def test_reads_per_company_come_from_the_account(li) -> None:
    from paralax.db.models import AccountAction

    li.account.config = {**(li.account.config or {}), "limits": {"reads_per_company_per_day": 4}}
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
    assert _read(li) is not None
    _refused(li, "company_daily_read_cap")


def test_campaign_read_hours(li) -> None:
    li.clock.set(datetime(2026, 11, 14, 8, 0, tzinfo=UTC))  # Saturday 12:00 Dubai
    _refused(li, "outside_reading_hours")
    li.campaign.options = {**(li.campaign.options or {}), "limits": {"read_days": [0, 1, 2, 3, 4, 5, 6]}}
    li.session.flush()
    assert _read(li) is not None


def test_campaign_read_gap(li, monkeypatch) -> None:
    waits: list[float] = []
    monkeypatch.setattr(lb, "_sleep", waits.append)
    li.campaign.options = {**(li.campaign.options or {}), "limits": {"read_gap_seconds": [200, 200]}}
    li.session.flush()
    _read(li)
    _read(li)
    assert waits == [200.0]
