"""Locked Conversation Manager rules (CM-004, CM-006, CM-007, CM-010, CM-011, CM-016, CM-018, CM-028, CM-035,
CM-040): opt-outs at intake and from the classifier, complaints, auto-replies, truthful disclosure, handovers,
replies only through the gates, the stop rule, and one job per inbound message."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from paralax.db.models import (
    Alert,
    CampaignCompany,
    ContactPoint,
    Event,
    HumanTask,
    Job,
    Lead,
    Message,
)
from paralax.domain.suppression import is_suppressed, suppress_person_everywhere
from paralax.orchestrator.account_health import SIGNAL_EVENT
from paralax.orchestrator.gates.runner import run_send_gates
from tests.agents.conversation_manager.world import (
    cm_jobs,
    llm_with,
    make_world,
    qualify,
    receive,
    reply_messages,
    run_job,
)

pytestmark = pytest.mark.guardrail


def _c(label: str, conf: float = 0.95, **kw):  # noqa: ANN202
    return {"label": label, "confidence": conf, **kw}


def _run(w, msg, llm):  # noqa: ANN001, ANN202
    qualify(w.session, w.clock, llm)
    (job,) = cm_jobs(w.session, msg.id)
    return run_job(w.session, w.clock, job, llm)


def _tasks(w):  # noqa: ANN001, ANN202
    return list(w.session.scalars(select(HumanTask).where(HumanTask.lead_id == w.lead.id)))


# --------------------------------------------------------------------------------------------- opt-outs


@pytest.mark.parametrize(
    "text",
    [
        "STOP",
        "stop sending me these",
        "Please remove my number from your list",
        "توقف",
        "لا تراسلني",
        "احذف رقمي لو سمحت",
        "شيلوا رقمي من عندكم",
        "Pls stop, ما ابي رسايل",
        "Stop. Who is this?",
    ],
)
def test_stop_in_each_language_suppresses_everywhere_at_intake(session, clock, text) -> None:
    w = make_world(session, clock, channel="whatsapp")
    email = ContactPoint(
        person_id=w.person.id,
        company_id=w.company.id,
        channel="email",
        value_normalized="feras@acmemotors.ae",
        verification="verified",
    )
    session.add(email)
    session.flush()
    msg, res = receive(w, text)
    # immediately, before any model: suppressed on every channel, Do-not-contact, jobs cancelled
    assert res["opt_out"] is True
    assert is_suppressed(session, person_id=w.person.id)
    assert is_suppressed(session, contact_values=[("email", "feras@acmemotors.ae")])
    assert is_suppressed(session, contact_values=[("whatsapp", w.cp.value_normalized)])
    assert session.get(Lead, w.lead.id).state == "do_not_contact"
    # the Conversation Manager job is queued (not run): nothing above waited on the LLM
    (job,) = cm_jobs(session, msg.id)
    assert job.status == "queued"
    assert (msg.gate_results or {})["inbound"]["detector_opt_out"] is True


def test_classifier_only_opt_out_still_suppresses(session, clock) -> None:
    w = make_world(session, clock)
    text = "I'd rather not get these anymore, thanks"
    msg, res = receive(w, text)
    assert res["opt_out"] is False and not is_suppressed(session, person_id=w.person.id)
    out = _run(w, msg, llm_with({text: _c("opt_out", 0.93)}))
    assert out["output"]["label"] == "opt_out"
    assert is_suppressed(session, person_id=w.person.id)
    assert is_suppressed(session, contact_values=[("whatsapp", w.cp.value_normalized)])
    assert session.get(Lead, w.lead.id).state == "do_not_contact"
    assert (
        reply_messages(session, w.lead.id) == []
    )  # CM-013: no confirmation (Gate 2 blocks it; no exemption)


def test_detector_opt_out_is_never_cleared_by_the_classifier(session, clock) -> None:
    w = make_world(session, clock)
    msg, _ = receive(w, "STOP")
    out = _run(w, msg, llm_with({"STOP": _c("positive", 0.97)}))
    o = out["output"]
    assert o["detector_opt_out"] is True
    assert o["actions"]["suppress"] == "person" and o["actions"]["suppression_lifted"] is False
    assert "possible_false_opt_out" in o["actions"]["handover"]["reasons"]
    assert is_suppressed(session, person_id=w.person.id)
    assert session.get(Lead, w.lead.id).state == "do_not_contact"
    assert reply_messages(session, w.lead.id) == []
    assert (
        _tasks(w) and session.scalars(select(Alert).where(Alert.severity == "critical")).first() is not None
    )


def test_company_wide_opt_out_suppresses_the_company(session, clock) -> None:
    w = make_world(session, clock, channel="email")
    msg, _ = receive(w, "Please don't contact us again.")
    _run(w, msg, llm_with())
    assert is_suppressed(session, company_id=w.company.id)


# --------------------------------------------------------------------------------------------- complaints


def test_complaint_records_signals_hands_over_and_suppresses(session, clock) -> None:
    w = make_world(session, clock)
    msg, _ = receive(w, "This is spam. Reported.")
    out = _run(w, msg, llm_with())
    assert out["output"]["label"] == "complaint"
    kinds = sorted(
        e.payload["kind"]
        for e in session.scalars(
            select(Event).where(Event.type == SIGNAL_EVENT, Event.entity_id == w.account.id)
        )
    )
    assert kinds == ["complaint", "report"]
    assert is_suppressed(session, person_id=w.person.id)
    assert session.get(Lead, w.lead.id).state == "do_not_contact"
    tasks = _tasks(w)
    assert tasks and "complaint" in tasks[0].reason
    assert reply_messages(session, w.lead.id) == []  # no automated reply (CM-010)


def test_written_complaint_detector_missed_still_signals(session, clock) -> None:
    w = make_world(session, clock)
    text = "Great, another 'personal' message from a robot. Just what I needed."
    msg, res = receive(w, text)
    assert res["opt_out"] is False
    _run(w, msg, llm_with())
    signals = [e.payload["kind"] for e in session.scalars(select(Event).where(Event.type == SIGNAL_EVENT))]
    assert signals == ["complaint"]
    assert is_suppressed(session, person_id=w.person.id)


# --------------------------------------------------------------------------------------------- auto-replies


def test_whatsapp_away_message_does_not_mark_replied_or_lock(session, clock) -> None:
    w = make_world(session, clock)
    text = (
        "Thank you for contacting Al Noor Motors! Our team will get back to you shortly. Showroom hours: "
        "9am-9pm."
    )
    msg, res = receive(w, text, seconds_after=3)
    assert res.get("auto_reply") is True
    assert session.get(Lead, w.lead.id).state == "contacted"
    assert session.get(CampaignCompany, w.cc.id).company_lock_at is None
    out = _run(w, msg, llm_with())
    assert out["output"]["label"] == "auto_reply" and out["output"]["counts_as_reply"] is False
    assert session.get(Lead, w.lead.id).state == "contacted"
    assert reply_messages(session, w.lead.id) == []


def test_email_out_of_office_headers_do_not_mark_replied(session, clock) -> None:
    w = make_world(session, clock, channel="email")
    text = "I'm out of the office until 24 Nov with limited access to email."
    msg, res = receive(w, text, headers={"Auto-Submitted": "auto-replied", "Subject": "Automatic reply: hi"})
    assert res.get("auto_reply") is True and session.get(Lead, w.lead.id).state == "contacted"
    seq = Job(
        kind="sequence.next",
        payload={},
        idempotency_key="seq-1",
        status="queued",
        run_after=clock.now(),
        lead_id=w.lead.id,
    )
    session.add(seq)
    session.flush()
    out = _run(w, msg, llm_with())
    assert out["output"]["followup"] == {"kind": "resume_after_ooo", "on": "2026-11-25"}
    assert session.get(Lead, w.lead.id).state == "contacted"
    assert session.get(Job, seq.id).run_after.date().isoformat() == "2026-11-25"  # resumes after the return
    assert reply_messages(session, w.lead.id) == []


def test_a_short_human_ok_is_a_reply(session, clock) -> None:
    w = make_world(session, clock)
    msg, res = receive(w, "ok", seconds_after=2400)
    assert res["replied"] is True and session.get(Lead, w.lead.id).state == "replied"


# --------------------------------------------------------------------------------------------- truthfulness /
# handover


def test_bot_question_reply_says_it_is_automated(session, clock) -> None:
    w = make_world(session, clock)
    msg, _ = receive(w, "Is this a bot?")
    _run(w, msg, llm_with())
    (reply,) = reply_messages(session, w.lead.id)
    assert "automated assistant" in reply.body and "Paralax" in reply.body
    assert "?" not in reply.body and reply.body.rstrip().endswith("Reply STOP to opt out.")
    assert reply.status == "approved" and reply.gate_results["is_reply"] is True
    assert reply.sending_account_id == w.account.id  # the thread's own account (CM-045)
    assert any("bot_question" in t.reason for t in _tasks(w))
    send = session.scalars(
        select(Job).where(Job.kind == "message.send", Job.payload["message_id"].as_string() == reply.id)
    ).all()
    assert len(send) == 1


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Hi, how much would this cost us per month?", "pricing"),
        ("Can you send over the contract terms first?", "negotiation"),
    ],
)
def test_pricing_and_negotiation_go_to_a_human_never_answered(session, clock, text, reason) -> None:
    w = make_world(session, clock, channel="email")
    msg, _ = receive(w, text)
    out = _run(w, msg, llm_with({text: _c("question", 0.92, handover_reasons=[reason])}))
    assert reason in out["output"]["actions"]["handover"]["reasons"]
    assert any(reason in t.reason for t in _tasks(w))
    for m in reply_messages(session, w.lead.id):  # at most the holding line, never a price, terms or a time
        assert m.gate_results["conversation_manager"]["kind"] == "holding_line"
        low = m.body.lower()
        assert not any(x in low for x in ("aed", "$", "discount", "per month", "contract", "trial"))


def test_legal_threat_gets_no_message_at_all(session, clock) -> None:
    w = make_world(session, clock)
    msg, _ = receive(w, "I will report this number to TDRA")
    _run(w, msg, llm_with())
    assert reply_messages(session, w.lead.id) == []
    assert (
        session.scalars(select(Alert).where(Alert.kind == "conversation_handover")).first().severity
        == "critical"
    )


# --------------------------------------------------------------------------------------------- gates


def test_drafted_reply_goes_through_the_gates(session, clock) -> None:
    w = make_world(session, clock, channel="email")
    msg, _ = receive(w, "Talk to my colleague Priya, she handles marketing")
    _run(w, msg, llm_with())
    (reply,) = reply_messages(session, w.lead.id)
    report = run_send_gates(session, reply, clock=clock)
    assert report.allowed, report.blocks  # a reply to the replier passes, company lock or not
    # the person opts out on another channel before it leaves: the gates block it
    reply.status = "approved"
    suppress_person_everywhere(session, w.person.id, "opt_out", source="test", clock=clock)
    blocked = run_send_gates(session, reply, clock=clock)
    assert not blocked.allowed and any(b.gate == "dnc" for b in blocked.blocks)


def test_a_suppressed_person_never_gets_a_draft(session, clock) -> None:
    w = make_world(session, clock)
    msg, _ = receive(w, "Yes send it")
    suppress_person_everywhere(session, w.person.id, "opt_out", source="other channel", clock=clock)
    w.lead.state = "do_not_contact"
    session.flush()
    _run(w, msg, llm_with())
    assert reply_messages(session, w.lead.id) == []


# --------------------------------------------------------------------------------------------- stop rule,
# idempotency


def test_stop_rule_hands_over_after_three_automated_replies_without_progress(session, clock) -> None:
    w = make_world(session, clock)
    w.lead.state = "replied"
    for i in range(3):
        m = Message(
            lead_id=w.lead.id,
            channel="whatsapp",
            direction="out",
            sending_account_id=w.account.id,
            body=f"automated answer {i}",
            status="sent",
            sent_at=clock.now() - timedelta(minutes=30 - i),
            gate_results={
                "is_reply": True,
                "conversation_manager": {"kind": "two_line_answer_then_jab_2", "progress": False},
            },
        )
        session.add(m)
    session.flush()
    msg, _ = receive(w, "sounds interesting, what does it involve?")
    out = _run(w, msg, llm_with())
    assert "stop_rule" in out["output"]["actions"]["handover"]["reasons"]
    assert len(reply_messages(session, w.lead.id)) == 3  # nothing new queued


def test_one_job_and_one_reply_per_inbound_message(session, clock) -> None:
    w = make_world(session, clock)
    msg, _ = receive(w, "Talk to my colleague Priya, she handles marketing")
    from paralax.orchestrator.inbound import process_inbound

    process_inbound(session, lead=w.lead, message=msg, clock=clock)  # a webhook and a poll both saw it
    jobs = cm_jobs(session, msg.id)
    assert len(jobs) == 1
    llm = llm_with()
    _run(w, msg, llm)
    run_job(session, clock, jobs[0], llm)  # a rerun of the same job
    assert len(reply_messages(session, w.lead.id)) == 1
