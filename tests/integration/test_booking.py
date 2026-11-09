"""Booking link adapter (capability ``booking``) and the booking webhooks.

Locked (guardrail): unsigned / wrongly signed / stale deliveries are rejected and nothing is stored; no
booking binding → no link → the meeting request stays a human task (agents never book for anyone).
"""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from paralax.adapters.capabilities.booking import lead_id_from_ref, lead_ref
from paralax.adapters.impl import booking_calcom, booking_calendly
from paralax.adapters.impl._common import AdapterNotConfigured
from paralax.adapters.impl.booking_fake import DEFAULT_LINK, FakeBooking
from paralax.adapters.registry import get_adapter
from paralax.core.config import Settings
from paralax.db.models import AdapterBinding, Event, HumanTask, Lead
from paralax.domain.lead_states import LeadState
from paralax.services.booking import booking_link_for, handle_booking_event
from paralax.web.app import create_app
from tests.agents.conversation_manager.world import (
    cm_jobs,
    llm_with,
    make_world,
    qualify,
    receive,
    reply_messages,
    run_job,
)
from tests.guardrails.builders import build_world

CAL_SECRET = "test-cal-secret"  # noqa: S105 - test value
CALENDLY_SECRET = "test-calendly-key"  # noqa: S105 - test value
MEETING = "Sounds interesting, can we set up a short call next week?"


def _bind(session, impl: str = "fake", config: dict | None = None, campaign_id: str | None = None) -> None:
    session.add(
        AdapterBinding(
            capability="booking", implementation=impl, config=config or {}, campaign_id=campaign_id
        )
    )
    session.flush()


# --------------------------------------------------------------------------------------------- the adapter


def test_fake_link_is_tagged_with_the_lead_reference() -> None:
    fake = FakeBooking()
    link = fake.scheduling_link(lead_ref=lead_ref("abc-123-def"))
    assert link == f"{DEFAULT_LINK}?ref=plx-abc-123-def"
    assert lead_id_from_ref(link) == "abc-123-def"
    assert FakeBooking({"link": "http://not-https.example/x"}).scheduling_link() is None


def test_real_adapters_need_their_keys(monkeypatch) -> None:
    for var in ("CALCOM_API_KEY", "CALENDLY_TOKEN"):
        monkeypatch.setenv(var, "")
    for impl in ("calcom", "calendly"):
        with pytest.raises(AdapterNotConfigured):
            get_adapter("booking", impl)


def test_calcom_and_calendly_links_carry_the_reference() -> None:
    cal = booking_calcom.CalcomBooking("cal_test", config={"link": "https://cal.com/paralax/20min"})
    assert cal.scheduling_link(lead_ref="plx-L1xxxxx") == (
        "https://cal.com/paralax/20min?metadata%5Bparalax_ref%5D=plx-L1xxxxx"
    )
    cy = booking_calendly.CalendlyBooking("tok", config={"link": "https://calendly.com/paralax/20min"})
    assert cy.scheduling_link(lead_ref="plx-L1xxxxx") == (
        "https://calendly.com/paralax/20min?utm_source=paralax&utm_content=plx-L1xxxxx"
    )


def test_calcom_link_lookup_reads_booking_url_from_the_api() -> None:
    import httpx

    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["headers"] = dict(request.headers)
        seen["params"] = dict(request.url.params)
        return httpx.Response(
            200, json={"status": "success", "data": [{"bookingUrl": "https://cal.com/r/20"}]}
        )

    cal = booking_calcom.CalcomBooking(
        "cal_test",
        config={"username": "r", "event_slug": "20"},
        transport=httpx.MockTransport(handler),
    )
    assert cal.scheduling_link() == "https://cal.com/r/20"
    assert seen["headers"]["cal-api-version"] == booking_calcom.API_VERSION
    assert seen["headers"]["authorization"] == "Bearer cal_test"
    assert seen["params"] == {"username": "r", "eventSlug": "20"}


@pytest.mark.guardrail
def test_no_binding_means_no_link(session, clock) -> None:
    w = build_world(session, clock, channel="whatsapp")
    assert booking_link_for(session, w.campaign.id, lead_id=w.lead.id) is None  # fake is never implicit


def test_bound_fake_gives_the_policy_link_tagged(session, clock) -> None:
    w = build_world(session, clock, channel="whatsapp")
    _bind(session)
    link = booking_link_for(session, w.campaign.id, lead_id=w.lead.id, fallback="https://cal.example/p/x")
    assert link == f"https://cal.example/p/x?ref=plx-{w.lead.id}"


