"""The Analyst leaves testing-mode traffic out of every KPI, says how much it left out, and shows which cards
are still waiting for data."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from paralax.agents.analyst import kpis as live
from paralax.agents.analyst.review import analyst_defaults
from paralax.db.models import Event, Message
from tests.agents.analyst import world


def _kpis(session, clock, w):
    return live.campaign_kpis(session, w.campaign.id, now=clock.now(), d=analyst_defaults())


def _redirect(session, clock, w, lead_ids: list[str]) -> None:
    """Mark these leads' first sends as testing-mode redirects to the owner's phone."""
    for lead_id in lead_ids:
        msg = session.scalars(select(Message).where(Message.lead_id == lead_id)).first()
        world.ev(
            session,
            clock,
            clock.now() - timedelta(days=30),
            entity_type="message",
            entity_id=msg.id,
            type="sandbox.redirected",
            campaign_id=w.campaign.id,
            payload={},
        )
    session.flush()


def test_real_sends_are_counted_as_before(session, clock) -> None:
    w = world.build(session, clock, people=20, replies=0)
    m = _kpis(session, clock, w)
    assert m["testing_traffic_excluded"] == {"sends": 0, "owner_replies": 0}
    assert live.card_by_key(m["cards"])["copywriter__first_message_reply_rate"]["denominator"] == 20


def test_testing_mode_sends_are_not_outreach(session, clock) -> None:
    w = world.build(session, clock, people=20, replies=0)
    _redirect(session, clock, w, [lead.id for lead in w.leads[:5]])
    m = _kpis(session, clock, w)
    assert m["testing_traffic_excluded"]["sends"] == 5
    cw = live.card_by_key(m["cards"])["copywriter__first_message_reply_rate"]
    assert cw["denominator"] == 15  # only the 15 real first messages


def test_the_owner_answering_a_test_message_is_not_a_reply(session, clock) -> None:
    w = world.build(session, clock, people=20, replies=0)
    lead = w.leads[0]
    reply = Message(lead_id=lead.id, channel="whatsapp", direction="in", status="delivered", body="yes")
    session.add(reply)
    session.flush()
    at = clock.now() - timedelta(days=29)
    world.ev(
        session,
        clock,
        at,
        entity_type="message",
        entity_id=reply.id,
        type="message.received",
        campaign_id=w.campaign.id,
        payload={"message_id": reply.id, "channel": "whatsapp", "matched_by": "sandbox_owner_reply"},
    )
    world.ev(
        session,
        clock,
        at,
        entity_type="lead",
        entity_id=lead.id,
        type="conversation.classified",
        campaign_id=w.campaign.id,
        payload={"label": "positive", "counts_as_reply": True, "message_id": reply.id},
    )
    session.flush()
    m = _kpis(session, clock, w)
    assert m["testing_traffic_excluded"]["owner_replies"] == 1
    cw = live.card_by_key(m["cards"])["copywriter__first_message_reply_rate"]
    assert cw["numerator"] == 0
    # the event stays in the log; it is only left out of the numbers
    assert session.scalars(select(Event).where(Event.type == "conversation.classified")).first()


def test_readiness_lists_what_each_waiting_card_needs(session, clock) -> None:
    w = world.build(session, clock, people=10, replies=0)
    r = _kpis(session, clock, w)["readiness"]
    assert r["insufficient_data"] >= 1 and r["not_measurable"] >= 1
    assert all(item["key"] and item["needs"] for item in r["waiting_for"])
