"""Accepted LinkedIn connection requests for send-only campaigns (owner, 12 Dec 2026): found from the
account's lists of waiting requests and connections, never from profile reads. Invented people only."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from paralax.adapters.impl.chat_fake import FakeChatProvider
from paralax.db.models import Alert, Campaign, ContactPoint, Event, Job, Lead, Message, SendingAccount
from paralax.orchestrator import chat_sends
from paralax.orchestrator import linkedin_acceptance as la
from paralax.orchestrator.errors import ChannelProblem
from paralax.services import send_only as svc
from tests.integration import send_only_world as w

MON_1000_DUBAI = datetime(2026, 11, 9, 6, 0, tzinfo=UTC)
HEADER = [*w.HEADER, "Sent at"]


def _rng() -> random.Random:
    return random.Random(3)  # noqa: S311 - deterministic jitter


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


def _handover(session, clock, tmp_path, *, sent: int, to_send: int = 0, per_company: int = 1, when: str):
    """``sent`` requests imported as already sent on ``when`` (Dubai), then ``to_send`` waiting ones."""
    clock.set(MON_1000_DUBAI)
    world = w.make_world(session, clock)
    rows = []
    for i, row in enumerate(w.person_rows(sent + to_send, per_company=per_company)):
        rows.append([*row[:6], "Sent" if i < sent else "", when if i < sent else ""])
    w.upload(session, clock, world, "l.csv", w.csv_bytes(rows, HEADER), blob_dir=str(tmp_path))
    session.get_one(Campaign, world.campaign_id).status = "active"
    session.commit()
    return world


def _note(session, slug):
    return session.scalars(
        select(Message)
        .join(ContactPoint, ContactPoint.id == Message.contact_point_id)
        .where(
            Message.linkedin_kind == "connection_note",
            ContactPoint.value_normalized == f"linkedin.com/in/{slug}",
        )
    ).one()


def _cp(session, slug):
    return session.scalars(
        select(ContactPoint).where(ContactPoint.value_normalized == f"linkedin.com/in/{slug}")
    ).one()


def _poll(session, clock):
    out = la.poll_acceptances(session, clock, rng=_rng())
    session.commit()
    return out


def _events(session, kind):
    return list(session.scalars(select(Event).where(Event.type == kind)))


def test_accepted_waiting_and_withdrawn_or_declined(session, clock, provider, tmp_path) -> None:
    world = _handover(session, clock, tmp_path, sent=3, when="2026-11-02 10:00")
    acc = w.ACCOUNT_REF
    accepted_at = datetime(2026, 11, 4, 12, 30, tzinfo=UTC)
    provider.add_pending(acc, "", public_identifier="person-001")
    provider.add_pending(acc, "", public_identifier="person-000")
    provider.accept(acc, "person-000", at=accepted_at)  # person-002: neither waiting nor connected
    out = _poll(session, clock)
    assert (out["accepted"], out["waiting"], out["missing"], out["gone"]) == (1, 1, 1, 0)
    cp = _cp(session, "person-000")
    assert cp.linkedin_connected_at.replace(tzinfo=UTC) == accepted_at  # the connection's own date
    assert cp.linkedin_connected_account_id == world.account_id
    assert len(_events(session, "send_only.accepted")) == 1
    assert len(_events(session, "linkedin.connection_accepted")) == 1
    assert _cp(session, "person-001").linkedin_connected_at is None
    assert session.get_one(Lead, _note(session, "person-000").lead_id).state == "contacted"  # no CM trigger
    assert svc.counts(session, world.campaign_id)["accepted"] == 1

    # not due yet: no LinkedIn call
    calls = len(provider.calls)
    _poll(session, clock)
    assert len(provider.calls) == calls

    # 49 hours later the missing one is given up as withdrawn or declined; nothing is counted twice
    clock.set(clock.now() + timedelta(hours=49))
    out = _poll(session, clock)
    assert (out["accepted"], out["gone"]) == (0, 1)
    gone = _note(session, "person-002")
    assert gone.gate_results["send_only"]["invite"] == "gone"
    assert _cp(session, "person-002").linkedin_connected_at is None
    assert len(_events(session, "send_only.invite_gone")) == 1
    clock.set(clock.now() + timedelta(hours=4))
    out = _poll(session, clock)
    assert (out["accepted"], out["gone"], out["checked"]) == (0, 0, 1)  # only the waiting one is left
    assert len(_events(session, "send_only.accepted")) == 1
    assert len(_events(session, "send_only.invite_gone")) == 1


def test_a_missing_request_that_comes_back_is_not_given_up(session, clock, provider, tmp_path) -> None:
    _handover(session, clock, tmp_path, sent=1, when="2026-11-02 10:00")
    out = _poll(session, clock)
    assert out["missing"] == 1
    provider.add_pending(w.ACCOUNT_REF, "", public_identifier="person-000")  # LinkedIn lists it again
    clock.set(clock.now() + timedelta(hours=3))
    assert _poll(session, clock)["waiting"] == 1
    assert "missing_since" not in _note(session, "person-000").gate_results["send_only"]
    clock.set(clock.now() + timedelta(hours=50))
    assert _poll(session, clock)["gone"] == 0


def test_pages_through_waiting_requests_and_stops_at_older_connections(
    session, clock, provider, tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(la, "PAGE", 2)
    _handover(session, clock, tmp_path, sent=5, when="2026-11-02 10:00")
    acc = w.ACCOUNT_REF
    for slug in ("person-001", "person-002", "other-a", "other-b", "other-c"):
        provider.add_pending(acc, "", public_identifier=slug)
    recent = datetime(2026, 11, 6, tzinfo=UTC)
    for i in range(5):
        provider.add_connection(acc, f"ACoAA-recent-{i}", f"recent-{i}", created_at=recent)
    provider.add_connection(acc, "", "person-004", created_at=datetime(2026, 11, 5, tzinfo=UTC))
    for i in range(11):
        provider.add_connection(
            acc, f"ACoAA-old-{i}", f"old-{i}", created_at=datetime(2026, 9, 1, tzinfo=UTC)
        )
    out = _poll(session, clock)
    assert out["accepted"] == 1 and out["waiting"] == 2
    assert _cp(session, "person-004").linkedin_connected_at is not None
    kinds = [k for k, _a in provider.calls]
    assert kinds.count("sent_invitations") == 3  # 5 waiting, 2 a page
    assert kinds.count("relations") == 4  # stops at the first page with a connection older than any request


def test_accept_matches_member_id_and_undated_connection_uses_detection_time(
    session, clock, factory, provider, tmp_path
) -> None:
    from paralax.orchestrator.linkedin_rehearsal import play

    clock.set(MON_1000_DUBAI)
    world = w.make_world(session, clock, settings={"gap_min": 5, "gap_max": 6})
    w.upload(session, clock, world, "l.csv", w.csv_bytes(w.person_rows(1)), blob_dir=str(tmp_path))
    w.start(session, clock, world)
    play(factory, clock, provider, until=clock.now() + timedelta(hours=2), rng=random.Random(7))  # noqa: S311
    assert [inv[1] for inv in provider.invitations] == ["ACoAA-person-000"]
    provider.accept(w.ACCOUNT_REF, "ACoAA-person-000", dated=False)
    clock.set(clock.now() + timedelta(hours=5))
    with factory() as s:
        out = la.poll_acceptances(s, clock, rng=_rng())
        s.commit()
        assert out["accepted"] == 1
        note = _note(s, "person-000")
        assert note.gate_results["send_only"]["accepted_time_estimated"] is True
        cp = _cp(s, "person-000")
        assert cp.linkedin_connected_at.replace(tzinfo=UTC) == clock.now()


def test_accept_holds_the_rest_of_the_company_at_once(session, clock, provider, tmp_path) -> None:
    world = _handover(session, clock, tmp_path, sent=1, to_send=2, per_company=3, when="2026-11-02 10:00")
    w.start(session, clock, world)
    provider.accept(w.ACCOUNT_REF, "person-000", at=datetime(2026, 11, 3, tzinfo=UTC))
    out = _poll(session, clock)
    assert out["accepted"] == 1 and out["held"] == 2
    for slug in ("person-001", "person-002"):
        note = _note(session, slug)
        assert note.status == "blocked"
        assert note.gate_results["send_only"]["outcome"] == "held"
    assert svc.counts(session, world.campaign_id)["held"] == 2


def test_testing_mode_makes_no_linkedin_call(session, clock, provider, tmp_path) -> None:
    from paralax.services.ops import set_go_live_hold

    _handover(session, clock, tmp_path, sent=2, when="2026-11-02 10:00")
    set_go_live_hold(session, held=True, user=None, actor="test", clock=clock)
    session.commit()
    out = _poll(session, clock)
    assert out == {"skipped": "testing mode is on"}
    assert not [c for c in provider.calls if c[0] in ("sent_invitations", "relations")]


def test_channel_problem_pauses_the_account_and_alerts(session, clock, provider, tmp_path) -> None:
    world = _handover(session, clock, tmp_path, sent=1, when="2026-11-02 10:00")
    provider.fail_next = ChannelProblem("unipile v2 GET -> 403", account_id=w.ACCOUNT_REF)
    out = _poll(session, clock)
    assert out["paused"] == 1
    assert session.get_one(SendingAccount, world.account_id).status == "paused"
    assert session.scalars(select(Alert).where(Alert.kind == "sending_paused")).first() is not None
    assert _cp(session, "person-000").linkedin_connected_at is None
    # a paused account is not checked again
    calls = len(provider.calls)
    clock.set(clock.now() + timedelta(hours=4))
    _poll(session, clock)
    assert len(provider.calls) == calls


def test_no_requests_means_no_call_and_a_draft_campaign_is_not_checked(
    session, clock, provider, tmp_path
) -> None:
    world = _handover(session, clock, tmp_path, sent=1, when="2026-11-02 10:00")
    session.get_one(Campaign, world.campaign_id).status = "draft"
    session.commit()
    _poll(session, clock)
    assert provider.calls == []


def test_scheduler_queues_the_poll_and_the_handler_runs(session, clock, factory, provider, tmp_path) -> None:
    from paralax.core.config import Settings
    from paralax.orchestrator.scheduler import Scheduler
    from paralax.orchestrator.worker import HANDLER_MODULES

    assert "paralax.orchestrator.linkedin_acceptance" in HANDLER_MODULES
    Scheduler(
        factory, clock, settings=Settings(_env_file=None, paralax_env="test"), holder_id="scheduler:t:1"
    ).tick()
    with factory() as s:
        assert s.scalars(select(Job).where(Job.kind == la.JOB_KIND)).first() is not None
