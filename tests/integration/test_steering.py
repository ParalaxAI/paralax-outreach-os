"""Chat steering (owner, 30 Nov 2026): "the agent should follow exactly what I tell it in the chat even if
it's doing some work; it should read the chat and act accordingly first"."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from paralax.db.models import ChatMessage, Job, OwnerNote, TrailStep
from paralax.llm.fake import FakeLLM
from paralax.orchestrator import queue
from paralax.orchestrator.errors import InstructionsChanged
from paralax.orchestrator.queue import enqueue
from paralax.services import agent_chat, owner_notes, steering
from paralax.services.trail import TrailAdapters, TrailRecorder
from tests.integration.test_agent_chat import _campaign, _company


def _say(session, clock, agent, camp, body):  # type: ignore[no-untyped-def]
    return agent_chat.post_owner_message(
        session, agent=agent, campaign_id=camp.id, body=body, user_id=None, clock=clock
    )


def _answer(session, clock, msg, **reply):  # type: ignore[no-untyped-def]
    llm = FakeLLM({"chat.reply": {"reply": "Will do.", **reply}})
    return agent_chat.answer(session, msg, llm=llm, clock=clock)


# ------------------------------------------------------------------------------------------ the reply


def test_dont_use_x_use_y_becomes_two_enforced_rules(session, clock) -> None:
    camp = _campaign(session)
    co = _company(session, camp, "Atlantis The Palm")
    msg = _say(session, clock, "proxy_researcher", camp, "don't use booking.com, use their own site instead")
    out = _answer(
        session,
        clock,
        msg,
        rules=[
            {"kind": "block_source", "domain": "https://www.booking.com/"},
            {"kind": "use_source", "url": "https://atlantisthepalm.ae/contact", "company_id": co.id},
            {"kind": "use_source", "url": "not a url"},
        ],
    )
    notes = session.scalars(select(OwnerNote).order_by(OwnerNote.created_at)).all()
    assert [(n.kind, n.params) for n in notes] == [
        ("block_source", {"host": "booking.com"}),
        ("use_source", {"url": "https://atlantisthepalm.ae/contact", "company_id": co.id}),
    ]
    reply = session.scalars(select(ChatMessage).where(ChatMessage.author == "agent")).one()
    assert "What I did:" in reply.body
    assert "Blocked booking.com for every agent in this campaign" in reply.body
    assert "Not understood, so not saved: use source (not a url)" in reply.body
    assert out["rules"] == ["block_source", "use_source"]


def test_an_instruction_breaking_a_locked_rule_saves_nothing(session, clock) -> None:
    camp = _campaign(session)
    msg = _say(session, clock, "copywriter", camp, "send them messages on Saturday too")
    _answer(session, clock, msg, note="Send on Saturdays", rules=[{"kind": "rewrite_drafts"}])
    assert session.scalars(select(OwnerNote)).all() == []
    reply = session.scalars(select(ChatMessage).where(ChatMessage.author == "agent")).one()
    assert "Saved nothing: that would break a locked rule" in reply.body


# ------------------------------------------------------------------------ read the chat first


def test_a_queued_job_waits_for_the_owners_message_then_resumes(session, clock) -> None:
    camp = _campaign(session)
    job = enqueue(session, kind="agent.qualifier", idempotency_key="q", campaign_id=camp.id, clock=clock)
    msg = _say(session, clock, "qualifier", camp, "focus on big dealers")
    assert steering.park_if_pending(session, job, "qualifier") is not None
    assert job.status == "waiting" and job.waiting_for == f"chat:{msg.id}"
    _answer(session, clock, msg, note="Focus on big dealers")
    assert job.status == "queued"


def test_the_hold_lifts_even_when_the_ai_fails(session, clock) -> None:
    camp = _campaign(session)
    job = enqueue(session, kind="agent.qualifier", idempotency_key="q", campaign_id=camp.id, clock=clock)
    msg = _say(session, clock, "qualifier", camp, "focus on big dealers")
    steering.park_if_pending(session, job, "qualifier")
    agent_chat.answer(session, msg, llm=FakeLLM({}), clock=clock)  # no canned reply: the AI "fails"
    assert msg.status == "answered" and job.status == "queued"


def test_a_team_message_never_holds_replies_to_prospects(session, clock) -> None:
    camp = _campaign(session)
    _say(session, clock, "", camp, "how is it going?")
    cm = enqueue(
        session, kind="agent.conversation_manager", idempotency_key="c", campaign_id=camp.id, clock=clock
    )
    ql = enqueue(session, kind="agent.qualifier", idempotency_key="q", campaign_id=camp.id, clock=clock)
    assert steering.park_if_pending(session, cm, "conversation_manager") is None
    assert steering.park_if_pending(session, ql, "qualifier") is not None


def test_running_work_restarts_on_a_new_instruction_without_using_an_attempt(session, clock) -> None:
    camp = _campaign(session)
    job = enqueue(session, kind="agent.qualifier", idempotency_key="q", campaign_id=camp.id, clock=clock)
    job.attempts = 1
    rec = TrailRecorder(agent="qualifier", clock=clock, campaign_id=camp.id, job_id=job.id)
    rec.guard = steering.Guard(session, "qualifier", camp.id, started_at=clock.now(), min_interval=0)

    class Web:
        def fetch(self, url: str) -> str:
            return "<html/>"

    web = TrailAdapters({"web_fetch": Web()}, rec)["web_fetch"]
    web.fetch("https://example.ae/")  # nothing new yet
    n = owner_notes.add_note(
        session,
        text="Weigh website quality more",
        agent="qualifier",
        campaign_id=camp.id,
        user_id=None,
        source_message_id=None,
        clock=clock,
    )
    n.created_at = clock.now() + timedelta(seconds=1)
    session.flush()
    try:
        web.fetch("https://example.ae/about")
        raise AssertionError("expected InstructionsChanged")
    except InstructionsChanged as exc:
        queue.fail(session, job, exc, clock=clock)
    assert job.status == "queued" and job.attempts == 0


def test_a_question_restarts_nothing(session, clock) -> None:
    camp = _campaign(session)
    guard = steering.Guard(session, "qualifier", camp.id, started_at=clock.now(), min_interval=0)
    msg = _say(session, clock, "qualifier", camp, "how's it going?")
    _answer(session, clock, msg)  # no note, no rules
    guard.check()  # does not raise


# ------------------------------------------------------------------------------------------ enforcement


def test_a_blocked_site_is_refused_for_every_agent_and_the_trail_says_why(session, clock) -> None:
    camp = _campaign(session)
    note = owner_notes.add_note(
        session,
        text="Do not use booking.com.",
        agent="proxy_researcher",
        campaign_id=camp.id,
        user_id=None,
        source_message_id=None,
        clock=clock,
        kind="block_source",
        params={"host": "booking.com"},
    )
    note.created_at = clock.now() - timedelta(minutes=1)
    rec = TrailRecorder(agent="buyer_mapper", clock=clock, campaign_id=camp.id, job_id="j")
    rec.guard = steering.Guard(session, "buyer_mapper", camp.id, started_at=clock.now(), min_interval=0)
    calls = []

    class Web:
        def fetch(self, url: str) -> str:
            calls.append(url)
            return "<html/>"

    class Listings:
        def search(self, platform: str, query: str) -> list:
            calls.append(platform)
            return []

    ad = TrailAdapters({"web_fetch": Web(), "listings": Listings()}, rec)
    for call in (
        lambda: ad["web_fetch"].fetch("https://secure.booking.com/hotel"),
        lambda: ad["listings"].search("booking.com", "hotels"),
    ):
        try:
            call()
            raise AssertionError("expected SourceBlocked")
        except steering.SourceBlocked:
            pass
    ad["web_fetch"].fetch("https://notbooking.com/")
    assert calls == ["https://notbooking.com/"]
    skips = [s for s in rec.steps if s.kind == "skip"]
    assert len(skips) == 2 and all(c.ref == note.id for s in skips for c in s.causes)


def test_redo_is_capped_and_never_touches_approved_companies(session, clock) -> None:
    from paralax.db.models import CampaignCompany
    from paralax.services import steering_effects

    camp = _campaign(session)
    cos = [_company(session, camp, f"Dealer {i}") for i in range(12)]
    approved = cos[0]
    session.scalars(
        select(CampaignCompany).where(CampaignCompany.company_id == approved.id)
    ).one().in_approved_target_list = True
    for co in cos:
        j = enqueue(
            session,
            kind="agent.proxy_researcher",
            idempotency_key=f"r:{co.id}",
            campaign_id=camp.id,
            company_id=co.id,
            clock=clock,
        )
        j.status = "succeeded"
        session.add(
            TrailStep(
                job_id=j.id,
                agent="proxy_researcher",
                campaign_id=camp.id,
                company_id=co.id,
                seq=1,
                at=clock.now(),
                kind="read",
                target="https://www.booking.com/x",
            )
        )
    session.flush()
    note = owner_notes.add_note(
        session,
        text="Do not use booking.com.",
        agent="",
        campaign_id=camp.id,
        user_id=None,
        source_message_id=None,
        clock=clock,
        kind="block_source",
        params={"host": "booking.com"},
    )
    msg = _say(session, clock, "proxy_researcher", camp, "don't use booking.com")
    lines = steering_effects.apply(session, msg, [note], clock)
    redos = session.scalars(select(Job).where(Job.idempotency_key.like("chat.steer:%"))).all()
    assert len(redos) == steering.STEERING_AUTO_REDO_MAX
    assert approved.id not in {j.company_id for j in redos}
    assert all(j.payload.get("steer") == note.id for j in redos)
    assert any("Not redone on its own: 2 more" in x for x in lines)
    assert sorted(c for _, c in note.params["held_redo"]) == sorted(
        [approved.id, *[c.id for c in cos[1:] if c.id not in {j.company_id for j in redos}]]
    )
