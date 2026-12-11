"""Locked rules for the accepted-request check of send-only campaigns (owner, 12 Dec 2026,
docs/decisions/2026-12-10-send-only-campaigns.md, "Acceptance tracking"):

- no LinkedIn call at all while the go-live hold (testing mode) is on;
- the check only lists (waiting requests, connections): it never sends, reads a profile or starts a chat;
- a request that disappeared without a connection is never counted as accepted;
- an outbound LinkedIn message typed by a person is recorded read-only, never sent, and an accept does not
  move the lead into a state the Conversation Manager acts on.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from paralax.adapters.impl.chat_fake import FakeChatProvider
from paralax.db.models import Campaign, ContactPoint, Lead, SendingAccount
from paralax.orchestrator.chat_poll import poll_account
from paralax.orchestrator.linkedin_acceptance import poll_acceptances
from paralax.services.ops import set_go_live_hold
from tests.integration import send_only_world as w

pytestmark = pytest.mark.guardrail

READ_ONLY = {"sent_invitations", "relations", "list_chats", "list_messages"}


def _world(session, clock, tmp_path, n=2):
    clock.set(datetime(2026, 11, 9, 6, 0, tzinfo=UTC))
    world = w.make_world(session, clock)
    rows = [[*r[:6], "Sent", "2026-11-02 10:00"] for r in w.person_rows(n)]
    w.upload(
        session, clock, world, "l.csv", w.csv_bytes(rows, [*w.HEADER, "Sent at"]), blob_dir=str(tmp_path)
    )
    session.get_one(Campaign, world.campaign_id).status = "active"
    session.commit()
    fake = FakeChatProvider(channel="linkedin", now=clock.now())
    fake.add_account(w.ACCOUNT_REF)
    return world, fake


def _cp(session, i):
    return session.scalars(
        select(ContactPoint).where(ContactPoint.value_normalized == f"linkedin.com/in/person-{i:03d}")
    ).one()


def test_no_linkedin_call_in_testing_mode(session, clock, tmp_path) -> None:
    _world_, fake = _world(session, clock, tmp_path)
    set_go_live_hold(session, held=True, user=None, actor="test", clock=clock)
    session.commit()
    poll_acceptances(session, clock, sender_for=lambda acc: fake)
    assert fake.calls == []


def test_the_check_only_lists(session, clock, tmp_path) -> None:
    _world_, fake = _world(session, clock, tmp_path)
    fake.accept(w.ACCOUNT_REF, "person-000")
    for _ in range(3):
        poll_acceptances(session, clock, sender_for=lambda acc: fake)
        clock.set(clock.now() + timedelta(days=1))
    assert {k for k, _a in fake.calls} <= READ_ONLY
    assert fake.invitations == [] and not fake.chats


def test_gone_is_never_accepted(session, clock, tmp_path) -> None:
    _world_, fake = _world(session, clock, tmp_path)
    for _ in range(4):
        poll_acceptances(session, clock, sender_for=lambda acc: fake)
        clock.set(clock.now() + timedelta(days=1))
    assert _cp(session, 0).linkedin_connected_at is None
    assert _cp(session, 1).linkedin_connected_at is None


def test_person_typed_messages_are_read_only_and_cm_states_untouched(session, clock, tmp_path) -> None:
    world, fake = _world(session, clock, tmp_path, n=1)
    _cp(session, 0).provider_ref = "ACoAA-person-000"
    session.commit()
    acc = session.get_one(SendingAccount, world.account_id)
    poll_account(session, acc, fake, clock=clock)
    chat = fake.seed_chat(w.ACCOUNT_REF, "ACoAA-person-000", text="Thanks for connecting.", from_us=True)
    fake.accept(w.ACCOUNT_REF, "ACoAA-person-000")
    poll_account(session, acc, fake, clock=clock)
    poll_acceptances(session, clock, sender_for=lambda a: fake)
    assert {k for k, _a in fake.calls} <= READ_ONLY
    assert [m.is_from_us for m in fake.messages[chat.chat_id]] == [True]  # nothing was sent
    lead = session.scalars(select(Lead).where(Lead.campaign_id == world.campaign_id)).one()
    assert lead.state == "contacted"  # an accept alone never wakes the Conversation Manager
