"""The Channel Operator at a glance (16 Nov 2026): when the send queue clears against the caps, how each
WhatsApp number is doing on the signals that get it throttled, and what the email playbook asks for that the
code does not do yet."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from paralax.core.clock import FrozenClock
from paralax.db.models import (
    AccountPool,
    Campaign,
    CampaignCompany,
    Company,
    KillSwitch,
    Lead,
    Message,
    Person,
    SendingAccount,
)
from paralax.orchestrator.account_health import record_account_signal
from paralax.services.email_readiness import BUILT, EMAIL_READINESS, NOT_BUILT, PARTLY, email_readiness
from paralax.services.number_health import number_health
from paralax.services.send_schedule import send_schedule

MONDAY = datetime(2026, 11, 16, 8, 0, tzinfo=UTC)  # 12:00 in Dubai
CLOCK = FrozenClock(MONDAY)


def _number(session, *, volume: int = 10, display: str = "Pilot number") -> SendingAccount:
    pool = session.scalars(select(AccountPool)).first()
    if pool is None:
        pool = AccountPool(channel="whatsapp", name="pilot")
        session.add(pool)
        session.flush()
    acct = SendingAccount(
        pool_id=pool.id,
        channel="whatsapp",
        provider="fake",
        address="+971500001234",
        display_name=display,
        status="active",
        subscription_status="active",
        prewarmed=True,  # past its warm-up: the daily volume is the cap
        current_daily_volume=volume,
    )
    session.add(acct)
    session.flush()
    return acct


def _queue(session, n: int, status: str = "approved") -> Campaign:
    camp = Campaign(name="t")
    session.add(camp)
    session.flush()
    for i in range(n):
        co = Company(name=f"Co {i}", country="AE")
        session.add(co)
        session.flush()
        cc = CampaignCompany(campaign_id=camp.id, company_id=co.id, status="qualified")
        session.add(cc)
        session.flush()
        p = Person(company_id=co.id, full_name=f"Person {i}")
        session.add(p)
        session.flush()
        lead = Lead(campaign_id=camp.id, campaign_company_id=cc.id, person_id=p.id, state="new")
        session.add(lead)
        session.flush()
        session.add(
            Message(
                lead_id=lead.id,
                channel="whatsapp",
                direction="out",
                is_first_touch=True,
                status=status,
                body="x",
            )
        )
    session.flush()
    return camp


# ---------------------------------------------------------------------------- when the queue clears


def test_the_queue_is_laid_against_the_daily_cap_and_skips_the_weekend(session) -> None:
    _number(session, volume=10)
    camp = _queue(session, 55)
    plan = send_schedule(session, camp.id, clock=CLOCK)
    assert plan["waiting_to_send"] == 55
    got = {d["date"]: d["new_chats"] for d in plan["days"]}
    # Mon 16 to Fri 20 at 10 a day = 50, nothing on Sat 21 / Sun 22, then 5 on Mon 23
    assert got == {
        "2026-11-16": 10,
        "2026-11-17": 10,
        "2026-11-18": 10,
        "2026-11-19": 10,
        "2026-11-20": 10,
        "2026-11-23": 5,
    }
    assert plan["last_message_goes_out_on"] == "2026-11-23" and "6 working day(s)" in plan["text"]


def test_the_campaigns_whatsapp_days_decide_the_sending_days(session) -> None:
    """Campaign limits (owner, 12 Dec 2026): WhatsApp days set all week -> the weekend counts too."""
    _number(session, volume=10)
    camp = _queue(session, 55)
    camp.options = {"limits": {"hours": {"whatsapp": {"days": [0, 1, 2, 3, 4, 5, 6]}}}}
    session.flush()
    plan = send_schedule(session, camp.id, clock=CLOCK)
    got = {d["date"]: d["new_chats"] for d in plan["days"]}
    assert got["2026-11-20"] == 10 and got["2026-11-21"] == 5  # Saturday counts: done before Monday 23
    assert plan["last_message_goes_out_on"] == "2026-11-21"


def test_messages_not_yet_approved_are_counted_apart(session) -> None:
    _number(session)
    camp = _queue(session, 4, status="in_sample")
    plan = send_schedule(session, camp.id, clock=CLOCK)
    assert plan["waiting_to_send"] == 0 and plan["waiting_for_approval"] == 4
    assert plan["last_message_goes_out_on"] is None and "No approved first messages" in plan["text"]


def test_testing_mode_caps_the_day_below_the_numbers_own_cap(session) -> None:
    _number(session, volume=30)
    session.add(KillSwitch(scope="go_live_hold", scope_ref="", engaged=True))
    session.flush()
    camp = _queue(session, 25)
    plan = send_schedule(session, camp.id, clock=CLOCK)
    assert plan["testing_mode"] is True and plan["testing_cap_per_day"] == 10
    assert [d["new_chats"] for d in plan["days"]] == [10, 10, 5]
    assert "Testing mode is on" in plan["text"]


def test_with_no_usable_number_it_says_so(session) -> None:
    camp = _queue(session, 3)
    plan = send_schedule(session, camp.id, clock=CLOCK)
    assert plan["numbers"] == [] and "no WhatsApp number can open new chats" in plan["text"]


# ---------------------------------------------------------------------------- how each number is doing


def test_blocks_and_reports_are_shown_against_the_rest_threshold(session) -> None:
    acct = _number(session)
    quiet = number_health(session, clock=CLOCK)[0]
    assert quiet["needs_attention"] == []
    assert quiet["signals"]["first_touch_reply_rate"]["state"] == "measuring"  # too few first messages yet
    assert "No opt-out line" in quiet["note"]

    record_account_signal(session, acct, "report", clock=CLOCK)
    one = number_health(session, clock=CLOCK)[0]["signals"]["blocks_and_reports_7d"]
    assert (one["value"], one["state"]) == (1, "watch")

    record_account_signal(session, acct, "block", clock=CLOCK)
    two = number_health(session, clock=CLOCK)[0]
    assert two["signals"]["blocks_and_reports_7d"]["state"] == "trigger"
    assert two["needs_attention"] == ["blocks_and_reports_7d"]


def test_a_warning_needs_attention(session) -> None:
    acct = _number(session)
    record_account_signal(session, acct, "warning", clock=CLOCK)
    health = number_health(session, clock=CLOCK)[0]
    assert health["signals"]["warnings_30d"]["value"] == 1 and "warnings_30d" in health["needs_attention"]


# ---------------------------------------------------------------------------- the email gaps


def test_the_email_list_covers_every_email_rule_once_with_a_valid_status() -> None:
    ids = [r["rule"] for r in EMAIL_READINESS]
    assert ids == [f"CO-0{n}" for n in range(20, 40)] and len(set(ids)) == 20
    assert {r["status"] for r in EMAIL_READINESS} <= {BUILT, PARTLY, NOT_BUILT}
    assert all(r["needs"] and r["detail"] for r in EMAIL_READINESS)


def test_every_listed_rule_is_a_real_email_rule_in_the_playbook() -> None:
    playbook = Path("src/paralax/agents/channel_operator/playbook/PLAYBOOK.md").read_text(encoding="utf-8")
    headings = set(re.findall(r"^### (CO-\d{3}) ·", playbook, re.MULTILINE))
    assert {r["rule"] for r in EMAIL_READINESS} <= headings


def test_email_is_reported_as_not_ready() -> None:
    rep = email_readiness()
    assert rep["ready_for_live_email"] is False
    assert sum(rep["counts"].values()) == 20 and rep["counts"][NOT_BUILT] > 0
    assert "Email is not ready for live sending" in rep["text"]
