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

Campaign limits (owner, 12 Dec 2026): the 25 a day and the 3-minute gap are defaults with warnings, not
ceilings; the campaign's ``limits.hours.linkedin`` drive a send-only campaign's days and hours when set (1
January stays a holiday unless removed); unset, the stored send-only settings apply exactly as before.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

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
    # owner, 12 Dec 2026 (campaign limits): the 25 is the account's default invitations a day, not a ceiling
    # on the campaign's own per-day; above it the page warns and still saves.
    s, errors = so.check_settings({"per_day": "26"})
    assert not errors and s.per_day == 26
    assert any("26" in x for x in so.settings_warnings(s))


def test_per_day_above_25_saves(session, clock, tmp_path) -> None:
    """A campaign per-day of 30 saves; the account's invitations a day (25 by default) still stops the sends,
    counted over everything on the account."""
    from paralax.orchestrator.send_planner import plan_sends

    clock.set(_dubai(2026, 11, 9, 10))
    world = w.make_world(session, clock, settings={"per_day": 30, "gap_min": 3, "gap_max": 4, "end": "21:00"})
    camp = session.get_one(Campaign, world.campaign_id)
    assert camp.options[so.SETTINGS_KEY]["per_day"] == 30
    w.upload(session, clock, world, "l.csv", w.csv_bytes(w.person_rows(40)), blob_dir=str(tmp_path))
    w.start(session, clock, world)
    res = plan_sends(session, clock)
    session.commit()
    assert res.planned == 25


def _dubicars() -> Campaign:
    """The live DubiCars send-only campaign's shape (13 Dec 2026): stored ``send_only`` settings only."""
    return Campaign(
        name="DubiCars",
        options={
            so.MODE_KEY: so.SEND_ONLY,
            so.SETTINGS_KEY: {
                "per_day": 25,
                "days": list(so.DAY_NAMES),
                "start": "08:00",
                "end": "21:00",
                "gap_min": 20,
                "gap_max": 40,
                "account_id": "acc-harman",
            },
        },
    )


def _today_rule(t: datetime) -> bool:
    """Today's (10 Dec 2026) send-only rule for every day, 08:00-21:00: Friday before 11:30, never 1 Jan."""
    local = t.astimezone(so.DUBAI)
    if (local.month, local.day) == (1, 1):
        return False
    hm = (local.hour, local.minute)
    return (8, 0) <= hm < (21, 0) and not (local.weekday() == 4 and hm >= (11, 30))


def test_existing_send_only_settings_still_apply() -> None:
    camp = _dubicars()
    s = so.settings_of(camp)
    assert (s.per_day, s.days, s.start, s.end, s.gap_min, s.gap_max) == (
        25,
        so.DAY_NAMES,
        "08:00",
        "21:00",
        20,
        40,
    )
    t = _dubai(2026, 12, 21, 0)  # Monday; runs past Friday 25 Dec and Friday 1 Jan 2027
    end = _dubai(2027, 1, 4, 23, 45)
    while t <= end:
        assert so.allowed_at(s, t) == _today_rule(t), t.astimezone(so.DUBAI)
        t += timedelta(minutes=15)
    assert so.window_minutes(s, date(2026, 12, 26)) == 13 * 60  # Saturday 08:00-21:00
    assert so.window_minutes(s, date(2026, 12, 25)) == 3.5 * 60  # Friday 08:00-11:30
    assert so.window_minutes(s, date(2027, 1, 1)) == 0
    assert not so.settings_warnings(s)


def test_campaign_linkedin_hours_drive_send_only() -> None:
    """``limits.hours.linkedin`` replaces the send-only days and hours; 1 January stays a holiday unless the
    owner removes it; a value that can't be read falls back to the campaign's own send-only settings."""
    camp = _dubicars()
    camp.options = {
        **camp.options,
        "limits": {"hours": {"linkedin": {"days": [0, 1], "first": ["10:00", "12:00"]}}},
    }
    s = so.settings_of(camp)
    assert s.days == ("mon", "tue") and (s.start, s.end) == ("10:00", "12:00")
    assert so.allowed_at(s, _dubai(2026, 12, 28, 11))  # Monday 11:00
    assert not so.allowed_at(s, _dubai(2026, 12, 28, 12))  # Monday 12:00: the end
    assert not so.allowed_at(s, _dubai(2026, 12, 26, 11))  # Saturday: not one of its days now
    camp.options["limits"]["hours"]["linkedin"]["days"] = [4]
    s = so.settings_of(camp)
    assert not so.allowed_at(s, _dubai(2027, 1, 1, 10))  # still never on 1 January (no holidays key)
    assert not so.allowed_at(s, _dubai(2026, 12, 25, 11, 45))  # Friday cut kept
    camp.options["limits"]["hours"]["linkedin"].update(holidays=[], friday_end="none")
    s = so.settings_of(camp)
    assert so.allowed_at(s, _dubai(2027, 1, 1, 10))  # the owner removed the holiday
    assert so.allowed_at(s, _dubai(2026, 12, 25, 11, 45))  # and the Friday cut
    camp.options["limits"]["hours"]["linkedin"] = {"days": "weekends", "first": ["late", "later"]}
    s = so.settings_of(camp)
    assert s.days == so.DAY_NAMES and (s.start, s.end) == ("08:00", "21:00")  # its own, not the pack's
    assert so.allowed_at(s, _dubai(2026, 12, 26, 20))  # Saturday 20:00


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
    # owner, 12 Dec 2026: the old 3-minute floor is a warning now; the account's own gap still applies
    s, errors = so.check_settings({"gap_min": "2", "gap_max": "5"})
    assert "gaps" not in errors and s.gap_min == 2
    assert any("3 minutes" in x for x in so.settings_warnings(s))