# --------------------------------------------------------------------------------------------- CM hook


@pytest.mark.guardrail
def test_meeting_request_without_a_link_stays_a_human_task(session, clock) -> None:
    w = make_world(session, clock)
    msg, _ = receive(w, MEETING)
    llm = llm_with({MEETING: {"label": "meeting_request", "confidence": 0.95}})
    qualify(session, clock, llm)
    (job,) = cm_jobs(session, msg.id)
    run_job(session, clock, job, llm)
    tasks = list(session.scalars(select(HumanTask).where(HumanTask.lead_id == w.lead.id)))
    assert any("meeting_request_no_link" in t.reason for t in tasks)
    assert not any("booking.example" in (m.body or "") for m in reply_messages(session, w.lead.id))
    assert w.lead.state != LeadState.MEETING_BOOKED.value


def test_meeting_request_with_a_bound_link_sends_the_tagged_link(session, clock) -> None:
    w = make_world(session, clock)
    _bind(session)
    msg, _ = receive(w, MEETING)
    llm = llm_with({MEETING: {"label": "meeting_request", "confidence": 0.95}})
    qualify(session, clock, llm)
    (job,) = cm_jobs(session, msg.id)
    run_job(session, clock, job, llm)
    bodies = [m.body for m in reply_messages(session, w.lead.id)]
    assert any(f"{DEFAULT_LINK}?ref=plx-{w.lead.id}" in b for b in bodies), bodies
    assert w.lead.state != LeadState.MEETING_BOOKED.value  # only the provider's webhook books


# --------------------------------------------------------------------------------------------- transition


def _replied_world(session, clock):
    w = build_world(session, clock, channel="email")
    w.lead.state = LeadState.REPLIED.value
    session.flush()
    return w


def test_booking_moves_the_lead_to_meeting_booked_once(session, clock) -> None:
    w = _replied_world(session, clock)
    ev = FakeBooking().parse_event(
        {"event": "booked", "uid": "b1", "ref": lead_ref(w.lead.id), "start": "2026-11-12T10:00:00+04:00"}
    )
    assert handle_booking_event(session, ev, clock=clock)["result"] == "booked"
    assert handle_booking_event(session, ev, clock=clock)["result"] == "duplicate"
    session.flush()
    assert w.lead.state == LeadState.MEETING_BOOKED.value
    types = [e.type for e in session.scalars(select(Event).where(Event.entity_id == w.lead.id))]
    assert types.count("meeting.booked") == 1 and "lead.state_changed" in types


def test_booking_matched_by_email_when_the_reference_is_missing(session, clock) -> None:
    w = _replied_world(session, clock)
    ev = FakeBooking().parse_event({"event": "booked", "uid": "b2", "email": w.cp.value_normalized.upper()})
    assert handle_booking_event(session, ev, clock=clock)["result"] == "booked"


def test_unmatched_or_odd_bookings_become_human_tasks(session, clock) -> None:
    w = build_world(session, clock, channel="email")  # lead is "new": can't jump to Meeting booked
    fake = FakeBooking()
    res = handle_booking_event(
        session, fake.parse_event({"event": "booked", "uid": "b3", "ref": lead_ref(w.lead.id)}), clock=clock
    )
    assert res["result"] == "needs_review" and w.lead.state == "new"
    res = handle_booking_event(
        session, fake.parse_event({"event": "booked", "uid": "b4", "email": "nobody@x.example"}), clock=clock
    )
    assert res["result"] == "unmatched"
    session.flush()
    assert len(list(session.scalars(select(HumanTask)))) == 2


def test_cancellation_moves_back_to_warm_with_a_task(session, clock) -> None:
    w = _replied_world(session, clock)
    fake = FakeBooking()
    ref = lead_ref(w.lead.id)
    handle_booking_event(session, fake.parse_event({"event": "booked", "uid": "b5", "ref": ref}), clock=clock)
    res = handle_booking_event(
        session, fake.parse_event({"event": "cancelled", "uid": "b5", "ref": ref}), clock=clock
    )
    assert res["result"] == "cancelled" and w.lead.state == LeadState.WARM.value


# --------------------------------------------------------------------------------------------- webhooks


@pytest.fixture
def client(factory, clock):
    app = create_app(
        factory=factory,
        settings=Settings(paralax_env="test", secret_key="test-secret-key-not-for-prod"),  # noqa: S106
        clock=clock,
    )
    app.state.booking_webhook_secrets = {"calcom": CAL_SECRET, "calendly": CALENDLY_SECRET}
    with TestClient(app) as c:
        yield c


