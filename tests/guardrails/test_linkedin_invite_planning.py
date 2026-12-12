"""Locked (owner, 2 Dec 2026: the LinkedIn account is permanent). The send planner never hands the gates more
connection requests than the caps allow (25 a day since owner decision D1, 10 Dec 2026, was 15; 80 a
week, 150 waiting for an answer). The rest stay approved and roll to the next day; before this rule they
reached the gate and were blocked for good. The rehearsal scenario now has 30 people (was 20, D1) so the
daily cap still bites."""

from __future__ import annotations

import random

import pytest
from sqlalchemy import select

from paralax.db.models import Message, SendingAccount
from paralax.orchestrator import linkedin_rehearsal as rh
from paralax.orchestrator.linkedin_budget import invites_left
from paralax.orchestrator.send_planner import INVITE_WAIT, plan_sends

pytestmark = pytest.mark.guardrail


def _thirty_requests(session, clock):
    sc = rh.seed_scenario(session, clock)
    batch = rh.new_batch(session, sc, clock)
    for i, info in enumerate(sc.leads):
        rh.add_message(
            session,
            sc,
            i,
            kind="connection_note",
            body=rh.note_body(info["first"], info["company"]),
            batch_id=batch,
        )
    rh.release(session, sc, batch, clock)
    session.flush()
    return sc


def test_planner_keeps_requests_within_the_daily_cap(session, clock) -> None:
    sc = _thirty_requests(session, clock)
    result = plan_sends(session, clock, rng=random.Random(1))  # noqa: S311 - pacing jitter
    scheduled = list(
        session.scalars(
            select(Message).where(Message.linkedin_kind == "connection_note", Message.status == "scheduled")
        )
    )
    assert len(scheduled) == 25  # owner, 10 Dec 2026 (D1): 25 a day
    assert result.waiting.get(INVITE_WAIT) == 5
    held = session.scalars(
        select(Message).where(Message.linkedin_kind == "connection_note", Message.status == "approved")
    ).all()
    assert len(held) == 5  # not blocked: they wait for tomorrow
    # re-planning the same day never adds more
    plan_sends(session, clock, rng=random.Random(2))  # noqa: S311 - pacing jitter
    assert len(session.scalars(select(Message).where(Message.status == "scheduled")).all()) == 25, (
        "a second planner run must not plan past the cap"
    )
    del sc


def test_invites_left_counts_sent_requests_and_the_waiting_cap(session, clock) -> None:
    sc = _thirty_requests(session, clock)
    acc = session.get_one(SendingAccount, sc.account_id)
    assert invites_left(session, acc, clock.now()) == 25  # owner, 10 Dec 2026 (D1)
    for m in session.scalars(select(Message).where(Message.linkedin_kind == "connection_note")).all()[:25]:
        m.status, m.sent_at, m.sending_account_id = "sent", clock.now(), acc.id
    session.flush()
    assert invites_left(session, acc, clock.now()) == 0
    acc.platform_limit = {**(acc.platform_limit or {}), "invites_per_day": 5}
    session.flush()
    assert invites_left(session, acc, clock.now()) == 0  # LinkedIn's lower figure wins, never negative


def test_two_campaigns_share_the_account_week(session, clock, tmp_path) -> None:
    """Owner, 12 Dec 2026 (campaign limits): two send-only campaigns on one LinkedIn account, each with its
    own per-day of 25. The account's invitations a week (one value, 30 here) is the shared total: B already
    sent 20 this week, so the planner admits at most 10 across A and B today."""
    from datetime import UTC, datetime, timedelta

    from paralax.db.models import Campaign, Lead
    from paralax.services import send_only as svc
    from paralax.services.campaigns import create_campaign
    from tests.integration import send_only_world as w

    clock.set(datetime(2026, 11, 9, 6, 0, tzinfo=UTC))  # Mon 9 Nov 2026 10:00 Dubai
    settings = {"per_day": 25, "gap_min": 3, "gap_max": 4, "end": "21:00"}
    world_a = w.make_world(session, clock, settings=settings)
    camp_b = create_campaign(
        session,
        name="Dealers send-only B",
        timezone="Asia/Dubai",
        target_countries=["AE"],
        owner_user_id=world_a.admin_id,
        clock=clock,
    )
    svc.make_send_only(session, camp_b, user_id=world_a.admin_id, clock=clock)
    raw = {"account_id": world_a.account_id, "template": w.TEMPLATE, **settings}
    _s, errors, _summary = svc.save_settings(session, camp_b, raw, user_id=world_a.admin_id, clock=clock)
    assert not errors, errors
    session.commit()
    world_b = w.World(camp_b.id, world_a.admin_id, world_a.account_id)
    w.upload(session, clock, world_a, "a.csv", w.csv_bytes(w.person_rows(30)), blob_dir=str(tmp_path))
    rows_b = w.person_rows(50, start=100)
    w.upload(session, clock, world_b, "b.csv", w.csv_bytes(rows_b), blob_dir=str(tmp_path))
    w.start(session, clock, world_a)
    w.start(session, clock, world_b)

    acc = session.get_one(SendingAccount, world_a.account_id)
    acc.config = {**(acc.config or {}), "limits": {"invites_per_week": 30}}

    def notes(campaign_id: str) -> list[Message]:
        return list(
            session.scalars(
                select(Message)
                .join(Lead, Lead.id == Message.lead_id)
                .where(Lead.campaign_id == campaign_id, Message.linkedin_kind == "connection_note")
                .order_by(Message.id)
            )
        )

    for m in notes(camp_b.id)[:20]:  # sent by B on Friday (this week, not today)
        m.status, m.sending_account_id = "sent", acc.id
        m.sent_at = clock.now() - timedelta(days=3)
    session.flush()
    assert invites_left(session, acc, clock.now()) == 10

    plan_sends(session, clock, rng=random.Random(1))  # noqa: S311 - pacing jitter
    session.flush()
    planned = [m for cid in (world_a.campaign_id, camp_b.id) for m in notes(cid) if m.status == "scheduled"]
    assert len(planned) == 10, len(planned)
    # each campaign stays inside its own per-day; neither alone would have stopped at 10
    for cid in (world_a.campaign_id, camp_b.id):
        assert sum(1 for m in notes(cid) if m.status == "scheduled") <= 25
    assert session.get_one(Campaign, camp_b.id).options["send_only"]["per_day"] == 25
    # a second run the same day adds nothing
    plan_sends(session, clock, rng=random.Random(2))  # noqa: S311 - pacing jitter
    session.flush()
    again = [m for cid in (world_a.campaign_id, camp_b.id) for m in notes(cid) if m.status == "scheduled"]
    assert len(again) == 10