def _one_note(session, clock, tmp_path, *, settings=None, rows=None):
    world = w.make_world(session, clock, settings=settings)
    w.upload(session, clock, world, "l.csv", w.csv_bytes(rows or w.person_rows(1)), blob_dir=str(tmp_path))
    w.start(session, clock, world)
    msgs = list(
        session.scalars(
            select(Message)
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


def _set_limits_hours(session, campaign_id: str, linkedin: dict) -> None:
    camp = session.get_one(Campaign, campaign_id)
    camp.options = {**(camp.options or {}), "limits": {"hours": {"linkedin": linkedin}}}
    session.commit()


def test_send_gate_uses_campaign_linkedin_hours_for_send_only(session, clock, tmp_path) -> None:
    """The send gate reads the same send-only hours: the campaign's LinkedIn hours from its limits, 1 January
    still a holiday without a holidays key, and its own send-only settings for a value that can't be read."""
    world, msgs = _one_note(
        session, clock, tmp_path, settings={"days": ["sat", "mon"], "start": "08:00", "end": "21:00"}
    )
    msg = msgs[0]
    _set_limits_hours(session, world.campaign_id, {"days": [3, 4, 5, 6], "first": ["08:00", "21:00"]})
    clock.set(_dubai(2026, 12, 31, 20))  # Thursday 20:00: one of the limits' days
    assert "compliance:outside_allowed_hours" not in _reasons(session, clock, msg)
    clock.set(_dubai(2027, 1, 1, 10))  # Friday 1 January: still a holiday
    assert "compliance:outside_allowed_hours" in _reasons(session, clock, msg)
    clock.set(_dubai(2027, 1, 4, 10))  # Monday: not one of the limits' days
    assert "compliance:outside_allowed_hours" in _reasons(session, clock, msg)
    _set_limits_hours(session, world.campaign_id, {"days": "weekends"})  # unreadable: its own days
    clock.set(_dubai(2027, 1, 4, 20, 30))  # Monday 20:30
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
    # owner, 10 Dec 2026: a connection request shows its sender, so the note need not name them
    assert "compliance:sender_not_identified" not in reasons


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


def test_saving_the_form_keeps_the_campaigns_own_hours(session, clock) -> None:
    """With ``limits.hours.linkedin`` set, the settings form shows and saves the campaign's own send-only
    settings: changing only the per-day never copies the limits' days and hours into ``options["send_only"]``,
    and the change log lists only the per-day (fix round 1, Tasks 6+7 review)."""
    from paralax.db.models import Event
    from paralax.services import send_only as svc

    world = w.make_world(session, clock, settings={"per_day": 10})  # Mon-Fri 09:00-18:00
    camp = session.get_one(Campaign, world.campaign_id)
    camp.options = {
        **camp.options,
        "limits": {"hours": {"linkedin": {"days": [0, 1, 2, 3, 4, 5, 6], "first": ["08:00", "21:00"]}}},
    }
    session.commit()
    assert so.settings_of(camp).days == so.DAY_NAMES  # sending follows the limits
    own = so.own_settings_of(camp).as_dict()
    assert own["days"] == ["mon", "tue", "wed", "thu", "fri"] and (own["start"], own["end"]) == (
        "09:00",
        "18:00",
    )
    _s, errors, summary = svc.save_settings(
        session, camp, {**own, "per_day": 12}, user_id=world.admin_id, clock=clock
    )
    session.commit()
    assert not errors and summary["changed"] == ["per_day"]
    stored = session.get_one(Campaign, world.campaign_id).options[so.SETTINGS_KEY]
    assert stored["days"] == ["mon", "tue", "wed", "thu", "fri"] and (stored["start"], stored["end"]) == (
        "09:00",
        "18:00",
    )
    events = session.scalars(select(Event).where(Event.type == "campaign.send_only_settings_changed")).all()
    (last,) = [e for e in events if (e.payload["changes"].get("per_day") or {}).get("to") == 12]
    assert set(last.payload["changes"]) == {"per_day"}