@pytest.fixture
def lead_id(factory, clock):
    s = factory()
    w = build_world(s, clock, channel="email")
    w.lead.state = LeadState.REPLIED.value
    s.commit()
    lid = w.lead.id
    s.close()
    return lid


def _cal_body(lead_id: str, uid: str = "cal-uid-1") -> bytes:
    return json.dumps(
        {
            "triggerEvent": "BOOKING_CREATED",
            "createdAt": "2026-11-09T08:00:00Z",
            "payload": {
                "uid": uid,
                "startTime": "2026-11-12T06:00:00Z",
                "endTime": "2026-11-12T06:20:00Z",
                "attendees": [{"email": "someone@x.example", "name": "X"}],
                "metadata": {"paralax_ref": lead_ref(lead_id)},
            },
        }
    ).encode()


def _state(factory, lead_id: str) -> str:
    with factory() as s:
        return s.get(Lead, lead_id).state


@pytest.mark.guardrail
def test_calcom_webhook_signature_is_required(client, factory, lead_id) -> None:
    body = _cal_body(lead_id)
    r = client.post("/webhooks/booking/calcom", content=body)
    assert r.status_code == 401
    r = client.post("/webhooks/booking/calcom", content=body, headers={"x-cal-signature-256": "00" * 32})
    assert r.status_code == 401
    r = client.post(
        "/webhooks/booking/calcom",
        content=body,
        headers={"x-cal-signature-256": booking_calcom.sign("wrong-secret", body)},
    )
    assert r.status_code == 401
    assert _state(factory, lead_id) == LeadState.REPLIED.value
    with factory() as s:
        assert not list(s.scalars(select(Event).where(Event.entity_type == "booking")))


def test_calcom_webhook_books_the_meeting(client, factory, lead_id) -> None:
    body = _cal_body(lead_id)
    headers = {"x-cal-signature-256": booking_calcom.sign(CAL_SECRET, body)}
    r = client.post("/webhooks/booking/calcom", content=body, headers=headers)
    assert r.status_code == 200 and r.json()["result"] == "booked"
    assert _state(factory, lead_id) == LeadState.MEETING_BOOKED.value
    r = client.post("/webhooks/booking/calcom", content=body, headers=headers)
    assert r.json()["result"] == "duplicate"


@pytest.mark.guardrail
def test_calendly_webhook_signature_and_replay_window(client, factory, clock, lead_id) -> None:
    body = json.dumps(
        {
            "event": "invitee.created",
            "created_at": "2026-11-09T08:00:00.000000Z",
            "payload": {
                "email": "someone@x.example",
                "uri": "https://api.calendly.com/scheduled_events/E1/invitees/I1",
                "scheduled_event": {"start_time": "2026-11-12T06:00:00.000000Z"},
                "tracking": {"utm_source": "paralax", "utm_content": lead_ref(lead_id)},
            },
        }
    ).encode()
    now = int(clock.now().timestamp())
    stale = booking_calendly.signature_header(CALENDLY_SECRET, body, now - 600)
    r = client.post("/webhooks/booking/calendly", content=body, headers={"Calendly-Webhook-Signature": stale})
    assert r.status_code == 401
    bad = booking_calendly.signature_header("nope", body, now)
    r = client.post("/webhooks/booking/calendly", content=body, headers={"Calendly-Webhook-Signature": bad})
    assert r.status_code == 401
    assert _state(factory, lead_id) == LeadState.REPLIED.value
    good = booking_calendly.signature_header(CALENDLY_SECRET, body, now - 30)
    r = client.post("/webhooks/booking/calendly", content=body, headers={"Calendly-Webhook-Signature": good})
    assert r.status_code == 200 and r.json()["result"] == "booked"
    assert _state(factory, lead_id) == LeadState.MEETING_BOOKED.value


@pytest.mark.guardrail
def test_webhook_without_a_configured_key_is_refused(client, lead_id) -> None:
    client.app.state.booking_webhook_secrets = {"calcom": "", "calendly": ""}
    body = _cal_body(lead_id)
    r = client.post("/webhooks/booking/calcom", content=body, headers={"x-cal-signature-256": "x"})
    assert r.status_code == 503
    # an unknown provider is refused too (CSRF-protected like any other non-webhook path)
    assert client.post("/webhooks/booking/other", content=body).status_code in (403, 404)


def test_calendly_tolerance_constant_matches_docs() -> None:
    assert booking_calendly.TOLERANCE == timedelta(minutes=3)
