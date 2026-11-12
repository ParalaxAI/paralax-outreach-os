"""One campaign from the brief to a signed client, on the REAL pipeline with fakes at the edges (12 Nov 2026,
owner: "make sure everything works end to end"):

brief approved (Gate 1) → research → reports → target list approved (Gate 2) → contacts → drafts → sample
approved (Gate 3) → sends through the pool, every gate and the outbox onto the simulated WhatsApp → a prospect
replies asking to meet → the Conversation Manager classifies it and answers with the tagged booking link
(through the same gates) → the booking provider's webhook books the meeting → the owner records the proposal
and the win → the Analyst's hourly look runs → the dashboard (office, panel, Workflow, Analytics, Costs,
Results, Leads) shows the same story.
"""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import func, select

import paralax.training  # noqa: F401  (real modules first; tests/web/fakes.py is not used here)
from paralax.adapters.capabilities.booking import lead_ref
from paralax.adapters.impl.booking_fake import DEFAULT_LINK, FakeBooking
from paralax.agents.registry import agent_job_handler
from paralax.core.clock import FrozenClock
from paralax.core.config import Settings
from paralax.db.models import AdapterBinding, Event, Job, Lead, Message, User
from paralax.services import analytics, office
from paralax.services.booking import handle_booking_event
from paralax.services.lead_outcomes import record_outcome
from paralax.web.app import create_app
from tests.agents.conversation_manager.world import llm_with, qualify
from tests.e2e.test_whatsapp_campaign import (  # noqa: F401  (the fixture is used by name)
    SETTINGS,
    _approve,
    _failed,
    _run_to_sample,
    _send_day,
    _start,
    demo_day2,
    fakes,
)

MEETING = "Sounds interesting, can we set up a short call next week?"


def test_a_campaign_runs_from_the_brief_to_a_signed_client(factory, fakes) -> None:  # noqa: F811
    clock = FrozenClock(demo_day2.START)
    admin_id, campaign_id = _start(factory, clock, held=False)
    with factory() as s:  # the campaign's booking link (Cal.com/Calendly in real life)
        s.add(AdapterBinding(capability="booking", implementation="fake", config={}, campaign_id=campaign_id))
        s.commit()

    # Gates 1-3 and the first sends
    worker = _run_to_sample(factory, clock, admin_id)
    _approve(factory, clock, admin_id, "message_sample")
    _send_day(factory, clock, worker, SETTINGS)
    assert _failed(factory) == []
    with factory() as s:
        sent = s.scalars(select(Message).where(Message.direction == "out", Message.status == "sent")).all()
        assert sent
        first = sent[0]
        lead_id = first.lead_id

    # a prospect replies asking to meet; the Conversation Manager answers with the booking link
    llm = llm_with({MEETING: {"label": "meeting_request", "confidence": 0.95}})
    with factory() as s:
        qualify(s, clock, llm)
        s.commit()
    agent_job_handler("conversation_manager", llm_factory=lambda jctx, job: llm)
    try:
        chat = next(iter(fakes.chats.values()))
        fakes.now = clock.now()
        fakes.receive(chat.chat_id, MEETING)
        # replies go out 09:00-21:00 Dubai only (locked rule): the answer waits for the window
        _send_day(factory, clock, worker, SETTINGS, steps=24)
    finally:
        agent_job_handler("conversation_manager")
    assert _failed(factory) == []
    with factory() as s:
        inbound = s.scalars(select(Message).where(Message.direction == "in")).all()
        assert [m.body for m in inbound] == [MEETING]
        lead_id = inbound[0].lead_id
        replies = s.scalars(
            select(Message).where(
                Message.lead_id == lead_id, Message.direction == "out", Message.is_first_touch.is_(False)
            )
        ).all()
        tagged = f"{DEFAULT_LINK}?ref=plx-{lead_id}"
        assert any(tagged in (m.body or "") for m in replies), [(m.status, m.body) for m in replies]
        assert any(m.status == "sent" for m in replies if tagged in (m.body or "")), (
            "the link went through the gates"
        )
        assert s.get_one(Lead, lead_id).state in ("replied", "warm")

    # the provider's webhook books the meeting (agents never book for anyone); the owner records the rest
    with factory() as s:
        ev = FakeBooking().parse_event(
            {
                "event": "booked",
                "uid": "e2e-1",
                "ref": lead_ref(lead_id),
                "start": "2026-11-16T10:00:00+04:00",
            }
        )
        assert handle_booking_event(s, ev, clock=clock)["result"] == "booked"
        s.commit()
    with factory() as s:
        lead = s.get_one(Lead, lead_id)
        assert lead.state == "meeting_booked"
        for outcome in ("meeting_attended", "proposal_sent", "deal_won"):
            record_outcome(s, lead, outcome, user_id=admin_id, clock=clock)
            s.commit()
        assert s.get_one(Lead, lead_id).state == "won"
        history = [
            e.type
            for e in s.scalars(select(Event).where(Event.entity_id == lead_id).order_by(Event.occurred_at))
        ]
        assert "meeting.booked" in history and history.count("lead.state_changed") >= 4

    # the Analyst's hourly look runs (it reviews only when a result triggers it)
    _send_day(factory, clock, worker, SETTINGS, steps=6)
    assert _failed(factory) == []
    with factory() as s:
        looks = s.scalar(
            select(func.count(Job.id)).where(Job.kind == "analyst.review", Job.status == "succeeded")
        )
        assert looks and looks > 0

    # the numbers agree everywhere
    with factory() as s:
        people = {st["key"]: st["n"] for st in analytics.summary(s, campaign_id)["people"]}
        assert people["reached"] == len(sent) and people["replied"] == 1
        assert people["meeting"] == 1 and people["won"] == 1
        wall = {r["key"]: r["n"] for r in office.office_counters(s)["funnel"]}
        assert wall["reached"] == people["reached"] and wall["meeting"] == 1
        cm = next(
            d for d in office.office_state(s, clock.now())["desks"] if d["name"] == "conversation_manager"
        )
        assert cm["status"] in ("idle", "working", "waiting")

    # and every page renders on it (local preview sign-in: dev + localhost, the admin's own account)
    with factory() as s:
        admin_email = s.get_one(User, admin_id).email
    settings = Settings(
        _env_file=None,
        paralax_env="dev",
        secret_key="e2e-secret-not-for-prod",  # noqa: S106 - test value
        paralax_dev_autologin=admin_email,
    )
    app = create_app(factory=factory, settings=settings, clock=clock)
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        for path in (
            "/",
            "/?agent=conversation_manager",
            "/?agent=copywriter&tab=technical",
            "/workflow",
            f"/analytics?campaign={campaign_id}",
            f"/outreach?campaign={campaign_id}",
            "/costs",
            "/results",
            f"/leads/{lead_id}",
            "/campaigns",
            "/approvals",
            "/inbox",
            "/agents",
        ):
            r = c.get(path, follow_redirects=False)
            assert r.status_code == 200, (path, r.status_code)
        page = c.get(f"/analytics?campaign={campaign_id}").text
        assert "Client won" in page and "100%" in page
