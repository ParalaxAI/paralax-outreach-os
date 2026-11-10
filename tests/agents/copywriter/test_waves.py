"""Every wave has a message (owner, 10 Nov 2026; CW-061..CW-064).

Wave 2 and wave 3 first messages per role with cited claims; the company-level fallback with its reason
recorded (message, decision log, event, sample details); uniqueness within the company; W2 three working
days after W1 (weekends skipped); W3 only if nobody replied; the company lock stops later waves.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select

from paralax.agents.copywriter import waves
from paralax.agents.copywriter.information import build_brief, choose_angle
from paralax.agents.copywriter.persist import persist
from paralax.core.clock import FrozenClock
from paralax.core.config import Settings
from paralax.db.models import ContactPoint, Event, Job, Lead, Message, MessageBatch, Person
from paralax.llm import FakeLLM
from paralax.orchestrator import pipeline
from paralax.orchestrator.handlers import JobContext
from tests.agents.copywriter.canned import CANNED, eval_llm
from tests.agents.copywriter.helpers import (
    KB,
    NOW,
    acme_draft,
    acme_input,
    add_peer_finding,
    case_input,
    defaults,
    run,
)
from tests.guardrails.builders import build_world

WAVE_CASES = ("cw-041", "cw-042", "cw-043", "cw-044", "cw-045")
THU_12 = datetime(2026, 11, 12, 6, 0, tzinfo=UTC)  # Thursday 12 Nov, 10:00 Dubai


def _brief(inp):
    return build_brief({**inp, "_case_mode": True}, defaults=defaults(), now=NOW)


# ------------------------------------------------------------------------------------------- angles per role


@pytest.mark.parametrize(
    ("wave", "title", "key"),
    [
        (2, "Showroom Manager", "w2_sales_manager"),
        (2, "Sales Manager", "w2_sales_manager"),
        (2, "Finance Manager", "w2_finance_manager"),
        (2, "Patient Relations Manager", "w2_front_desk_manager"),
        (2, "Practice Manager", "w2_front_desk_manager"),
        (2, "مدير المبيعات", "w2_sales_manager"),
        (2, "Workshop Manager", "w2_manager"),  # no entry matches: the generic manager angle
        (3, "Sales Executive", "w3_sales_executive"),
        (3, "CRM Specialist", "w3_crm_marketing"),
        (3, "Digital Marketing Executive", "w3_crm_marketing"),
        (3, "Accountant", "w3_finance_specialist"),
        (3, "Head of E-commerce", "w3_crm_marketing"),
        (3, "IT Officer", "w3_specialist"),
        (1, "Owner", "w1_signer"),
    ],
)
def test_angle_per_wave_and_role(wave: int, title: str, key: str) -> None:
    role = "influencer" if wave >= 3 else "manager" if wave == 2 else "signer"
    assert choose_angle(defaults(), role=role, wave=wave, title=title).key == key


@pytest.mark.parametrize("cid", WAVE_CASES)
def test_wave_2_and_3_messages_per_role_with_cited_claims(cid: str) -> None:
    case = next(c for c in KB.cases if c["id"] == cid)
    out = run(eval_llm(KB), case_input(cid)).output
    assert out["decision"] == "write", out.get("reasons")
    msg = out["message"]
    want = next(
        h for h in case["expect"]["hard_checks"] if isinstance(h, dict) and h["id"] == "wave_role_angle"
    )
    assert msg["angle_key"] == want["angle"] and msg["wave"] == case["input"]["person"]["wave"]
    cited = {c.get("fact_id") for c in msg["claims"]}
    assert "f1" in cited and "peers" in cited  # the proof finding and the peer count, both cited
    # jab-1 rules hold for every wave: no number from the findings, no link, one question, the opt-out line
    body = msg["body"]
    assert body.endswith("Reply STOP to opt out.") and "http" not in body
    for f in case["input"]["findings"]:
        assert f"{f['value_num']:g} " not in body.replace("115 ", "").replace("64 ", "").replace("22 ", "")
    assert sum(body.count(q) for q in "?؟") == 1
    assert out["information"]["angle"]["key"] == msg["angle_key"]


def test_the_writer_prompt_carries_the_role_angle() -> None:
    from paralax.agents.copywriter.writer import brief_payload, build_system_prompt

    b = _brief(case_input("cw-043"))
    system = build_system_prompt(KB, defaults(), b)
    assert "w3_sales_executive" in system and "Never the owner's angle" in system
    assert "No personal line (CW-063)" in system
    payload = brief_payload(b)
    assert payload["angle"]["key"] == "w3_sales_executive"
    assert payload["personalisation"]["level"] == "company"


# ------------------------------------------------------------------------------- fallback, reason recorded


@pytest.mark.parametrize(
    ("cid", "code"),
    [
        ("cw-041", "no_talking_point"),
        ("cw-043", "talking_point_stale"),
        ("cw-044", "talking_point_identity_uncertain"),
        ("cw-045", "no_person_card"),
    ],
)
def test_no_usable_talking_point_falls_back_and_records_why(cid: str, code: str) -> None:
    res = run(eval_llm(KB), case_input(cid))
    msg = res.output["message"]
    p = msg["personalisation"]
    assert p["level"] == "company" and p["reason_code"] == code and p["reason"]
    assert msg["hook_used"] is None
    (log,) = res.logged_decisions
    assert "CW-063" in log.rule_ids and code in log.reasoning and "company-level angle" in log.reasoning


def test_a_usable_talking_point_is_used_and_marked_personal() -> None:
    res = run(eval_llm(KB), case_input("cw-042"))
    msg = res.output["message"]
    assert msg["hook_used"] and msg["personalisation"]["level"] == "person"
    assert "CW-063" not in res.logged_decisions[0].rule_ids


def test_low_identity_confidence_and_an_expired_record_are_not_used() -> None:
    inp = case_input("cw-042")
    inp["person"]["card"]["hooks"][0]["identity_confidence"] = 0.5
    b = _brief(inp)
    assert b.hook is None and b.personalisation["reason_code"] == "talking_point_identity_uncertain"

    inp = case_input("cw-042")
    hook = inp["person"]["card"]["hooks"][0]
    hook["finding_id"] = "h1"
    inp["findings"].append(
        {
            "id": "h1",
            "kind": "hook",
            "text": hook["text"],
            "source_url": hook["source_url"],
            "observed_at": "2026-10-22T00:00:00Z",
            "stale_after": "2026-11-01T00:00:00Z",  # the stored record behind it has expired
        }
    )
    b = _brief(inp)
    assert b.hook is None and b.personalisation["reason_code"] == "talking_point_stale"


def test_a_personal_line_without_a_talking_point_is_rewritten_out() -> None:
    bad = dict(CANNED["cw-043"], hook_used="https://www.linkedin.com/posts/rohan-test-post")
    res = run(
        FakeLLM({"copywriter.write": bad, "copywriter.rewrite": CANNED["cw-043"]}), case_input("cw-043")
    )
    out = res.output
    assert out["decision"] == "write" and out["self_check"]["attempts"] == 2
    assert "copy:personal_line_without_talking_point" in out["self_check"]["first_failures"]
    assert out["message"]["hook_used"] is None


def test_owner_angle_for_a_wave_2_manager_is_rejected() -> None:
    owner_angle = dict(
        CANNED["cw-041"],
        body="Hi Karim, Ali from Paralax :)\nWe ranked 115 UAE used-car dealers, Oasis Auto Trading "
        "included. Would you like to see where the business ranks?",
        claims=[
            {
                "claim_text": "We ranked 115 UAE used-car dealers, Oasis Auto Trading included.",
                "about": "prospect",
                "fact_id": "f1",
            }
        ],
    )
    res = run(
        FakeLLM({"copywriter.write": owner_angle, "copywriter.rewrite": owner_angle}), case_input("cw-041")
    )
    assert res.output["decision"] == "escalate"
    assert "copy:role_angle_missing" in res.output["reasons"]


# ------------------------------------------------------------------------------------- uniqueness in company


def test_near_copy_of_a_colleagues_wave_2_message_is_not_handed_over() -> None:
    # Rohan (wave 3) would get Karim's wave 2 message with the name swapped
    copy = dict(
        CANNED["cw-041"],
        body=CANNED["cw-041"]["body"].replace("Karim", "Rohan").replace("showroom team", "showroom chats"),
    )
    res = run(FakeLLM({"copywriter.write": copy, "copywriter.rewrite": copy}), case_input("cw-043"))
    out = res.output
    assert out["decision"] == "escalate" and out["reason"] == "self_check_failed"
    assert {"copy:too_similar_to_colleague", "copy:same_opening_as_colleague"} & set(out["reasons"])


def test_every_message_at_the_company_is_unique() -> None:
    from paralax.agents.copywriter.self_check import JACCARD_MAX, jaccard

    bodies = {
        cid: run(eval_llm(KB), case_input(cid)).output["message"]["body"]
        for cid in ("cw-041", "cw-043", "cw-044")
    }
    owner = case_input("cw-041")["other_messages_same_company"][0]["body"]
    texts = [owner, *bodies.values()]
    for i, a in enumerate(texts):
        for b in texts[i + 1 :]:
            assert jaccard(a, b) < JACCARD_MAX


# ------------------------------------------------------------------------------------------- wave timing


def test_wave_2_is_three_working_days_after_wave_1_weekend_skipped() -> None:
    t = waves.timing()
    assert (t.wave2_delay, t.wave2_unit, t.wave3_after_w2) == (3, "working_days", 8)
    # Monday -> Thursday; Thursday -> Tuesday; Friday -> Wednesday; a Saturday W1 counts from Monday
    assert waves.wave_dates(datetime(2026, 11, 9, 6, tzinfo=UTC), t)[0] == date(2026, 11, 12)
    assert waves.wave_dates(THU_12, t)[0] == date(2026, 11, 17)
    assert waves.wave_dates(datetime(2026, 11, 13, 5, tzinfo=UTC), t)[0] == date(2026, 11, 18)
    assert waves.wave_dates(datetime(2026, 11, 14, 5, tzinfo=UTC), t)[0] == date(2026, 11, 18)
    # local date decides: Thursday 22:30 UTC is already Friday in Dubai
    assert waves.wave_dates(datetime(2026, 11, 12, 22, 30, tzinfo=UTC), t)[0] == date(2026, 11, 18)
    # W3: W2 + 8 days, rolled off the weekend (Fri 20 + 8 = Sat 28 -> Mon 30)
    assert waves.wave_dates(THU_12, t)[1] == date(2026, 11, 25)
    assert waves.wave_dates(datetime(2026, 11, 17, 6, tzinfo=UTC), t)[1] == date(2026, 11, 30)
    for d in (date(2026, 11, 14), date(2026, 11, 15)):
        assert waves.next_working_day(d, t) == date(2026, 11, 16)
    # the send is not due before 09:00 Dubai on the due date
    assert waves.send_from(date(2026, 11, 17), t) == datetime(2026, 11, 17, 5, 0, tzinfo=UTC)


# ---------------------------------------------------------------------------------------- the pipeline


def _ctx(session, clock) -> JobContext:
    return JobContext(session=session, clock=clock, settings=Settings(), worker_id="t")


def _wave_job(campaign_id: str, wave: int) -> Job:
    return Job(
        kind="pipeline.next_wave",
        payload={"campaign_id": campaign_id, "wave": wave},
        idempotency_key=f"t-{wave}",
        campaign_id=campaign_id,
    )


def _add_person(w, name: str, title: str, wave: int, email: str) -> Lead:
    s = w.session
    p = Person(company_id=w.company.id, full_name=name, title=title)
    s.add(p)
    s.flush()
    lead = Lead(
        campaign_id=w.campaign.id, person_id=p.id, campaign_company_id=w.cc.id, state="new", wave=wave
    )
    s.add(lead)
    s.add(
        ContactPoint(
            person_id=p.id,
            company_id=w.company.id,
            channel="email",
            value_normalized=email,
            source="https://acmemotors.ae/team",
            verification="verified",
        )
    )
    s.flush()
    return lead


@pytest.fixture
def waved(session):
    """Acme Motors: W1 (Feras) sent Thursday 12 Nov; Karim in wave 2, Dana in wave 3; the other company's
    wave-1 message is not part of it."""
    clock = FrozenClock(datetime(2026, 11, 12, 5, 0, tzinfo=UTC))
    w = build_world(session, clock, channel="email")
    w.message.status, w.message.sent_at = "sent", THU_12
    karim = _add_person(w, "Karim Nasser", "Showroom Manager", 2, "karim@acmemotors.ae")
    dana = _add_person(w, "Dana Aziz", "CRM Specialist", 3, "dana@acmemotors.ae")
    session.flush()
    return w, clock, karim, dana


def _drafted(session) -> dict[str, dict]:
    return {
        j.payload["input"]["lead_id"]: j.payload["input"]
        for j in session.scalars(select(Job).where(Job.kind == "agent.copywriter"))
    }


def test_wave_1_run_queues_the_first_wave_2_check(session, clock) -> None:
    w = build_world(session, clock, channel="email")
    _add_person(w, "Karim Nasser", "Showroom Manager", 2, "karim@acmemotors.ae")
    out = pipeline.draft_first_touches(
        _ctx(session, clock),
        Job(
            kind="pipeline.draft_first_touches",
            payload={"campaign_id": w.campaign.id},
            idempotency_key="t",
            campaign_id=w.campaign.id,
        ),
    )
    assert out["next_wave"]["wave"] == 2
    job = session.scalars(select(Job).where(Job.kind == "pipeline.next_wave")).one()
    # Monday 9 Nov + 3 working days = Thursday 12 Nov, 09:00 Dubai
    assert job.payload["wave"] == 2 and pipeline._aware(job.run_after) == datetime(
        2026, 11, 12, 5, tzinfo=UTC
    )


def test_wave_1_run_without_later_waves_queues_nothing(session, clock) -> None:
    w = build_world(session, clock, channel="email")
    pipeline.draft_first_touches(
        _ctx(session, clock),
        Job(
            kind="pipeline.draft_first_touches",
            payload={"campaign_id": w.campaign.id},
            idempotency_key="t",
            campaign_id=w.campaign.id,
        ),
    )
    assert session.scalars(select(Job).where(Job.kind == "pipeline.next_wave")).all() == []


def test_wave_2_waits_three_working_days_then_drafts_with_its_own_sample(waved) -> None:
    w, clock, karim, dana = waved
    s = w.session
    clock.set(datetime(2026, 11, 16, 6, 0, tzinfo=UTC))  # Monday: only 2 working days since Thursday
    out = pipeline.next_wave(_ctx(s, clock), _wave_job(w.campaign.id, 2))
    assert out["copywriter_jobs"] == 0 and karim.id not in _drafted(s)
    st = out["wave_status"][w.cc.id]
    assert st["status"] == "waiting" and st["due_date"] == "2026-11-17"
    again = s.scalars(
        select(Job).where(Job.kind == "pipeline.next_wave", Job.idempotency_key.like("%:2:2026-11-17"))
    ).one()
    assert pipeline._aware(again.run_after) == datetime(2026, 11, 17, 5, tzinfo=UTC)

    clock.set(datetime(2026, 11, 17, 5, 0, tzinfo=UTC))  # Tuesday 09:00 Dubai: due
    out = pipeline.next_wave(_ctx(s, clock), _wave_job(w.campaign.id, 2))
    drafted = _drafted(s)
    assert out["copywriter_jobs"] == 1 and set(drafted) == {karim.id}  # Dana is wave 3: not yet
    assert drafted[karim.id]["step"] == "jab1" and drafted[karim.id]["not_before"].startswith(
        "2026-11-17T05:00"
    )
    batch = s.get(MessageBatch, out["batch_id"])
    assert batch is not None and batch.channel == "email"
    sample = [
        j
        for j in s.scalars(select(Job).where(Job.kind == "pipeline.request_sample"))
        if j.payload.get("batch_id") == batch.id
    ]
    assert len(sample) == 1  # wave 2 goes through its own sample approval, then every send gate
    # wave 3 gets its first look once W2 start + 8 days (Wednesday 25 Nov)
    w3 = s.scalars(
        select(Job).where(Job.kind == "pipeline.next_wave", Job.idempotency_key.like("%:3:first"))
    ).one()
    assert pipeline._aware(w3.run_after) == datetime(2026, 11, 25, 5, tzinfo=UTC)
    # running again drafts nobody twice
    assert pipeline.next_wave(_ctx(s, clock), _wave_job(w.campaign.id, 2))["copywriter_jobs"] == 0


def test_wave_2_waits_while_wave_1_has_not_been_sent(waved) -> None:
    w, clock, karim, _ = waved
    w.message.status, w.message.sent_at = "approved", None
    w.session.flush()
    clock.set(datetime(2026, 11, 20, 6, 0, tzinfo=UTC))
    out = pipeline.next_wave(_ctx(w.session, clock), _wave_job(w.campaign.id, 2))
    assert out["wave_status"][w.cc.id]["status"] == "w1_not_sent" and karim.id not in _drafted(w.session)
    assert out["next_wave_check"]["wave"] == 2


def test_wave_3_only_if_nobody_at_the_company_replied(waved) -> None:
    w, clock, _, dana = waved
    s = w.session
    clock.set(datetime(2026, 11, 25, 6, 0, tzinfo=UTC))  # W3 eligible (W2 Tue 17 + 8 days)
    reply = Message(
        lead_id=w.lead.id, channel="email", direction="in", body="Thanks, send it", status="received"
    )
    s.add(reply)
    s.flush()
    out = pipeline.next_wave(_ctx(s, clock), _wave_job(w.campaign.id, 3))
    assert dana.id not in _drafted(s) and out["wave_status"][w.cc.id]["status"] == "held_reply"
    assert {"campaign_company_id": w.cc.id, "reason": "wave_3_held_reply_company_lock"} in out["not_drafted"]
    assert "next_wave_check" not in out  # a held wave is never re-checked

    s.delete(reply)  # nobody replied: wave 3 is drafted
    s.flush()
    out = pipeline.next_wave(_ctx(s, clock), _wave_job(w.campaign.id, 3))
    assert dana.id in _drafted(s) and out["wave_status"][w.cc.id]["status"] == "due"


def test_an_auto_reply_does_not_hold_wave_3(waved) -> None:
    w, clock, _, dana = waved
    s = w.session
    clock.set(datetime(2026, 11, 25, 6, 0, tzinfo=UTC))
    s.add(
        Message(
            lead_id=w.lead.id,
            channel="email",
            direction="in",
            body="I am out of the office",
            status="received",
            gate_results={"inbound": {"auto_reply": True}},
        )
    )
    s.flush()
    pipeline.next_wave(_ctx(s, clock), _wave_job(w.campaign.id, 3))
    assert dana.id in _drafted(s)


def test_company_lock_stops_later_waves(waved) -> None:
    w, clock, karim, dana = waved
    s = w.session
    w.cc.company_lock_at = datetime(2026, 11, 13, 7, 0, tzinfo=UTC)  # someone replied on another channel
    s.flush()
    clock.set(datetime(2026, 11, 17, 6, 0, tzinfo=UTC))
    out2 = pipeline.next_wave(_ctx(s, clock), _wave_job(w.campaign.id, 2))
    clock.set(datetime(2026, 11, 25, 6, 0, tzinfo=UTC))
    out3 = pipeline.next_wave(_ctx(s, clock), _wave_job(w.campaign.id, 3))
    assert _drafted(s).keys().isdisjoint({karim.id, dana.id})
    assert out2["wave_status"][w.cc.id]["status"] == out3["wave_status"][w.cc.id]["status"] == "held_reply"


# ------------------------------------------------------------------------- recorded for the owner (DB path)


def test_fallback_reason_is_stored_logged_as_an_event_and_shown_in_the_sample(session, clock) -> None:
    from paralax.services.batches import request_sample_approval
    from paralax.web.approval_views import sample_view

    w = build_world(session, clock, channel="email")
    add_peer_finding(w)
    w.lead.wave = 2  # Feras, Sales Manager, no person card yet
    batch = MessageBatch(campaign_id=w.campaign.id, channel="email", planned_for="2026-11-17")
    session.add(batch)
    session.flush()
    res = run(
        FakeLLM({"copywriter.write": acme_draft(w.finding.id)}),
        acme_input(w, batch_id=batch.id),
        session=session,
        clock=clock,
        campaign_id=w.campaign.id,
    )
    out = res.output
    assert out["decision"] == "write", out.get("reasons")
    assert out["message"]["angle_key"] == "w2_sales_manager"
    assert out["message"]["personalisation"]["reason_code"] == "no_person_card"
    stored = persist(session, res, campaign_id=w.campaign.id, clock=clock)
    msg = session.get(Message, stored["message_id"])
    meta = msg.gate_results["copywriter"]
    assert meta["wave"] == 2 and meta["angle_key"] == "w2_sales_manager"
    assert meta["personalisation"]["level"] == "company"
    ev = session.scalars(select(Event).where(Event.type == "copywriter.personal_line_fallback")).one()
    assert ev.entity_id == msg.id and ev.payload["reason_code"] == "no_person_card"

    approval = request_sample_approval(session, batch, requested_by="pipeline", clock=clock)
    (row,) = sample_view(session, approval, clock=clock)
    assert row["wave_info"]["wave"] == 2 and row["wave_info"]["angle"]
    assert row["wave_info"]["personal"] is False and "no person card" in row["wave_info"]["personal_reason"]


def test_waves_timing_reads_the_copywriter_defaults() -> None:
    t = waves.timing(KB.defaults)
    assert t.working_days == frozenset({0, 1, 2, 3, 4}) and t.tz == "Asia/Dubai"
    assert waves.add_working_days(date(2026, 11, 12), 3, t) == date(2026, 11, 17)
