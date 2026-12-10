"""A send-only campaign over simulated days (owner, 10 Dec 2026): create, upload 100 people (3 already sent
from the laptop), start, nothing goes while testing mode is on, then go live and let the planner and
worker run every 15 minutes for a week on the fake LinkedIn. The caps hold (25 a day, 80 in any 7 days),
nobody gets two requests, the already-sent are never asked again and every request goes inside the
campaign's days and hours."""

from __future__ import annotations

import random
from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from paralax.adapters.impl.chat_fake import FakeChatProvider
from paralax.db.models import AccountAction, Campaign, Lead, Message, User
from paralax.domain import send_only as so
from paralax.orchestrator import chat_sends
from paralax.orchestrator.linkedin_rehearsal import play
from paralax.services import send_only as svc
from paralax.services.ops import set_go_live_hold
from tests.integration import send_only_world as w

MON_0800_DUBAI = datetime(2026, 11, 9, 4, 0, tzinfo=UTC)


@pytest.fixture
def provider(clock):
    p = FakeChatProvider(channel="linkedin", now=clock.now())
    p.add_account(w.ACCOUNT_REF)
    previous = chat_sends._CHAT_SENDERS.get(("fake", "linkedin"))
    chat_sends.register_chat_sender("fake", "linkedin", p)
    yield p
    if previous is None:
        chat_sends._CHAT_SENDERS.pop(("fake", "linkedin"), None)
    else:
        chat_sends._CHAT_SENDERS[("fake", "linkedin")] = previous


def _notes(s, campaign_id):
    return list(
        s.scalars(
            select(Message)
            .join(Lead, Lead.id == Message.lead_id)
            .where(Lead.campaign_id == campaign_id, Message.linkedin_kind == "connection_note")
        )
    )


def test_a_week_of_send_only_requests(session, clock, factory, provider, tmp_path) -> None:
    rng = random.Random(5)  # noqa: S311 - pacing jitter, not security
    clock.set(MON_0800_DUBAI)
    settings = {
        "per_day": 25,
        "days": list(so.DAY_NAMES),
        "start": "08:00",
        "end": "21:00",
        "gap_min": 5,
        "gap_max": 9,
    }
    world = w.make_world(session, clock, settings=settings)
    rows = w.person_rows(100)
    for r in rows[:3]:
        r[6] = "sent"
    w.upload(session, clock, world, "list.csv", w.csv_bytes(rows), blob_dir=str(tmp_path))
    set_go_live_hold(session, held=True, user=None, actor="test", clock=clock)
    assert w.start(session, clock, world) == 97
    session.commit()

    # Monday: testing mode on, nothing reaches LinkedIn and no profile is read
    play(factory, clock, provider, until=MON_0800_DUBAI + timedelta(hours=14), rng=rng)
    assert provider.invitations == []
    with factory() as s:
        assert not s.scalars(select(AccountAction)).all()
        assert {m.status for m in _notes(s, world.campaign_id)} == {"approved", "sent"}
        glance = svc.glance(s, s.get_one(Campaign, world.campaign_id), now=clock.now())
        assert glance.testing_mode

    # Tuesday onwards: live
    with factory() as s:
        set_go_live_hold(s, held=False, user=s.get_one(User, world.admin_id), clock=clock)
        s.commit()
    for day in range(1, 8):
        clock.set(MON_0800_DUBAI + timedelta(days=day))
        play(factory, clock, provider, until=clock.now() + timedelta(hours=13, minutes=15), rng=rng)

    with factory() as s:
        notes = _notes(s, world.campaign_id)
        sent = [
            m
            for m in notes
            if m.status == "sent" and m.gate_results["send_only"].get("outcome") != "sent_before"
        ]
        before = [m for m in notes if m.gate_results["send_only"].get("outcome") == "sent_before"]
        reads = s.scalars(select(AccountAction).where(AccountAction.kind == "profile_read")).all()
    assert len(before) == 3
    # nobody twice; the already-sent never asked again
    targets = [inv[1] for inv in provider.invitations]
    assert len(targets) == len(set(targets)) == len(sent)
    assert not {f"ACoAA-person-{i:03d}" for i in range(3)} & set(targets)
    # every request inside its days and hours (Friday before 11:30)
    times = sorted(m.sent_at for m in sent)
    for t in times:
        local = t.astimezone(so.DUBAI)
        assert so.EARLIEST <= local.time() < so.LATEST, local
        assert local.weekday() != 4 or local.time() < so.FRIDAY_END, local
    # 25 a day per account, 80 in any 7 days (counting the 3 sent from the laptop on Monday)
    per_day = Counter(t.astimezone(so.DUBAI).date() for t in times)
    assert max(per_day.values()) == 25 and all(n <= 25 for n in per_day.values())
    every = sorted([*times, *(m.sent_at for m in before)])
    for i, t in enumerate(every):
        assert sum(1 for u in every[: i + 1] if u > t - timedelta(days=7)) <= 80
    first_week = [t for t in every if t < MON_0800_DUBAI + timedelta(days=7) - timedelta(hours=8)]
    assert len(first_week) == 80  # the week cap is what stopped it, not the list
    assert len(every) == 83  # next Monday the 3 laptop requests roll out of the 7 days: 3 more go
    # gaps between requests never under the 5 minutes the owner set (only the planner's jitter above it)
    for a, b in zip(times, times[1:], strict=False):
        assert (b - a) >= timedelta(minutes=5) or a.date() != b.date(), (a, b)
    # profile reads: one per request, never more than 50 a day
    assert len(reads) >= len(sent)
    assert (
        max(Counter(r.occurred_at.replace(tzinfo=UTC).astimezone(so.DUBAI).date() for r in reads).values())
        <= 50
    )
