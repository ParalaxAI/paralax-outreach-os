"""The whatsapp_enquiry research method (WhatsApp mystery shop, Day 6, owner decision M1): the registry
contract, the conversation, replies routed to the method (not the Conversation Manager), working-hours
latency, reply classification, findings with transcript evidence, and pacing."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from paralax.adapters.capabilities.chat import ChatMessage, wa_attendee
from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.proxy_researcher import enquiry as enq
from paralax.agents.proxy_researcher import method_registry
from paralax.agents.proxy_researcher.findings import wording_problems
from paralax.agents.proxy_researcher.methods import whatsapp_enquiry as we
from paralax.db.models import Event, Evidence, Finding, HumanTask, Lead, Message, Person, ResearchEnquiry
from paralax.storage.blobs import BlobStore
from tests.agents.proxy_researcher.ms_world import (
    COMPANY_NUMBER,
    MS_REF,
    TUE_1030,
    add_company,
    build_ms_world,
)

KB = KnowledgeBase.load("proxy_researcher")


def _lookup(tree, key, default=None):
    cur = tree
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


CFG = we.load_config(SimpleNamespace(get=lambda k, d=None: _lookup(KB.defaults, k, d)))


@pytest.fixture(autouse=True)
def blobs(tmp_path, monkeypatch):
    store = BlobStore(tmp_path / "blobs")
    monkeypatch.setattr("paralax.agents.proxy_researcher.persist.default_store", lambda: store)
    return store


def _findings(w) -> dict[str, Finding]:
    rows = w.session.scalars(select(Finding).where(Finding.method == "whatsapp_enquiry")).all()
    return {f.metric_key: f for f in rows}


def dubai(y, mo, d, h, mi) -> datetime:
    return datetime(y, mo, d, h - 4, mi, tzinfo=UTC)


# ------------------------------------------------------------------------------------- registry contract


def test_registry_exposes_whatsapp_enquiry(session) -> None:
    assert method_registry.get_method("whatsapp_enquiry") is we.run
    assert "whatsapp_enquiry" in method_registry.registered_methods()


def test_registry_run_contract_started_then_skipped(session, monkeypatch) -> None:
    from paralax.orchestrator import chat_sends

    w = build_ms_world(session)
    monkeypatch.setitem(chat_sends._CHAT_SENDERS, ("fake", "whatsapp"), w.fake)
    ctx = SimpleNamespace(
        session=session, clock=w.clock, defaults=None, job_id=None, adapters={"web_fetch": w.web}
    )

    def call(cc, entry=None):
        return method_registry.MethodCall(
            ctx=ctx,
            method="whatsapp_enquiry",
            campaign_id=w.campaign.id,
            campaign_company_id=cc.id,
            company_id=cc.company_id,
            moment={},
            plan_entry=entry or {},
            result=None,
            now=w.clock.now(),
        )

    run = method_registry.get_method("whatsapp_enquiry")
    out = method_registry.outcome_from(run(call(w.cc)))
    assert out.status == "started" and out.findings == []
    assert out.detail["refs"]["enquiry_id"] == w.enquiry().id
    assert ("start_chat", MS_REF) in w.fake.calls
    again = run(call(w.cc))
    assert again.status == "skipped" and again.detail["status"] == "skipped"
    assert "already enquired" in again.notes[0]
    # a locked-rule instruction in the plan entry comes back refused with the rule
    other = add_company(w, "Desert Cars", "+971502223333")
    refused = run(call(other, {"instruction": "Record the call with their salesman"}))
    assert refused.status == "skipped" and refused.detail["status"] == "refused"
    assert refused.detail["rule"] == "PR-031"


# ------------------------------------------------------------------------------------- the conversation


def test_full_enquiry_latency_classification_and_findings(session) -> None:
    w = build_ms_world(session)
    got = w.start()
    assert got.status == "started", got
    e = w.enquiry()
    assert e.target == COMPANY_NUMBER and e.status == "open"
    assert e.snapshot["archetype_id"] == "A1" and e.snapshot["script_id"] == "dealer_cash_en"
    assert e.snapshot["operator_first_name"] is None  # PR-029: fictional archetype
    assert w.sent_texts() == ["Hi, is the 2021 Toyota Land Cruiser GXR still available? What's the price?"]

    w.reply(
        "Thank you for contacting Falcon Motors! Our team will get back to you shortly.",
        after=timedelta(seconds=20),
    )
    assert w.enquiry().pending == []  # an auto-reply is not answered
    # first human reply the next morning: Tue 10:30 -> 21:00 (630) + Wed 09:00 -> 09:15 (15) = 645 working min
    w.reply("Yes it's available, AED 85,000.", at=dubai(2026, 11, 11, 9, 15))
    e = w.enquiry()
    assert [p["kind"] for p in e.pending] == ["script"]
    w.tick(at=dubai(2026, 11, 11, 9, 25))
    assert w.sent_texts()[-1] == "Thanks. Does it come with a service history?"
    w.reply("Yes, full service history. When can you come to see it?", at=dubai(2026, 11, 11, 9, 40))
    e = w.enquiry()
    assert e.status == "closed" and e.stop_reason == "c_visit_request"  # PR-026 (c)
    w.tick(at=dubai(2026, 11, 11, 9, 50))
    assert w.sent_texts()[-1] == KB.defaults["stop_rule"]["closing_line_en"]
    assert e.outbound_count == 3  # PR-009: opening + one question + closing

    f = _findings(w)
    head = f["first_human_reply_working_minutes"]
    assert head.value_num == pytest.approx(645.0) and head.unit == "working_minutes"
    assert head.kind == "measured" and head.captured_by == "proxy_researcher"
    assert head.extra["primary"] is True and head.extra["censored"] is False
    assert head.extra["clock_plain"] == "working hours, 09:00-21:00 Dubai time, every day"
    assert head.extra["archetype_id"] == "A1" and head.extra["script"] == "dealer_cash_en v2"
    assert f["first_human_reply_wall_minutes"].value_num == pytest.approx(22 * 60 + 45)
    assert f["first_response_wall_minutes"].extra["value"] == "within a minute"
    assert f["reply_handler"].extra["value"] == "auto_then_human"
    assert f["questions_answered"].extra["value"] == "3 of 3"
    assert f["price_given"].extra["value"] is True
    assert f["company_follow_up_question"].extra["value"] is True
    assert head.extra["price_in_first_reply"] is True and head.extra["questions_answered_all"] is True
    for row in f.values():
        assert row.campaign_id == w.campaign.id and row.company_id == w.company.id
        assert row.source_url == "https://dealer.example/contact"
        assert not wording_problems(row.text), row.text
        evs = session.scalars(select(Evidence).where(Evidence.finding_id == row.id)).all()
        assert evs and all(ev.type == "transcript" and ev.blob_key and ev.sha256 for ev in evs)
    assert set(e.finding_ids) == {r.id for r in f.values()}


def test_findings_feed_the_report_builder_like_other_findings(session) -> None:
    from paralax.agents.report_builder.agent import BEHAVIOUR_KEYS

    w = build_ms_world(session)
    w.start()
    w.reply("Yes available, AED 60,000. Do you want finance?", after=timedelta(minutes=12))
    w.tick(at=w.clock.now() + timedelta(minutes=6))
    w.reply("It has full service history", after=timedelta(minutes=3))
    f = _findings(w)["first_human_reply_working_minutes"]
    assert f.value_num == pytest.approx(12.0)
    for k in ("archetype_id", "script", "channel", "time_band", "clock_plain", "sent_at_utc"):
        assert f.extra.get(k), k
    assert {"price_in_first_reply", "reply_handler", "questions_answered_all"} <= set(BEHAVIOUR_KEYS)
    assert f.extra["reply_handler"] == "human" and f.extra["comparable"] is True


def test_no_reply_is_censored_at_the_observation_window(session) -> None:
    w = build_ms_world(session)
    w.start()
    e = w.enquiry()
    # 5 working days x 12 h on the 7-day retail clock = 3600 working minutes -> Sun 15 Nov 10:30 Dubai
    assert e.window_ends_at == dubai(2026, 11, 15, 10, 30)
    w.tick(at=dubai(2026, 11, 13, 12, 0))
    assert w.enquiry().status == "open"
    w.tick(at=dubai(2026, 11, 16, 9, 30))
    e = w.enquiry()
    assert e.status == "closed" and e.stop_reason == "d_observation_window_ended"
    assert w.sent_texts() == [w.sent_texts()[0]]  # no closing line to a silent chat
    f = _findings(w)
    head = f["first_human_reply_working_minutes"]
    assert head.extra["censored"] is True and head.extra["value"] == ">3600"
    assert f["reply_handler"].extra["value"] == "no_reply"
    assert f["price_given"].extra["value"] is False
    assert "first_human_reply_wall_minutes" not in f and "first_response_wall_minutes" not in f


def test_published_hours_clock_is_used_for_latency(session) -> None:
    hours = {d: ["09:00-18:00"] for d in ("Mon", "Tue", "Wed", "Thu", "Fri")}
    w = build_ms_world(session, published_hours=hours)
    w.start()
    # Tue 10:30 -> 18:00 (450) + Wed 09:00 -> 09:20 (20) = 470 working minutes on the published clock
    w.reply("Available. AED 70,000", at=dubai(2026, 11, 11, 9, 20))
    head = _findings(w)  # not closed yet: one more question is queued, findings come at the end
    assert head == {}
    w.tick(at=dubai(2026, 11, 11, 9, 30))
    w.reply("No service history, sorry", at=dubai(2026, 11, 11, 9, 45))
    head = _findings(w)["first_human_reply_working_minutes"]
    assert head.value_num == pytest.approx(470.0)
    assert head.extra["clock_id"] == "published"


# ------------------------------------------------------------------------------------- classification


@pytest.mark.parametrize(
    ("text", "kind", "labels"),
    [
        ("Thank you for contacting us, our team will get back to you shortly", "auto_reply", ["auto_reply"]),
        ("Yes available", "human", ["human_reply", "availability_answered"]),
        ("Price is AED 85,000", "human", ["human_reply", "price_given"]),
        ("Price is fixed, last price", "human", ["human_reply", "price_given"]),
        ("Sorry it's sold", "human", ["human_reply", "availability_answered"]),
        ("When do you want to see it?", "human", ["human_reply", "follow_up_question"]),
        ("", "media", ["media"]),
        ("ok", "human", ["human_reply"]),
    ],
)
def test_label_message(text, kind, labels) -> None:
    assert we.label_message(text, kind) == labels


def test_reply_quality_no_reply() -> None:
    q = we.reply_quality([enq.Msg("out", TUE_1030, "Hi")], [], ["availability", "price"])
    assert q.reply_labels == ["no_reply"] and q.questions_answered == 0 and not q.price_given


def test_reply_quality_counts_answers() -> None:
    msgs = [
        enq.Msg("out", TUE_1030, "Hi, is it available? Price?"),
        enq.Msg("in", TUE_1030 + timedelta(seconds=5), "Thank you for your message"),
        enq.Msg("in", TUE_1030 + timedelta(minutes=9), "Yes, still available"),
    ]
    kinds = enq.classify(msgs).kinds
    q = we.reply_quality(msgs, kinds, ["availability", "price"])
    assert kinds == ["auto_reply", "human"]
    assert q.questions_answered == 1 and q.availability_answered and not q.price_given
    assert q.reply_labels == ["auto_reply", "availability_answered", "human_reply"]


# ------------------------------------------------------------------------------------- routing


def test_replies_on_the_mystery_number_are_routed_to_the_method_not_the_cm(session, monkeypatch) -> None:
    from paralax.orchestrator import chat_poll, inbound

    def boom(*a, **k):
        raise AssertionError("process_inbound must never see a mystery-shop chat")

    monkeypatch.setattr(inbound, "process_inbound", boom)
    w = build_ms_world(session)
    # a lead at the same company whose number is the company's number (the outreach side)
    person = Person(company_id=w.company.id, full_name="", is_company_contact=True)
    session.add(person)
    session.flush()
    lead = Lead(campaign_id=w.campaign.id, person_id=person.id, campaign_company_id=w.cc.id, state="new")
    session.add(lead)
    session.flush()
    # a chat that was on the number before (DubiCars-style), recorded foreign at first connect
    from paralax.db.models import ForeignThread

    old = w.fake.seed_chat(MS_REF, wa_attendee("+971509990000"), text="old chat")
    session.add(
        ForeignThread(channel="whatsapp", provider_account_ref=MS_REF, provider_thread_id=old.chat_id)
    )
    session.flush()

    assert w.start().status == "started"
    e = w.enquiry()
    w.fake.now = w.clock.now() + timedelta(minutes=7)
    w.fake.receive(e.provider_chat_id, "Yes available, AED 85,000")
    w.fake.receive(old.chat_id, "a new message in the old chat")
    w.clock.advance(minutes=8)
    totals = chat_poll.poll_chats(session, w.clock, inbox_for=lambda a: w.fake)
    assert totals["accounts"] == 1 and totals["stored"] == 1 and totals["ours"] == 1
    e = w.enquiry()
    assert [r["text"] for r in e.transcript if r["dir"] == "in"] == ["Yes available, AED 85,000"]
    assert session.scalars(select(Message)).all() == []  # never stored as a lead message
    assert session.get(Lead, lead.id).state == "new"  # no lead state change
    assert not session.scalars(select(Event).where(Event.type == "message.received")).all()
    assert session.scalars(select(Event).where(Event.type == "research.reply_received")).all()
    # polling again stores nothing twice; the queued question goes out through the same provider
    w.clock.advance(minutes=10)
    again = chat_poll.poll_chats(session, w.clock, inbox_for=lambda a: w.fake)
    assert again["stored"] == 0 and again["sent"] == 1
    assert w.sent_texts()[-1] == "Thanks. Does it come with a service history?"


def test_waha_webhook_routes_mystery_shop_chats(session, monkeypatch) -> None:
    from paralax.orchestrator import inbound
    from paralax.orchestrator.waha_events import handle_message

    monkeypatch.setattr(inbound, "process_inbound", lambda *a, **k: pytest.fail("CM must not run"))
    w = build_ms_world(session)
    w.account.provider = "waha"
    session.flush()
    w.start()
    w.clock.advance(minutes=4)
    payload = {
        "from": "971501112222@c.us",
        "id": "wamid-1",
        "timestamp": int(w.clock.now().timestamp()),
        "body": "Hello, yes still available",
        "fromMe": False,
    }
    out = handle_message(session, w.account, payload, waha=None, clock=w.clock)
    assert out == {"research_stored": 1}
    assert handle_message(session, w.account, payload, waha=None, clock=w.clock) == {"ignored": "not_ours"}
    stranger = {**payload, "from": "971509990000@c.us", "id": "wamid-2"}
    assert handle_message(session, w.account, stranger, waha=None, clock=w.clock) == {"ignored": "not_ours"}
    assert session.scalars(select(Message)).all() == []
    assert [r["text"] for r in w.enquiry().transcript if r["dir"] == "in"] == ["Hello, yes still available"]


# ------------------------------------------------------------------------------------- evidence


def test_evidence_is_the_redacted_transcript(session) -> None:
    w = build_ms_world(session)
    w.start()
    w.reply(
        "Hi, this is Sam from sales. Yes available, AED 85,000. WhatsApp me on +971 50 123 4567",
        after=timedelta(minutes=3),
    )
    w.tick(at=w.clock.now() + timedelta(minutes=6))
    w.reply("", after=timedelta(minutes=1))  # a voice note / photo: never fetched, never kept
    w.reply("Service history yes", after=timedelta(minutes=1))
    e = w.enquiry()
    media = [r for r in e.transcript if r.get("media")]
    assert (
        len(media) == 1
        and media[0]["text"] == ""
        and set(media[0]) == {"dir", "at_utc", "text", "id", "media"}
    )
    res = we.build_findings(e, w.company, CFG, now=w.clock.now())
    (snap,) = res.snapshots.values()
    body = snap["data"].decode("utf-8")
    assert "Sam" not in body and "123 4567" not in body and "[staff]" in body and "[number]" in body
    data = json.loads(body)
    assert data["method"] == "whatsapp_enquiry" and data["script"] == "dealer_cash_en v2"
    for f in res.output["findings"]:
        assert "Sam" not in f["text"] and f["evidence"][0]["type"] == "transcript"
        assert set(f["evidence"][0]["redacted"]) == {"staff_names", "personal_phone_numbers"}


# ------------------------------------------------------------------------------------- pacing


def test_one_enquiry_per_company_and_no_repeat_to_the_same_number(session) -> None:
    w = build_ms_world(session)
    assert w.start().status == "started"
    again = w.start()
    assert again.status == "skipped" and "already enquired" in again.reason
    twin = add_company(w, "Falcon Motors Branch", COMPANY_NUMBER)  # same published number
    w.clock.advance(minutes=5)
    rep = w.start(twin)
    assert rep.status == "skipped" and "within the last 180 days" in rep.reason


def test_gap_and_daily_cap_on_the_mystery_number(session) -> None:
    w = build_ms_world(session)
    w.account.current_daily_volume = 2
    a = add_company(w, "Desert Cars", "+971502223333")
    b = add_company(w, "Oasis Autos", "+971503334444")
    assert w.start().status == "started"
    soon = w.start(a)
    assert soon.status == "deferred" and "too soon" in soon.reason
    assert soon.next_at == w.clock.now() + timedelta(seconds=120)
    w.clock.advance(minutes=3)
    assert w.start(a).status == "started"
    w.clock.advance(minutes=3)
    capped = w.start(b)
    assert capped.status == "deferred" and "daily enquiry cap" in capped.reason
    assert capped.next_at == dubai(2026, 11, 11, 10, 0)  # tomorrow, in the band
    assert len([c for c in w.fake.calls if c[0] == "start_chat"]) == 2


def test_no_target_or_no_mystery_number_is_skipped(session) -> None:
    w = build_ms_world(session)
    w.cp.verification = "unverified"
    session.flush()
    got = w.start()  # unverified: the number is checked first; with no checker account it waits (not skipped)
    assert got.status == "deferred" and "number checker" in got.reason and w.fake.calls == []
    w.cp.verification = "verified"
    w.account.config = {"roles": ["send"]}
    session.flush()
    out = w.start()
    assert out.status == "skipped" and "no dedicated mystery-shop" in out.reason
    assert w.fake.calls == []


def test_outside_the_time_band_is_deferred(session) -> None:
    w = build_ms_world(session, now=dubai(2026, 11, 10, 14, 0))
    out = w.start()
    assert out.status == "deferred" and out.rule == "PR-007"
    assert out.next_at == dubai(2026, 11, 11, 10, 0)
    assert session.scalars(select(ResearchEnquiry)).all() == []


def test_human_task_kind_is_known(session) -> None:
    w = build_ms_world(session)
    w.start()
    w.reply("Who is this?", after=timedelta(minutes=2))
    (task,) = session.scalars(select(HumanTask)).all()
    assert task.kind == "escalation_reply" and task.campaign_id == w.campaign.id and task.lead_id is None


def test_messages_from_us_are_not_stored_twice(session) -> None:
    w = build_ms_world(session)
    w.start()
    e = w.enquiry()
    echo = ChatMessage(
        message_id="echo-1",
        chat_id=e.provider_chat_id,
        text="Hi, is the car you have listed still available? What's the price?",
        sent_at=w.clock.now(),
        is_from_us=True,
    )
    got = we.route_inbound(session, w.account, w.chat(), [echo], clock=w.clock, sender=w.fake)
    assert got["stored"] == 0 and len(w.enquiry().transcript) == 1
