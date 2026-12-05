"""The Replies inbox: every reply across channels in plain words; answering only ever queues a send."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from paralax.db.events import record_event
from paralax.db.models import ContactPoint, HumanTask, Job, Lead, Message, Person, SendAttempt
from paralax.domain.suppression import suppress_person_everywhere
from paralax.orchestrator.gates.runner import run_send_gates
from tests.guardrails.builders import build_world
from tests.web.helpers import post
from tests.web.test_readable_pages import assert_no_ids, visible_text

CM = "conversation_manager"


def _inbound(s, lead, *, channel, body, at, cp=None, thread=None, label=None, reply_id=None):  # type: ignore[no-untyped-def]
    m = Message(
        lead_id=lead.id,
        channel=channel,
        direction="in",
        contact_point_id=cp.id if cp is not None else None,
        thread_id=thread.id if thread is not None else None,
        subject="Re: Acme Motors: WhatsApp reply time" if channel == "email" else "",
        body=body,
        status="delivered",
        received_at=at,
    )
    if label:
        m.gate_results = {
            CM: {"applied": True, "label": label, "confidence": 0.93, "reply_message_id": reply_id}
        }
    s.add(m)
    s.flush()
    return m


def _classified(s, lead, msg, label, reasons, clock, reply_id=None):  # type: ignore[no-untyped-def]
    record_event(
        s,
        entity_type="lead",
        entity_id=lead.id,
        type="conversation.classified",
        actor_type="agent",
        actor_id=CM,
        campaign_id=lead.campaign_id,
        payload={
            "label": label,
            "confidence": 0.93,
            "handover_reasons": reasons,
            "message_id": msg.id,
            "reply_message_id": reply_id,
        },
        clock=clock,
    )


def _agent_reply(s, lead, inbound, *, kind, status, account=None):  # type: ignore[no-untyped-def]
    m = Message(
        lead_id=lead.id,
        channel=inbound.channel,
        direction="out",
        sending_account_id=account.id if account is not None else None,
        body="Good question, Ronit will come back to you on that shortly."
        if kind == "holding_line"
        else "Here is a link to pick a time.",
        status=status,
        sent_at=inbound.received_at + timedelta(minutes=2) if status == "sent" else None,
    )
    m.gate_results = {"is_reply": True, CM: {"kind": kind, "in_reply_to": inbound.id}}
    s.add(m)
    s.flush()
    return m


def _inbox_world(factory, clock):  # type: ignore[no-untyped-def]
    """Feras (email, asked about price, handed over), Omar (WhatsApp, interested, auto-replied) and
    Sara (LinkedIn, asked us to stop: suppressed everywhere)."""
    s = factory()
    w = build_world(s, clock)
    now = clock.now()
    w.message.status = "sent"
    w.message.sent_at = now - timedelta(days=1)
    w.lead.state = "replied"

    # Feras, email: a pricing question the agent handed over with a holding reply
    feras_in = _inbound(
        s,
        w.lead,
        channel="email",
        body="How much does this cost per month?",
        at=now - timedelta(hours=1),
        cp=w.cp,
        thread=w.thread,
    )
    holding = _agent_reply(s, w.lead, feras_in, kind="holding_line", status="approved", account=w.account)
    feras_in.gate_results = {
        CM: {"applied": True, "label": "question", "confidence": 0.91, "reply_message_id": holding.id}
    }
    _classified(s, w.lead, feras_in, "question", ["pricing"], clock, holding.id)
    task = HumanTask(
        kind="escalation_reply",
        campaign_id=w.campaign.id,
        lead_id=w.lead.id,
        reason=(
            "Conversation Manager handover: pricing\n"
            f"Company page: /companies/{w.company.id}\n"
            "Sent automatically (holding_line): Good question, Ronit will come back to you on that shortly.\n"
            "Suggested reply (not sent): Our plans start at a fixed monthly fee; happy to walk you through."
        ),
        due_at=now + timedelta(hours=4),
        status="open",
    )
    s.add(task)

    # Omar, WhatsApp: interested, the agent sent the booking link
    wa_cp = ContactPoint(
        person_id=w.other_person.id,
        company_id=w.other_company.id,
        channel="whatsapp",
        value_normalized="+971502222222",
        verification="verified",
        publicly_listed=True,
    )
    s.add(wa_cp)
    s.flush()
    w.other_lead.state = "replied"
    omar_in = _inbound(
        s,
        w.other_lead,
        channel="whatsapp",
        body="Yes interested, send me the details",
        at=now - timedelta(hours=2),
        cp=wa_cp,
    )
    booking = _agent_reply(s, w.other_lead, omar_in, kind="booking_link", status="sent")
    omar_in.gate_results = {
        CM: {"applied": True, "label": "positive", "confidence": 0.95, "reply_message_id": booking.id}
    }
    _classified(s, w.other_lead, omar_in, "positive", [], clock, booking.id)

    # Sara, LinkedIn: asked us to stop
    sara = Person(company_id=w.company.id, full_name="Sara Nasser", title="Marketing Manager")
    s.add(sara)
    s.flush()
    sara_lead = Lead(
        campaign_id=w.campaign.id, person_id=sara.id, campaign_company_id=w.cc.id, state="do_not_contact"
    )
    li_cp = ContactPoint(
        person_id=sara.id,
        company_id=w.company.id,
        channel="linkedin",
        value_normalized="linkedin.com/in/saranasser",
        verification="verified",
    )
    s.add_all([sara_lead, li_cp])
    s.flush()
    sara_in = _inbound(
        s,
        sara_lead,
        channel="linkedin",
        body="Please stop messaging me.",
        at=now - timedelta(minutes=30),
        cp=li_cp,
        label="opt_out",
    )
    _classified(s, sara_lead, sara_in, "opt_out", [], clock)
    suppress_person_everywhere(
        s, sara.id, "opt_out", source=f"inbound:{sara_in.id}", created_by="agent:cm", clock=clock
    )
    s.commit()
    ids = {
        "feras": w.lead.id,
        "omar": w.other_lead.id,
        "sara": sara_lead.id,
        "task": task.id,
        "feras_person": w.person.id,
        "account": w.account.id,
        "cp": w.cp.id,
        "thread": w.thread.id,
        "feras_in": feras_in.id,
    }
    s.close()
    return ids


def _out_messages(factory, lead_id):  # type: ignore[no-untyped-def]
    with factory() as s:
        return [
            m
            for m in s.scalars(select(Message).where(Message.lead_id == lead_id, Message.direction == "out"))
            if (m.gate_results or {}).get("inbox")
        ]


def test_nav_has_replies_after_approvals(member_client) -> None:
    page = member_client.get("/inbox").text
    # simplified sidebar (owner, 5 Dec 2026): Leads is no longer a menu item; Replies still follows Approvals
    assert page.index('href="/approvals"') < page.index('href="/inbox"') < page.index('href="/analytics"')
    assert ">Replies<" in page


def test_list_shows_replies_across_channels_in_plain_words(member_client, factory, clock) -> None:
    ids = _inbox_world(factory, clock)
    page = member_client.get("/inbox?show=all").text
    text = visible_text(page)
    for words in (
        "Feras Haddad",
        "Omar Saleh",
        "Sara Nasser",
        "Email",
        "WhatsApp",
        "LinkedIn",
        "How much does this cost per month?",
        "Yes interested, send me the details",
        "Please stop messaging me.",
        "Asked about price",
        "Interested",
        "Asked us to stop",
        "Sent a holding reply; waiting for you",
        "Sent the booking link",
        "Opted out: blocked everywhere",
    ):
        assert words in text, words
    # latest reply first: Sara (30 min ago), Feras (1 h), Omar (2 h)
    assert text.index("Sara Nasser") < text.index("Feras Haddad") < text.index("Omar Saleh")
    assert f'href="/inbox/{ids["feras"]}"' in page
    assert_no_ids(page)

    needs = visible_text(member_client.get("/inbox").text)  # default: Needs me
    assert "Feras Haddad" in needs and "Omar Saleh" not in needs and "Sara Nasser" not in needs
    opted = visible_text(member_client.get("/inbox?show=opted_out").text)
    assert "Sara Nasser" in opted and "Feras Haddad" not in opted
    wa = visible_text(member_client.get("/inbox?show=all&channel=whatsapp").text)
    assert "Omar Saleh" in wa and "Feras Haddad" not in wa and "Sara Nasser" not in wa


def test_conversation_view_shows_thread_and_open_task_without_ids(member_client, factory, clock) -> None:
    ids = _inbox_world(factory, clock)
    page = member_client.get(f"/inbox/{ids['feras']}").text
    text = visible_text(page)
    assert "Mystery-shopped Acme Motors".lower() in text.lower()  # our first message
    assert "How much does this cost per month?" in text  # their reply
    assert "The agent replied" in text and "Good question, Ronit will come back to you" in text
    assert "Waiting for you" in text and "Asked about price" in text
    assert "Our plans start at a fixed monthly fee" in text  # the agent's suggested draft, prefilled
    assert 'name="body"' in page and f'action="/inbox/{ids["feras"]}/reply"' in page
    assert f'action="/inbox/tasks/{ids["task"]}"' in page
    assert_no_ids(page)


def test_answer_queues_a_send_job_and_the_gate_still_applies(member_client, factory, clock) -> None:
    ids = _inbox_world(factory, clock)
    r = post(
        member_client,
        f"/inbox/{ids['feras']}/reply",
        {"body": "It is a fixed monthly fee. Shall I send the price sheet?"},
        page="/inbox",
    )
    assert r.status_code == 303 and r.headers["location"] == f"/inbox/{ids['feras']}"
    [msg] = _out_messages(factory, ids["feras"])
    assert msg.status == "approved"  # queued, not sent
    assert msg.gate_results["is_reply"] is True
    assert msg.gate_results["inbox"]["in_reply_to"] == ids["feras_in"]
    assert msg.channel == "email" and msg.subject == "Re: Acme Motors: WhatsApp reply time"
    assert (msg.sending_account_id, msg.contact_point_id, msg.thread_id) == (
        ids["account"],
        ids["cp"],
        ids["thread"],
    )
    with factory() as s:
        jobs = [
            j
            for j in s.scalars(select(Job).where(Job.kind == "message.send"))
            if j.payload.get("message_id") == msg.id
        ]
        assert len(jobs) == 1 and jobs[0].status == "queued"
        assert s.scalars(select(SendAttempt)).first() is None  # nothing went to a provider
        assert s.get(HumanTask, ids["task"]).status == "done"

    page = member_client.get(f"/inbox/{ids['feras']}").text
    text = visible_text(page)
    assert "Your answer is queued on Email" in text
    assert "You answered" in text and "waiting to send" in text
    assert "Nothing is waiting for you on this conversation." in text
    assert "Feras Haddad" not in visible_text(member_client.get("/inbox").text)  # no longer needs me

    # the person opts out before the job runs: the send gate (Do not contact) blocks the queued answer
    with factory() as s:
        suppress_person_everywhere(
            s, ids["feras_person"], "opt_out", source="test", created_by="test", clock=clock
        )
        s.flush()
        report = run_send_gates(s, s.get(Message, msg.id), clock=clock)
        assert not report.allowed
        assert any(r.startswith("dnc:suppressed:person:opt_out") for r in report.reasons("dnc"))
        s.rollback()


def test_opted_out_conversation_cannot_be_answered(admin_client, factory, clock) -> None:
    ids = _inbox_world(factory, clock)
    page = admin_client.get(f"/inbox/{ids['sara']}").text
    text = visible_text(page)
    assert "You can't answer this person." in text and "asked us to stop" in text
    assert 'name="body"' not in page
    assert_no_ids(page)

    r = post(admin_client, f"/inbox/{ids['sara']}/reply", {"body": "Sorry to bother you"}, page="/inbox")
    assert r.status_code == 303
    assert _out_messages(factory, ids["sara"]) == []
    with factory() as s:
        assert not [
            j for j in s.scalars(select(Job).where(Job.lead_id == ids["sara"], Job.kind == "message.send"))
        ]
    assert "Not sent. This person asked us to stop" in visible_text(
        admin_client.get(f"/inbox/{ids['sara']}").text
    )


def test_empty_answer_is_refused(member_client, factory, clock) -> None:
    ids = _inbox_world(factory, clock)
    post(member_client, f"/inbox/{ids['feras']}/reply", {"body": "   "}, page="/inbox")
    assert _out_messages(factory, ids["feras"]) == []
    with factory() as s:
        assert s.get(HumanTask, ids["task"]).status == "open"


def test_task_can_be_dismissed_or_marked_done(admin_client, factory, clock) -> None:
    ids = _inbox_world(factory, clock)
    r = post(admin_client, f"/inbox/tasks/{ids['task']}", {"status": "dismissed"}, page="/inbox")
    assert r.status_code == 303 and r.headers["location"] == f"/inbox/{ids['feras']}"
    with factory() as s:
        task = s.get(HumanTask, ids["task"])
        assert task.status == "dismissed" and task.result
    assert "Feras Haddad" not in visible_text(admin_client.get("/inbox").text)
    assert "Nothing is waiting for you" in visible_text(admin_client.get("/inbox").text)

    post(admin_client, f"/inbox/tasks/{ids['task']}", {"status": "done"}, page="/inbox")  # already closed
    with factory() as s:
        assert s.get(HumanTask, ids["task"]).status == "dismissed"


def test_answer_needs_csrf(member_client, factory, clock) -> None:
    ids = _inbox_world(factory, clock)
    r = member_client.post(f"/inbox/{ids['feras']}/reply", data={"body": "hi"}, follow_redirects=False)
    assert r.status_code == 403
    assert _out_messages(factory, ids["feras"]) == []


def test_inbox_requires_login(client) -> None:
    r = client.get("/inbox", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
