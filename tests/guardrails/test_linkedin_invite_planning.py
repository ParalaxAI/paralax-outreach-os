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
