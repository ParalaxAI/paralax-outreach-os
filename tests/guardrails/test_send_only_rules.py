"""Locked rules for send-only LinkedIn campaigns and the LinkedIn invitation cap (owner decisions,
10 Dec 2026, docs/decisions/2026-12-10-send-only-campaigns.md):

- D1: at most 25 connection requests a day per LinkedIn account (was 15), all campaigns; 80 a week, 150
  waiting for an answer and the 21-day window are unchanged.
- D2: a send-only campaign sends on its own days (weekends allowed) and hours inside 08:00-21:00 Dubai;
  Friday still ends at 11:30 and nothing goes out on 1 January. Every other campaign keeps LinkedIn to
  Mon-Fri 09:00-18:00.
- D4: only in send-only campaigns does the "too similar to another message to the same company" check not
  apply; every other content and compliance check still does.
- D5: the go-live hold still blocks every send-only LinkedIn request.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select

from paralax.compliance.uae import UAE_RULES
from paralax.db.models import Campaign, ContactPoint, Lead, Message, SendingAccount, User
from paralax.domain import send_only as so
from paralax.orchestrator.gates.runner import run_send_gates
from paralax.orchestrator.linkedin_budget import invites_left
from tests.integration import send_only_world as w

pytestmark = pytest.mark.guardrail


def _dubai(y: int, mo: int, d: int, h: int, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=so.DUBAI).astimezone(UTC)


# ------------------------------------------------------------------------------------------ D1


def test_d1_linkedin_invitation_caps() -> None:
    li = UAE_RULES["linkedin"]
    assert li["owner_invites_per_day"] == 25  # owner, 10 Dec 2026 (D1); was 15
    assert li["owner_invites_per_week"] == 80
    assert li["owner_pending_invites_max"] == 150
    assert li["pending_window_days"] == 21
    assert so.per_day_max() == 25
    s, errors = so.check_settings({"per_day": "26"})
    assert "per_day" in errors and s.per_day == 25


def test_d1_a_fresh_account_has_25_invitations_today(session, clock) -> None:
    world = w.make_world(session, clock)
    acc = session.get_one(SendingAccount, world.account_id)
    assert invites_left(session, acc, clock.now()) == 25


# ------------------------------------------------------------------------------------------ D2


def test_d2_send_only_days_and_hours() -> None:
    s, errors = so.check_settings(
        {"days": ["sat", "sun", "fri", "mon"], "start": "08:00", "end": "21:00", "per_day": 10}
    )
    assert not errors
    assert so.allowed_at(s, _dubai(2026, 11, 14, 10))  # Saturday, chosen
    assert so.allowed_at(s, _dubai(2026, 11, 15, 20, 59))  # Sunday 20:59
    assert not so.allowed_at(s, _dubai(2026, 11, 15, 21, 0))  # 21:00 is the end
    assert not so.allowed_at(s, _dubai(2026, 11, 16, 7, 59))  # before 08:00
    assert so.allowed_at(s, _dubai(2026, 11, 13, 11, 29))  # Friday before 11:30
    assert not so.allowed_at(s, _dubai(2026, 11, 13, 11, 30))  # Friday from 11:30: never
    assert not so.allowed_at(s, _dubai(2026, 11, 10, 10))  # Tuesday: not chosen
    s_all, _ = so.check_settings({"days": list(so.DAY_NAMES), "start": "08:00", "end": "21:00"})
    assert not so.allowed_at(s_all, _dubai(2027, 1, 1, 10))  # never on 1 January
    assert so.window_minutes(s_all, date(2027, 1, 1)) == 0


def test_d2_hours_outside_08_21_are_refused() -> None:
    for start, end in (("07:30", "18:00"), ("09:00", "21:30"), ("18:00", "09:00")):
        _s, errors = so.check_settings({"start": start, "end": end})
        assert "hours" in errors, (start, end)
    _s, errors = so.check_settings({"gap_min": "2", "gap_max": "5"})
    assert "gaps" in errors  # never below the locked 3-minute LinkedIn floor


def _one_note(session, clock, tmp_path, *, settings=None, rows=None):
    world = w.make_world(session, clock, settings=settings)
    w.upload(session, clock, world, "l.csv", w.csv_bytes(rows or w.person_rows(1)), blob_dir=str(tmp_path))
    w.start(session, clock, world)
    msgs = list(
        session.scalars(
            select(Message)
            .join(Lead, Lead.id == Message.lead_id)
            .where(Lead.campaign_id == world.campaign_id)
            .join(Lead, Lead.id == Message.lead_id)
            .where(Lead.campaign_id == world.campaign_id)
        )
    )
    for m in msgs:
        cp = session.get_one(ContactPoint, m.contact_point_id)
        cp.provider_ref = f"ACoAA-{m.id[:6]}"
    session.commit()
    return world, msgs


def _reasons(session, clock, msg) -> list[str]:
    report = run_send_gates(session, msg, clock=clock)
    session.rollback()
    return [b.reason for b in report.blocks]


def _not_send_only(session, campaign_id: str) -> None:
    camp = session.get_one(Campaign, campaign_id)
    camp.options = {k: v for k, v in (camp.options or {}).items() if k != so.MODE_KEY}
    session.flush()


def test_d2_gates_use_the_campaigns_hours_only_for_send_only(session, clock, tmp_path) -> None:
    world, msgs = _one_note(
        session, clock, tmp_path, settings={"days": ["sat", "mon"], "start": "08:00", "end": "21:00"}
    )
    msg = msgs[0]
    clock.set(_dubai(2026, 11, 14, 10))  # Saturday 10:00
    assert "compliance:outside_allowed_hours" not in _reasons(session, clock, msg)
    clock.set(_dubai(2026, 11, 16, 20, 30))  # Monday 20:30
    assert "compliance:outside_allowed_hours" not in _reasons(session, clock, msg)
    clock.set(_dubai(2026, 11, 17, 10))  # Tuesday: not one of its days
    assert "compliance:outside_allowed_hours" in _reasons(session, clock, msg)
    # the same message in an ordinary campaign: LinkedIn stays Mon-Fri 09:00-18:00
    _not_send_only(session, world.campaign_id)
    for t in (_dubai(2026, 11, 14, 10), _dubai(2026, 11, 16, 20, 30)):
        clock.set(t)
        assert "compliance:outside_allowed_hours" in _reasons(session, clock, msg)
        _not_send_only(session, world.campaign_id)
    clock.set(_dubai(2026, 11, 16, 10))
    assert "compliance:outside_allowed_hours" not in _reasons(session, clock, msg)


# ------------------------------------------------------------------------------------------ D4


def test_d4_similarity_check_is_off_only_in_send_only(session, clock, tmp_path) -> None:
    clock.set(_dubai(2026, 11, 9, 10))
    world, msgs = _one_note(session, clock, tmp_path, rows=w.person_rows(2, per_company=2))
    first, second = sorted(msgs, key=lambda m: m.gate_results["send_only"]["rank"])
    first.status, first.sent_at = "sent", clock.now()
    session.commit()
    assert "content:too_similar_to_company_message" not in _reasons(session, clock, second)
    _not_send_only(session, world.campaign_id)
    assert "content:too_similar_to_company_message" in _reasons(session, clock, second)


def test_d4_other_checks_still_apply_in_send_only(session, clock, tmp_path) -> None:
    clock.set(_dubai(2026, 11, 9, 10))
    _world, msgs = _one_note(session, clock, tmp_path)
    msg = msgs[0]
    msg.body = "Hi Samiaa, see https://example.com for our free demo at Dune Motors Aa"
    session.commit()
    reasons = _reasons(session, clock, msg)
    assert "compliance:linkedin_note_link" in reasons and "compliance:linkedin_note_pitch" in reasons
    assert "compliance:sender_not_identified" in reasons


# ------------------------------------------------------------------------------------------ D5


def test_d5_go_live_hold_blocks_send_only_requests(session, clock, factory, tmp_path) -> None:
    from paralax.orchestrator import send_only as so_orch
    from paralax.services.ops import set_go_live_hold

    clock.set(_dubai(2026, 11, 9, 10))
    world, msgs = _one_note(session, clock, tmp_path)
    set_go_live_hold(session, held=True, user=None, actor="test", clock=clock)
    session.commit()
    assert "health:go_live_hold" in _reasons(session, clock, msgs[0])
    step = so_orch.before_send(factory, msgs[0].id, clock)
    assert step is not None and step.result == {"send_only_waiting": "testing mode is on"}
    with factory() as s:
        assert s.get_one(Message, msgs[0].id).status == "approved"  # waits, never blocked for good
    set_go_live_hold(session, held=False, user=session.get_one(User, world.admin_id), clock=clock)
    session.commit()
    assert "health:go_live_hold" not in _reasons(session, clock, msgs[0])
