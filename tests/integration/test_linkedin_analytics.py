"""Send-only campaign LinkedIn analytics (owner, 12 Dec 2026): messages after an accept are counted whoever
sends them (a person typing on LinkedIn is recorded read-only, marked "by a person"), and every tile equals
the rows its filter shows. Invented people only."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from paralax.adapters.impl.chat_fake import FakeChatProvider
from paralax.db.models import Campaign, ContactPoint, Event, Lead, Message
from paralax.orchestrator.chat_poll import SENT_BY_KEY, poll_account
from paralax.services import analytics
from paralax.services import linkedin_analytics as la
from tests.integration import send_only_world as w

MON_1000_DUBAI = datetime(2026, 11, 9, 6, 0, tzinfo=UTC)
HEADER = [*w.HEADER, "Sent at"]


def _world(session, clock, tmp_path, *, sent: int, to_send: int = 0, per_company: int = 1, dates=None):
    clock.set(MON_1000_DUBAI)
    world = w.make_world(session, clock)
    rows = []
    for i, row in enumerate(w.person_rows(sent + to_send, per_company=per_company)):
        when = (dates[i] if dates else "2026-11-02 10:00") if i < sent else ""
        rows.append([*row[:6], "Sent" if i < sent else "", when])
    w.upload(session, clock, world, "l.csv", w.csv_bytes(rows, HEADER), blob_dir=str(tmp_path))
    session.get_one(Campaign, world.campaign_id).status = "active"
    for i in range(sent):
        _cp(session, i).provider_ref = f"ACoAA-person-{i:03d}"  # as the profile check stores it
    session.commit()
    return world


def _cp(session, i):
    return session.scalars(
        select(ContactPoint).where(ContactPoint.value_normalized == f"linkedin.com/in/person-{i:03d}")
    ).one()


def _note(session, i):
    return session.scalars(
        select(Message).where(
            Message.contact_point_id == _cp(session, i).id, Message.linkedin_kind == "connection_note"
        )
    ).one()


@pytest.fixture
def fake(clock):
    p = FakeChatProvider(channel="linkedin", now=MON_1000_DUBAI)
    p.add_account(w.ACCOUNT_REF)
    return p


def _poll(session, clock, world, fake):
    from paralax.db.models import SendingAccount

    out = poll_account(session, session.get_one(SendingAccount, world.account_id), fake, clock=clock)
    session.commit()
    return out


def _by_person(session):
    return [
        m
        for m in session.scalars(
            select(Message).where(Message.direction == "out", Message.linkedin_kind == "message")
        )
        if (m.gate_results or {}).get(SENT_BY_KEY) == "person"
    ]


def test_manual_messages_after_accept_count_as_first_and_follow_ups(session, clock, tmp_path, fake) -> None:
    world = _world(session, clock, tmp_path, sent=2, per_company=1)
    _poll(session, clock, world, fake)  # first connect: nothing on the account yet
    note_body = _note(session, 0).body or "Hi Samiaa, I follow the UAE car trade. Happy to connect."
    _note(session, 0).body = note_body  # the note as sent from the laptop
    session.commit()
    # Person 0 accepted; LinkedIn shows the request's note at the top of the new chat, then Harman writes
    chat = fake.seed_chat(w.ACCOUNT_REF, "ACoAA-person-000", text=note_body, from_us=True)
    fake._add_msg(
        chat.chat_id, "Thanks for connecting. How do you price trade-ins?", from_us=True, sender=None
    )
    out = _poll(session, clock, world, fake)
    assert out["connections"] == 1
    assert out["by_person"] == 1 and out["echoes"] == 1  # the note is not a message
    mine = _by_person(session)
    assert len(mine) == 1 and mine[0].lead_id == _note(session, 0).lead_id
    assert mine[0].status == "sent" and mine[0].provider_message_id
    assert session.scalars(select(Event).where(Event.type == "message.sent_by_person")).first() is not None

    # two follow-ups, then their reply, then one more message (after the reply: not a follow-up)
    fake._add_msg(chat.chat_id, "Following up on trade-ins.", from_us=True, sender=None)
    fake._add_msg(chat.chat_id, "One more nudge.", from_us=True, sender=None)
    fake.receive(chat.chat_id, "Hi, we price them weekly.")
    fake._add_msg(chat.chat_id, "Great, thank you.", from_us=True, sender=None)
    _poll(session, clock, world, fake)
    _poll(session, clock, world, fake)  # re-polling records nothing twice
    assert len(_by_person(session)) == 4

    view = la.view(session, session.get_one(Campaign, world.campaign_id), clock.now())
    row = next(r for r in view["people"] if r.lead_id == _note(session, 0).lead_id)
    assert row.accepted_at is not None
    assert row.first_message_by == "a person"
    assert row.followups == 2
    assert row.replied_at is not None and row.messages_by_person == 4
    n = view["n"]
    assert (n["sent"], n["accepted"], n["messaged"], n["followup1"], n["followup2"], n["followup3"]) == (
        2,
        1,
        1,
        1,
        1,
        0,
    )
    assert n["replied"] == 1 and view["tiles"]["reply_rate"] == 1.0


def test_platform_message_is_not_recorded_twice(session, clock, tmp_path, fake) -> None:
    world = _world(session, clock, tmp_path, sent=1)
    _poll(session, clock, world, fake)
    note = _note(session, 0)
    ours = Message(
        lead_id=note.lead_id,
        channel="linkedin",
        direction="out",
        sending_account_id=world.account_id,
        contact_point_id=note.contact_point_id,
        body="Thanks for connecting, a quick question.",
        linkedin_kind="message",
        status="sent",
        sent_at=clock.now(),
    )
    session.add(ours)
    session.commit()
    chat = fake.seed_chat(w.ACCOUNT_REF, "ACoAA-person-000", text=ours.body, from_us=True)
    out = _poll(session, clock, world, fake)
    assert out.get("by_person", 0) == 0
    assert _by_person(session) == []
    assert ours.provider_message_id == fake.messages[chat.chat_id][0].message_id
    view = la.view(session, session.get_one(Campaign, world.campaign_id), clock.now())
    assert view["people"][0].first_message_by == "Paralax"


def test_other_campaigns_and_foreign_chats_stay_unrecorded(session, clock, tmp_path, fake) -> None:
    world = _world(session, clock, tmp_path, sent=1)
    fake.seed_chat(w.ACCOUNT_REF, "ACoAA-person-000", text="an old chat from before", from_us=True)
    _poll(session, clock, world, fake)  # existed at first connect: foreign
    chat_id = next(iter(fake.chats))
    fake._add_msg(chat_id, "Typed on LinkedIn in the old chat", from_us=True, sender=None)
    _poll(session, clock, world, fake)
    assert _by_person(session) == []
    assert _cp(session, 0).linkedin_connected_at is None


def test_tiles_equal_rows_and_imported_requests_keep_their_dates(session, clock, tmp_path) -> None:
    dates = ["2026-11-02 10:00", "2026-11-02 15:00", "2026-11-03 09:30", "2026-10-01 11:00"]
    world = _world(session, clock, tmp_path, sent=4, to_send=2, per_company=1, dates=dates)
    _cp(session, 0).linkedin_connected_at = datetime(2026, 11, 4, 8, 0, tzinfo=UTC)
    _cp(session, 2).linkedin_connected_at = datetime(2026, 11, 6, 8, 0, tzinfo=UTC)
    note = _note(session, 1)
    note.gate_results = {
        **note.gate_results,
        "send_only": {**note.gate_results["send_only"], "invite": "gone"},
    }
    lead0 = session.get_one(Lead, _note(session, 0).lead_id)
    lead0.state = "meeting_booked"
    session.add(
        Message(
            lead_id=lead0.id,
            channel="linkedin",
            direction="in",
            body="Yes, let us meet.",
            received_at=datetime(2026, 11, 5, 9, 0, tzinfo=UTC),
            status="received",
        )
    )
    session.commit()
    camp = session.get_one(Campaign, world.campaign_id)
    view = la.view(session, camp, clock.now())
    for key in la.STAGES:
        shown = la.view(session, camp, clock.now(), stage=key)["people"]
        assert len(shown) == view["n"][key], key
    n = view["n"]
    assert (n["sent"], n["accepted"], n["waiting"], n["gone"], n["to_send"]) == (4, 2, 1, 1, 2)
    assert n["old_pending"] == 1  # the request from 1 Oct is still waiting after 21 days
    assert (n["replied"], n["interested"], n["meeting"]) == (1, 1, 1)
    assert view["tiles"]["accept_rate"] == 0.5
    assert view["tiles"]["median_days"] == 2.6  # 2 d 2 h and 3 d 2.5 h (sent times are Dubai) -> 2.59
    assert view["imported"] == 4
    days = {d["date"].isoformat(): d for d in view["days"]}
    assert days["2026-11-02"]["sent"] == 2 and days["2026-11-03"]["sent"] == 1
    assert days["2026-10-01"]["sent"] == 1
    assert days["2026-11-04"]["accepted"] == 1 and days["2026-11-05"]["replied"] == 1

    # the general Analytics page gains an "Accepted" step between Reached out and Replied
    summary = analytics.summary(session, campaign_id=camp.id)
    keys = [s["key"] for s in summary["people"]]
    assert keys.index("reached") < keys.index("accepted") < keys.index("replied")
    assert {s["key"]: s["n"] for s in summary["people"]}["accepted"] == 2
