"""Account health (Channel Operator playbook): provider status, throttling by halving, resting, the pool pause
on a complaint spike, bans; no raise proposals (owner, 12 Dec 2026: the campaign/account value is the raise),
while a raise approved before still applies."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from paralax.adapters.capabilities.chat import AccountHealth
from paralax.adapters.impl.chat_fake import FakeChatProvider
from paralax.db.models import Alert, Decision, Event, HumanTask, Message
from paralax.orchestrator import account_health as ah
from paralax.orchestrator.pools import choose_account, headroom
from tests.guardrails.builders import build_world

pytestmark = pytest.mark.guardrail

REF = "unipile-acc-ronit"


def _world(session, clock, channel="email", volume=25):
    w = build_world(session, clock, channel=channel)
    w.account.provider_account_ref = REF
    w.account.current_daily_volume = volume
    w.account.default_daily_volume = 25
    session.flush()
    return w


def _sends(w, n, *, status="sent", hours_ago=2, first_touch=False):
    for _ in range(n):
        w.session.add(
            Message(
                lead_id=w.lead.id,
                channel=w.channel,
                direction="out",
                sending_account_id=w.account.id,
                status=status,
                sent_at=w.now - timedelta(hours=hours_ago),
                is_first_touch=first_touch,
            )
        )
    w.session.flush()


def _check(w, sender=None):
    return ah.check_all(w.session, w.clock, sender_for=lambda acc: sender)


def _alerts(session, kind):
    return list(session.scalars(select(Alert).where(Alert.kind == kind)))


# ----------------------------------------------------------------------------- provider status


@pytest.mark.parametrize("source_status", ["CREDENTIALS", "STOPPED"])
def test_disconnected_account_is_paused_with_critical_alert(session, clock, source_status) -> None:
    w = _world(session, clock, channel="whatsapp")
    fake = FakeChatProvider(channel="whatsapp")
    fake.add_account(REF, source_status)
    res = _check(w, fake)
    assert res["paused"] == 1
    assert w.account.status == "paused"
    [alert] = _alerts(session, "account_disconnected")
    assert alert.severity == "critical"
    assert headroom(session, w.account, clock.now()) == 0
    _check(w, fake)  # repeated checks group into the same alert
    assert len(_alerts(session, "account_disconnected")) == 1


def test_explicit_disconnected_status_pauses(session, clock) -> None:
    w = _world(session, clock, channel="linkedin")

    class Sender:
        def account_status(self, ref):
            return AccountHealth(status="disconnected", reason="session expired")

    _check(w, Sender())
    assert w.account.status == "paused"
    assert _alerts(session, "account_disconnected")[0].severity == "critical"


def test_ok_records_check_and_refreshes_platform_limits(session, clock) -> None:
    w = _world(session, clock, channel="linkedin")
    w.account.platform_limit = {"inmail_credits": {"balance": 3}}
    fake = FakeChatProvider(channel="linkedin")
    fake.add_account(REF)
    fake.account_limits = lambda ref: {"sales_navigator": True, "inmail_credits": {"balance": 7}}  # type: ignore[attr-defined]
    _check(w, fake)
    assert w.account.status == "active"
    assert w.account.last_health_check_at == clock.now()
    lim = w.account.platform_limit
    assert lim["invites_per_day"] == 80 and lim["sales_navigator"] is True
    assert lim["inmail_credits"]["balance"] == 7  # the real balance, via chat_sends.apply_account_limits

    fake.account_limits = lambda ref: {"sales_navigator": True, "inmail_credits": None}  # type: ignore[attr-defined]
    _check(w, fake)
    assert "inmail_credits" not in w.account.platform_limit  # unreadable balance = unknown = no InMail


# ----------------------------------------------------------------------------- throttle and rest


def test_high_bounce_rate_throttles_by_half_once_then_rests_on_second_trigger(session, clock) -> None:
    w = _world(session, clock)
    _sends(w, 58)
    _sends(w, 2, status="bounced")  # 2 / 60 = 3.3 % ≥ 2 % (CO-030)
    _check(w)
    assert w.account.current_daily_volume == 12  # floor(25 x 0.5) (CO-010)
    assert w.account.health["state"] == "throttled"
    ev = session.scalars(select(Event).where(Event.type == "account.throttled")).one()
    assert ev.payload["rule"] == "CO-030" and ev.payload["bounced"] == 2 and ev.payload["sent"] == 60

    _check(w)  # same evidence: no second cut
    assert w.account.current_daily_volume == 12

    _sends(w, 1, status="bounced")  # new evidence while throttled → rest (CO-010 → CO-011)
    _check(w)
    assert w.account.rested_until == clock.now() + timedelta(hours=24)
    assert w.account.health["state"] == "resting"
    assert headroom(session, w.account, clock.now()) == 0


def test_bounce_count_fallback_below_minimum_sample(session, clock) -> None:
    w = _world(session, clock)
    _sends(w, 7)
    _sends(w, 3, status="bounced")  # < 50 sends: 3 bounces in 7 days = the 2 % trigger
    _check(w)
    assert w.account.current_daily_volume == 12


def test_bounce_pause_rests_48h(session, clock) -> None:
    w = _world(session, clock)
    _sends(w, 54)
    _sends(w, 6, status="bounced")  # 10 % ≥ 5 %
    _check(w)
    assert w.account.rested_until == clock.now() + timedelta(hours=48)


def test_throttle_never_goes_below_the_floor() -> None:
    assert ah.cut_volume(25) == 12
    assert ah.cut_volume(9) == 5
    assert ah.cut_volume(4) == 4  # already below the floor: never raised by a "cut"


def test_whatsapp_block_rests_the_number(session, clock) -> None:
    w = _world(session, clock, channel="whatsapp")
    ah.record_account_signal(session, w.account, "block", clock=clock)
    _check(w)
    assert w.account.rested_until == clock.now() + timedelta(hours=48)


def test_linkedin_warning_rests_platform_period_plus_seven_days(session, clock) -> None:
    w = _world(session, clock, channel="linkedin")
    ah.record_account_signal(session, w.account, "warning", clock=clock, payload={"platform_days": 3})
    _check(w)
    assert w.account.rested_until == clock.now() + timedelta(days=10)
    assert w.account.current_daily_volume == 5  # restart from the ramp start (CO-012)


def test_low_linkedin_acceptance_throttles_to_ten(session, clock) -> None:
    w = _world(session, clock, channel="linkedin", volume=20)
    w.account.health = {"linkedin_acceptance": {"accepted": 13, "invited": 50}}  # 26 %
    _check(w)
    assert w.account.current_daily_volume == 10


# ----------------------------------------------------------------------------- pool pause


def test_email_complaint_spike_pauses_pool_and_blocks_new_accounts(session, clock) -> None:
    w = _world(session, clock)
    other = w.add_account()
    ah.record_account_signal(session, w.account, "complaint", clock=clock)
    ah.record_account_signal(session, other, "complaint", clock=clock)
    ah.record_account_signal(session, other, "complaint", clock=clock)
    res = _check(w)
    assert res["pools_paused"] == 1
    assert w.pool.status == "paused_for_review"
    assert _alerts(session, "pool_paused")[0].severity == "critical"
    ev = session.scalars(select(Event).where(Event.type == "pool.paused_for_review")).one()
    assert "add_accounts" in ev.payload["must_not"]
    with pytest.raises(ah.PoolPausedForReview):
        ah.ensure_pool_accepts_accounts(session, w.pool.id)
    assert choose_account(session, channel="email", lead_id=w.lead.id, now=clock.now()) is None


def test_whatsapp_blocks_spike_pauses_pool(session, clock) -> None:
    w = _world(session, clock, channel="whatsapp")
    for _ in range(3):
        ah.record_account_signal(session, w.account, "report", clock=clock)
    _check(w)
    assert w.pool.status == "paused_for_review"


def test_two_complaints_do_not_pause_pool(session, clock) -> None:
    w = _world(session, clock)
    ah.record_account_signal(session, w.account, "complaint", clock=clock)
    ah.record_account_signal(session, w.account, "complaint", clock=clock)
    _check(w)
    assert w.pool.status == "active"
    assert w.account.rested_until == clock.now() + timedelta(hours=72)  # 2 complaints rest the account


# ----------------------------------------------------------------------------- ban


def test_banned_account_status_alert_and_threads_never_continued(session, clock) -> None:
    w = _world(session, clock, channel="whatsapp")
    w.add_account()  # a healthy sibling in the same pool
    ah.record_account_signal(session, w.account, "banned", clock=clock, payload={"reason": "WhatsApp ban"})
    _check(w)
    assert w.account.status == "banned"
    assert _alerts(session, "account_banned")[0].severity == "critical"
    task = session.scalars(select(HumanTask)).one()
    assert w.lead.id in task.reason
    assert choose_account(session, channel="whatsapp", lead_id=w.lead.id, now=clock.now()) is None


# ----------------------------------------------------------------------------- raise (Gate 4 only)


def _qualify_email(w, clean_days=14):
    _sends(w, 100, hours_ago=3)
    w.account.health = {
        "clean_days": clean_days,
        "state": "healthy",
        "placement": {"rate": 0.95, "at": w.now.isoformat()},
        "clean_day_checked": "2026-11-09",
    }
    w.session.flush()


def test_no_volume_raise_proposals(session, clock) -> None:
    """Owner, 12 Dec 2026: the campaign/account value is the raise. The conditions that raised a CO-016
    proposal (14 clean days with the channel evidence) or a ramp-step proposal (below the default after the
    clean days) raise none now; a raise approved before still applies."""
    w = _world(session, clock)
    _qualify_email(w)
    res = _check(w)
    assert res["proposals"] == 0
    assert ah.maybe_propose_raise(session, w.account, clock=clock) is None
    assert session.scalars(select(Decision)).all() == []
    assert w.account.current_daily_volume == 25  # nothing changes on its own

    w.account.current_daily_volume = 10  # below the default, past the ramp's clean days
    w.account.health = {"clean_days": 3, "state": "healthy", "clean_day_checked": "2026-11-09"}
    _check(w)
    assert session.scalars(select(Decision)).all() == []
    assert w.account.current_daily_volume == 10

    d = Decision(
        agent="channel_operator",
        default_key=ah.RAISE_KEY,
        proposed_value={"daily_volume": 31, "from": 10},
        scope_type="global",
        scope_ref={"sending_account_id": w.account.id},
        default_value={"daily_volume": 10},
        reasoning="approved before 12 Dec 2026",
        status="approved",
    )
    session.add(d)
    session.flush()
    _check(w)
    assert w.account.current_daily_volume == 31
    assert w.account.approved_raise_decision_id == d.id


def test_no_raise_without_clean_days_or_evidence(session, clock) -> None:
    w = _world(session, clock)
    _qualify_email(w, clean_days=13)
    _check(w)
    w.account.health = {**w.account.health, "clean_days": 14, "placement": {}}  # no placement test
    _check(w)
    assert session.scalars(select(Decision)).all() == []
    assert w.account.current_daily_volume == 25


def test_clean_day_counting(session, clock) -> None:
    w = _world(session, clock, volume=10)
    _sends(w, 9, hours_ago=24)  # yesterday (Dubai): 9 of 10 planned ≥ 80 %
    w.account.health = {"clean_days": 1}
    ah.update_clean_days(session, w.account, clock=clock)
    assert w.account.health["clean_days"] == 2
    ah.update_clean_days(session, w.account, clock=clock)  # once per day
    assert w.account.health["clean_days"] == 2
