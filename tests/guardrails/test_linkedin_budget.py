"""LinkedIn account budget (owner decision 2026-11-09, CO-057 replaced): one Sales Navigator account sends and
reads; reads are capped at 50 a day per account, shared by three agents, inside one daily activity budget;
Sales Navigator first; approved targets only; wait at the cap; a Gate 4 Apify proposal after 24 hours."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from paralax.adapters.capabilities.linkedin_profile import BudgetedProfileReader
from paralax.adapters.impl._common import AdapterNotConfigured
from paralax.adapters.registry import _owner_switch_blocks, get_adapter
from paralax.db.models import AccountAction, AccountPool, Approval, Decision, KillSwitch, SendingAccount
from paralax.domain.suppression import suppress_person_everywhere
from paralax.orchestrator import linkedin_budget as lb
from paralax.orchestrator.pools import headroom
from tests.guardrails.builders import build_world

pytestmark = pytest.mark.guardrail

GAP = "Sales Navigator shows no tenure or recent activity for this person"


@pytest.fixture(autouse=True)
def _one_company_many_reads(monkeypatch):
    """These tests read many people at ONE company to exercise the 50-a-day cap and the shared budget; the
    3-per-company-a-day rule (2 Dec 2026) is tested on its own in test_linkedin_read_rules.py."""
    monkeypatch.setattr(lb, "READS_PER_COMPANY_PER_DAY", 10**6)


@pytest.fixture
def li(session, clock):
    w = build_world(session, clock, channel="linkedin")
    w.account.current_daily_volume = 200  # budget large enough that the read cap is what binds
    session.flush()
    return w


def _read(li, agent: str = "person_profiler", *, lead=None, gap: str = GAP):
    return lb.reserve_profile_read(
        li.session,
        agent=agent,
        campaign_id=li.campaign.id,
        lead_id=(lead or li.lead).id,
        sn_gap=gap,
        clock=li.clock,
    )


def _refused(li, reason: str, **kw) -> None:
    with pytest.raises(lb.ProfileReadRefused) as exc:
        _read(li, **kw)
    assert exc.value.reason == reason


def test_cap_is_fifty_and_shared_by_three_agents() -> None:
    assert lb.PROFILE_READ_DAILY_CAP == 50
    assert {"buyer_mapper", "contact_finder", "person_profiler"} == lb.READING_AGENTS


def test_fifty_first_read_is_refused_and_waits(li) -> None:
    for _ in range(50):
        assert _read(li).id == li.account.id
    _refused(li, "daily_read_cap_reached")
    deferred = li.session.scalars(select(AccountAction).where(AccountAction.status == "deferred")).all()
    assert len(deferred) == 1 and deferred[0].sending_account_id is None
    assert lb.reads_today(li.session, li.account, li.now) == 50


def test_cap_is_shared_across_the_three_agents(li) -> None:
    for agent, n in (("buyer_mapper", 20), ("contact_finder", 20), ("person_profiler", 10)):
        for _ in range(n):
            _read(li, agent)
    for agent in lb.READING_AGENTS:
        _refused(li, "daily_read_cap_reached", agent=agent)


def test_cap_resets_on_the_accounts_next_day(li) -> None:
    for _ in range(50):
        _read(li)
    _refused(li, "daily_read_cap_reached")
    # 12:00 Dubai -> 09:00 next day Dubai (the cap is per Dubai day; reads only in working hours: 2 Dec 2026)
    li.clock.advance(hours=21)
    assert _read(li).id == li.account.id


def test_reads_count_inside_the_one_daily_budget(li) -> None:
    li.account.current_daily_volume = 25
    li.session.flush()
    report = li.run(linkedin_connected=True)
    assert not any(b.reason.startswith("health:daily_") for b in report.blocks)
    for _ in range(25):
        _read(li)
    _refused(li, "daily_activity_budget_reached")  # budget binds before the 50-read cap
    report = li.run(linkedin_connected=True)
    assert any(b.reason == "health:daily_activity_budget_exhausted" for b in report.blocks)
    assert headroom(li.session, li.account, li.now) == 0


def test_sales_navigator_first(li) -> None:
    _refused(li, "sales_navigator_first", gap="   ")


def test_only_reading_agents_may_read(li) -> None:
    _refused(li, "agent_may_not_read_profiles", agent="copywriter")


def test_only_approved_targets_who_will_be_messaged(li) -> None:
    li.cc.in_approved_target_list = False
    li.session.flush()
    _refused(li, "company_not_in_approved_target_list")
    li.cc.in_approved_target_list = True
    li.lead.state = "do_not_contact"
    li.session.flush()
    _refused(li, "lead_will_not_be_messaged")


def test_suppressed_person_is_never_read(li) -> None:
    suppress_person_everywhere(li.session, person_id=li.person.id, reason="stop", clock=li.clock)
    li.session.flush()
    _refused(li, "suppressed")


def test_campaign_switch_off_refuses_reads(li) -> None:
    li.campaign.options = {"linkedin_profile_reading": False}
    li.session.flush()
    _refused(li, "linkedin_profile_reading_off")


def test_resting_or_kill_switched_account_is_not_a_cap_wait(li) -> None:
    li.session.add(KillSwitch(scope="channel", scope_ref="linkedin", engaged=True, reason="test"))
    li.session.flush()
    _refused(li, "no_usable_reading_account")
    assert li.session.scalars(select(AccountAction)).first() is None  # nothing deferred


def test_registry_wraps_every_profile_reader(li) -> None:
    reader = get_adapter("linkedin_profile", campaign_id=li.campaign.id, session=li.session, clock=li.clock)
    assert isinstance(reader, BudgetedProfileReader)
    for _ in range(50):
        reader.read_profile(
            "linkedin.com/in/ferashaddad", agent="contact_finder", lead_id=li.lead.id, sn_gap=GAP
        )
    assert len(reader.inner.calls) == 50
    with pytest.raises(lb.ProfileReadRefused):
        reader.read_profile(
            "linkedin.com/in/ferashaddad", agent="contact_finder", lead_id=li.lead.id, sn_gap=GAP
        )
    assert len(reader.inner.calls) == 50  # the 51st never reached the provider


def test_profile_reader_needs_a_campaign(li) -> None:
    with pytest.raises(AdapterNotConfigured):
        get_adapter("linkedin_profile", session=li.session, clock=li.clock)


def test_apify_fallback_needs_an_approved_decision(li) -> None:
    reason = _owner_switch_blocks("linkedin_profile", "apify", campaign_id=li.campaign.id, session=li.session)
    assert reason and "apify_fallback" in reason
    assert (
        _owner_switch_blocks("linkedin_profile", "fake", campaign_id=li.campaign.id, session=li.session)
        is None
    )


def test_blocked_over_24_hours_raises_one_apify_proposal(li) -> None:
    for _ in range(50):
        _read(li)
    _refused(li, "daily_read_cap_reached")
    assert lb.review_blocked_reads(li.session, campaign_id=li.campaign.id, clock=li.clock) is None

    li.clock.advance(hours=23)
    assert lb.review_all_blocked_reads(li.session, li.clock) == 0

    li.clock.advance(hours=2)  # 25 hours blocked
    assert lb.review_all_blocked_reads(li.session, li.clock) == 1
    d = li.session.scalars(select(Decision).where(Decision.default_key == lb.APIFY_FALLBACK_KEY)).one()
    assert d.status == "pending" and d.campaign_id == li.campaign.id and d.scope_type == "campaign"
    assert li.session.get(Approval, d.approval_id).kind == "decision"
    assert lb.review_all_blocked_reads(li.session, li.clock) == 0  # one proposal, not one per tick

    # still refused until a human approves it
    assert _owner_switch_blocks("linkedin_profile", "apify", campaign_id=li.campaign.id, session=li.session)
    d.status = "approved"
    li.session.flush()
    assert (
        _owner_switch_blocks("linkedin_profile", "apify", campaign_id=li.campaign.id, session=li.session)
        is None
    )


def test_a_read_that_goes_through_resets_the_24_hour_clock(li) -> None:
    for _ in range(50):
        _read(li)
    _refused(li, "daily_read_cap_reached")
    li.clock.advance(hours=21)  # next Dubai day, 09:00 (reads only in working hours): the cap frees up
    _read(li)
    li.clock.advance(hours=12)
    assert lb.blocked_since(li.session, li.campaign.id) is None
    assert lb.review_all_blocked_reads(li.session, li.clock) == 0


def test_a_second_real_account_set_to_read_takes_the_reads_and_never_sends(li) -> None:
    reader = SendingAccount(
        pool_id=li.pool.id,
        channel="linkedin",
        provider="fake",
        address="linkedin.com/in/teammate",
        display_name="Team member",
        status="active",
        current_daily_volume=100,
        timezone="Asia/Dubai",
        config={"roles": ["read"]},
    )
    li.session.add(reader)
    li.session.flush()
    assert _read(li).id == reader.id
    assert headroom(li.session, reader, li.now) == 0
    li.message.sending_account_id = reader.id
    report = li.run(linkedin_connected=True)
    assert any(b.reason == "health:account_not_for_sending" for b in report.blocks)


def test_paused_pool_account_cannot_read(li) -> None:
    li.session.get(AccountPool, li.pool.id).status = "paused_for_review"
    li.session.flush()
    _refused(li, "no_usable_reading_account")


def test_inmail_only_for_priority_one_with_credits(li) -> None:
    acc, lead = li.account, li.lead
    assert lb.inmail_blocks(li.session, account=acc, lead=lead, connection_request_suitable=False) == [
        "inmail:credit_balance_unknown"
    ]
    acc.platform_limit = {
        "inmail_credits": {"balance": 0, "monthly_allowance": 50, "renews_at": "2026-12-01"}
    }
    assert "inmail:no_credits_left" in lb.inmail_blocks(
        li.session, account=acc, lead=lead, connection_request_suitable=False
    )
    acc.platform_limit = {
        "inmail_credits": {"balance": 3, "monthly_allowance": 50, "renews_at": "2026-12-01"}
    }
    assert lb.inmail_blocks(li.session, account=acc, lead=lead, connection_request_suitable=False) == []
    assert "inmail:connection_request_suitable" in lb.inmail_blocks(
        li.session, account=acc, lead=lead, connection_request_suitable=True
    )
    li.cc.priority = 2
    li.session.flush()
    assert "inmail:priority_1_only" in lb.inmail_blocks(
        li.session, account=acc, lead=lead, connection_request_suitable=False
    )
    assert lb.inmail_plan(acc, 5) == {
        "balance": 3,
        "monthly_allowance": 50,
        "renews_at": "2026-12-01",
        "can_send": 3,
        "short_by": 2,
    }


def test_sales_navigator_searches_use_the_budget_not_the_read_cap(li) -> None:
    li.account.current_daily_volume = 10
    li.session.flush()
    for _ in range(10):
        lb.reserve_sn_search(li.session, agent="buyer_mapper", campaign_id=li.campaign.id, clock=li.clock)
    with pytest.raises(lb.ProfileReadRefused) as exc:
        lb.reserve_sn_search(li.session, agent="buyer_mapper", campaign_id=li.campaign.id, clock=li.clock)
    assert exc.value.reason == "daily_activity_budget_reached"
    assert lb.reads_today(li.session, li.account, li.now) == 0


def test_send_gate_blocks_inmail_outside_the_rules(li) -> None:
    def reasons(**extras):
        return {b.reason for b in li.run(linkedin_kind="inmail", **extras).blocks}

    assert "health:inmail:connection_request_suitable" in reasons()  # must say a connection won't do
    assert "health:inmail:credit_balance_unknown" in reasons(connection_request_suitable=False)
    li.account.platform_limit = {"inmail_credits": {"balance": 4, "monthly_allowance": 50}}
    li.session.flush()
    assert not any(r.startswith("health:inmail") for r in reasons(connection_request_suitable=False))
    li.cc.priority = 2
    li.session.flush()
    assert "health:inmail:priority_1_only" in reasons(connection_request_suitable=False)


def test_invite_caps_come_from_the_account(li) -> None:
    """Owner, 12 Dec 2026 (campaign-limits design): the invites a day / a week / waiting are the account's
    settings; unset = the UAE pack's 25 / 80 / 150."""
    from datetime import timedelta

    for i in range(85):
        m = li.add_sent(sent_at=li.now - timedelta(days=1 + i % 5), channel="linkedin")
        m.linkedin_kind = "connection_note"
    li.session.flush()
    assert lb.invites_left(li.session, li.account, li.now) == 0  # the default 80 a week
    li.account.config = {**(li.account.config or {}), "limits": {"invites_per_week": 100}}
    li.session.flush()
    assert lb.invites_left(li.session, li.account, li.now) == 15
    own = {"invites_per_week": 100, "invites_per_day": 4}
    li.account.config = {**(li.account.config or {}), "limits": own}
    li.session.flush()
    assert lb.invites_left(li.session, li.account, li.now) == 4
