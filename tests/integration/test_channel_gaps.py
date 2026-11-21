"""Per-channel gaps (owner, 21 Nov 2026): WhatsApp first messages always carry the video (ticked when the
draft is saved), LinkedIn sends the message only after the invite is accepted (the acceptance queues it,
once), and email never carries a video."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from paralax.agents.copywriter.agent import _linkedin_accepted
from paralax.agents.copywriter.persist import persist
from paralax.db.models import ChatMessage, Event, Job, Message, MessageBatch, Sequence
from paralax.orchestrator import chat_sends
from paralax.orchestrator.gates.runner import run_send_gates
from paralax.services import message_video as mv
from tests.guardrails.builders import build_world

BODY = "Hi Feras, Ali from Paralax. Your first WhatsApp reply took 126 minutes. Want to see it?"


def _result(w, channel: str, *, batch_id: str | None = None) -> dict:
    return {
        "lead_id": w.lead.id,
        "step": "jab1",
        "channel": channel,
        "decision": "write",
        "batch_id": batch_id,
        "message": {
            "subject": "Acme vs peers" if channel == "email" else "",
            "body": BODY,
            "claims": [{"claim_text": "126 minutes", "finding_id": w.finding.id}],
        },
    }


def _draft(session, clock, w, channel: str, *, batch_id: str | None = None) -> Message:
    out = persist(session, _result(w, channel, batch_id=batch_id), campaign_id=w.campaign.id, clock=clock)
    return session.get_one(Message, out["message_id"])


# ---------------------------------------------------------------- WhatsApp: always the video


def test_a_whatsapp_first_message_is_ticked_with_the_category_video(session, clock) -> None:
    w = build_world(session, clock, channel="whatsapp")  # "Acme Motors LLC": a car dealer
    m = _draft(session, clock, w, "whatsapp")
    assert m.video_enabled is True and m.video_template == mv.CAR and m.video_file == ""
    ev = session.scalars(
        select(Event).where(Event.entity_id == m.id, Event.type == "message.video_ticked")
    ).one()
    assert ev.payload["auto"] is True and ev.payload["default_kind"] is False
    assert mv.video_status(m, session)["default_kind"] is False


def test_no_category_match_still_ticks_with_the_default_kind_and_says_so(session, clock) -> None:
    w = build_world(session, clock, channel="whatsapp")
    w.company.name = "Smile Dental Clinic"
    session.flush()
    m = _draft(session, clock, w, "whatsapp")
    assert m.video_enabled is True and m.video_template == mv.DEFAULT_TEMPLATE
    assert mv.video_status(m, session)["default_kind"] is True


def test_an_auto_ticked_video_not_made_yet_does_not_hold_the_send(session, clock) -> None:
    # owner decision (21 Nov 2026): the text goes on its own when the video is not made
    w = build_world(session, clock, channel="whatsapp")
    m = _draft(session, clock, w, "whatsapp")
    assert m.video_enabled is True
    assert "content:video_not_rendered" not in run_send_gates(session, m, clock=clock).reasons()


def test_the_owners_untick_survives_a_redraft(session, clock) -> None:
    w = build_world(session, clock, channel="whatsapp")
    m = _draft(session, clock, w, "whatsapp")
    mv.set_enabled(session, m, False, user_id="owner", clock=clock)
    again = _draft(session, clock, w, "whatsapp")
    assert again.id == m.id and again.video_enabled is False


@pytest.mark.parametrize("channel", ["email", "linkedin_note"])
def test_other_channels_never_get_a_video(session, clock, channel: str) -> None:
    w = build_world(session, clock, channel="email" if channel == "email" else "linkedin")
    m = _draft(session, clock, w, channel)
    assert m.video_enabled is False and m.video_template == ""
    assert mv.auto_tick(session, m, clock=clock) is False


def test_email_stays_plain_text_with_no_video_or_link(session, clock) -> None:
    w = build_world(session, clock, channel="email")
    w.message.status = "failed"  # the builder's own message is not ours
    m = _draft(session, clock, w, "email")
    assert m.video_enabled is False and "http" not in m.body
    m.video_enabled, m.video_file = True, "video/ab/" + "0" * 64  # forced: the gate still refuses it
    assert "content:video_channel_unsupported" in run_send_gates(session, m, clock=clock).reasons()


def test_the_copywriter_chat_says_how_many_videos_are_still_to_make(session, clock) -> None:
    w = build_world(session, clock, channel="whatsapp")
    batch = MessageBatch(campaign_id=w.campaign.id, channel="whatsapp", planned_for="2026-11-09")
    session.add(batch)
    session.flush()
    _draft(session, clock, w, "whatsapp", batch_id=batch.id)
    info = mv.batch_videos(session, batch.id)
    assert info["total"] == 1 and info["made"] == 0 and len(info["missing"]) == 1
    notes = session.scalars(select(ChatMessage).where(ChatMessage.agent == "copywriter")).all()
    assert len(notes) == 1 and notes[0].body.startswith("1 of 1 WhatsApp video")
    assert "Make all videos" in notes[0].body


def test_no_chat_note_while_other_drafts_of_the_batch_are_still_coming(session, clock) -> None:
    from paralax.orchestrator.queue import enqueue

    w = build_world(session, clock, channel="whatsapp")
    batch = MessageBatch(campaign_id=w.campaign.id, channel="whatsapp", planned_for="2026-11-09")
    session.add(batch)
    session.flush()
    for i in range(2):
        enqueue(
            session,
            kind="agent.copywriter",
            payload={"input": {"batch_id": batch.id}},
            idempotency_key=f"cw-open-{i}",
            clock=clock,
        )
    _draft(session, clock, w, "whatsapp", batch_id=batch.id)
    assert session.scalars(select(ChatMessage).where(ChatMessage.agent == "copywriter")).first() is None


# ---------------------------------------------------------------- LinkedIn: the message after the invite


@pytest.fixture
def li(session, clock):
    w = build_world(session, clock, channel="linkedin")
    w.message.linkedin_kind = "connection_note"
    w.message.status = "sent"
    w.lead.state = "contacted"
    session.flush()
    return w


def _cw_jobs(session) -> list[Job]:
    return list(session.scalars(select(Job).where(Job.kind == "agent.copywriter")))


def test_an_accepted_invite_queues_exactly_one_linkedin_message_draft(session, clock, li) -> None:
    chat_sends.mark_linkedin_connected(session, li.cp, li.account, clock=clock)
    jobs = _cw_jobs(session)
    assert len(jobs) == 1
    inp = jobs[0].payload["input"]
    assert inp["lead_id"] == li.lead.id and inp["step"] == "jab1" and inp["channel"] == "linkedin_message"
    assert inp["linkedin_connected"] is True and inp["contact_point_id"] == li.cp.id
    assert jobs[0].idempotency_key == chat_sends.post_accept_job_key(li.lead.id)
    batch = session.get_one(MessageBatch, inp["batch_id"])
    assert batch.channel == "linkedin" and batch.status == "drafting"  # its sample goes to the owner (Gate 3)
    sample = session.scalars(select(Job).where(Job.kind == "pipeline.request_sample")).one()
    assert sample.payload["batch_id"] == batch.id

    # idempotent: a second detection (or a re-run) queues nothing more
    chat_sends.mark_linkedin_connected(session, li.cp, li.account, clock=clock)
    assert chat_sends.queue_post_accept_messages(session, li.cp, clock=clock) == []
    assert len(_cw_jobs(session)) == 1
    assert len(session.scalars(select(Job).where(Job.kind == "pipeline.request_sample")).all()) == 1

    notes = session.scalars(select(ChatMessage).where(ChatMessage.agent == "channel_operator")).all()
    assert len(notes) == 1 and "Feras Haddad at Acme Motors LLC accepted" in notes[0].body


def test_a_reply_at_the_company_holds_the_post_accept_message(session, clock, li) -> None:
    session.add(Message(lead_id=li.lead.id, channel="linkedin", direction="in", body="Thanks, tell me more"))
    session.flush()
    chat_sends.mark_linkedin_connected(session, li.cp, li.account, clock=clock)
    assert _cw_jobs(session) == []


def test_no_draft_when_the_plan_has_no_linkedin_message_step(session, clock, li) -> None:
    plan = {
        "kind": "channel_plan",
        "decision": "plan",
        "sequence": [{"day": 0, "channel": "linkedin", "linkedin_kind": "connection_note"}],
    }
    session.add(Sequence(lead_id=li.lead.id, plan=plan, status="active"))
    session.flush()
    chat_sends.mark_linkedin_connected(session, li.cp, li.account, clock=clock)
    assert _cw_jobs(session) == []


def test_a_planned_message_step_is_queued_not_before_its_day(session, clock, li) -> None:
    plan = {
        "kind": "channel_plan",
        "decision": "plan",
        "sequence": [
            {"day": 0, "channel": "linkedin", "linkedin_kind": "connection_note"},
            {"day": 5, "channel": "linkedin", "linkedin_kind": "message", "not_before_date": "2026-11-16"},
        ],
    }
    row = Sequence(lead_id=li.lead.id, plan=plan, status="active")
    session.add(row)
    session.flush()
    chat_sends.mark_linkedin_connected(session, li.cp, li.account, clock=clock)
    (job,) = _cw_jobs(session)
    assert job.payload["input"]["sequence_id"] == row.id
    assert job.payload["input"]["not_before"].startswith("2026-11-16T09:00")


def test_no_draft_without_a_sent_connection_note(session, clock) -> None:
    w = build_world(session, clock, channel="linkedin")  # the note was never sent
    chat_sends.mark_linkedin_connected(session, w.cp, w.account, clock=clock)
    assert _cw_jobs(session) == []


def test_the_copywriter_sees_the_acceptance_recorded_on_the_contact_point(session, clock, li) -> None:
    assert _linkedin_accepted(session, li.lead) is False
    chat_sends.mark_linkedin_connected(session, li.cp, li.account, clock=clock)
    assert _linkedin_accepted(session, li.lead) is True
    # the event on the contact point alone (no connected flag on the row) also counts
    li.cp.linkedin_connected_at = None
    session.flush()
    assert _linkedin_accepted(session, li.lead) is True


# ---------------------------------------------------------------- the chat poll finds the acceptance


def _poll_world(session, clock):
    from datetime import timedelta

    from paralax.adapters.impl.chat_fake import FakeChatProvider

    w = build_world(session, clock, channel="linkedin")
    w.account.provider_account_ref = "unipile-acc"
    w.lead.state = "contacted"
    w.cp.provider_ref = "ACoAAferas"
    w.message.linkedin_kind = "connection_note"
    w.message.status, w.message.sent_at = "sent", clock.now() - timedelta(days=1)
    session.flush()
    fake = FakeChatProvider(channel="linkedin", now=clock.now() - timedelta(hours=2))
    fake.add_account("unipile-acc")
    return w, fake


def test_the_poll_queues_the_post_accept_draft_once(session, clock) -> None:
    from paralax.orchestrator.chat_poll import poll_chats

    w, fake = _poll_world(session, clock)
    poll_chats(session, clock, inbox_for=lambda acc: fake)  # first connect: empty account
    fake.seed_chat("unipile-acc", "ACoAAferas")  # they accepted: a 1:1 chat appears
    res = poll_chats(session, clock, inbox_for=lambda acc: fake)
    assert res["connections"] == 1 and res["post_accept_drafts"] == 1
    poll_chats(session, clock, inbox_for=lambda acc: fake)
    assert len(_cw_jobs(session)) == 1


def test_a_reply_that_came_with_the_acceptance_holds_the_draft(session, clock) -> None:
    from paralax.orchestrator.chat_poll import poll_chats

    w, fake = _poll_world(session, clock)
    poll_chats(session, clock, inbox_for=lambda acc: fake)
    fake.seed_chat("unipile-acc", "ACoAAferas", text="Thanks for connecting, what is this about?")
    res = poll_chats(session, clock, inbox_for=lambda acc: fake)
    assert res["connections"] == 1
    assert session.scalars(select(Message).where(Message.direction == "in")).first() is not None
    assert _cw_jobs(session) == []


# ---------------------------------------------------------------- held for the video, released when made


def test_making_the_video_later_releases_a_send_held_only_for_it(session, clock, tmp_path) -> None:
    from paralax.storage.blobs import BlobStore

    # Since 21 Nov a missing video no longer holds a send; a message held under the old rule is still
    # released once its video is made.
    w = build_world(session, clock, channel="whatsapp")  # its batch is released (sample approved)
    mv.set_enabled(session, w.message, True, user_id=None, clock=clock, template="car")
    w.message.status = "blocked"
    w.message.gate_results = {"blocks": [{"gate": "content", "reason": mv.VIDEO_HOLD}]}
    session.flush()
    assert mv.held_for_video(w.message)
    assert mv.batch_videos(session, w.batch.id)["missing"] == [w.message.id]

    mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
    mv.attach(session, w.message, mp4, blobs=BlobStore(tmp_path), template="car", user_id=None, clock=clock)
    assert w.message.status == "approved"
    sends = session.scalars(select(Job).where(Job.kind == "message.send")).all()
    assert [j.payload["message_id"] for j in sends] == [w.message.id]


def test_a_send_blocked_for_other_reasons_is_not_released_by_a_video(session, clock, tmp_path) -> None:
    from paralax.storage.blobs import BlobStore

    w = build_world(session, clock, channel="whatsapp")
    w.message.status = "blocked"
    w.message.gate_results = {"blocks": [{"gate": "dnc", "reason": "dnc:suppressed"}]}
    w.message.video_enabled = True
    session.flush()
    mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
    mv.attach(session, w.message, mp4, blobs=BlobStore(tmp_path), template="car", user_id=None, clock=clock)
    assert w.message.status == "blocked"
    assert session.scalars(select(Job).where(Job.kind == "message.send")).first() is None
