"""Dashboards count email correctly (28 Nov 2026): out-of-office auto-replies are not replies, bounced emails
and opt-outs are shown, testing-mode traffic is left out, and a one-click unsubscribe counts as a STOP."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from paralax.db.events import record_event
from paralax.db.models import Lead, Message, Suppression
from paralax.services import analytics, traffic
from tests.web.test_insights import _world


def _leads(s, cid):  # type: ignore[no-untyped-def]
    return {lead.state: lead for lead in s.scalars(select(Lead).where(Lead.campaign_id == cid))}


def _people(summary):  # type: ignore[no-untyped-def]
    return {st["key"]: st["n"] for st in summary["people"]}


def test_auto_reply_is_not_a_reply(factory, clock) -> None:
    ids = _world(factory, clock)
    with factory() as s:
        quiet = _leads(s, ids["a"])["contacted"]  # reached, never replied
        s.add(
            Message(
                lead_id=quiet.id,
                channel="email",
                direction="in",
                received_at=clock.now(),
                gate_results={"inbound": {"auto_reply": True}},
            )
        )
        s.commit()
        h = analytics.summary(s, ids["a"])["headline"]
    assert h["replied"] == 2  # unchanged: the out-of-office does not count


def test_bounces_and_opt_outs_are_shown(factory, clock) -> None:
    ids = _world(factory, clock)
    with factory() as s:
        leads = _leads(s, ids["a"])
        never = leads["new"]
        s.add(
            Message(
                lead_id=never.id,
                channel="email",
                direction="out",
                status="bounced",
                sent_at=clock.now() - timedelta(hours=2),
            )
        )
        replied = leads["replied"]
        msg = s.scalars(select(Message).where(Message.lead_id == replied.id, Message.direction == "in")).one()
        msg.gate_results = {"inbound": {"detector_opt_out": True}}
        s.commit()
        page = analytics.page(s, clock.now(), campaign_id=ids["a"])
    h = page["headline"]
    assert h["bounced"] == 1 and h["opted_out"] == 1
    assert h["reached"] == 3  # a bounced email did not reach anyone
    email = next(c for c in page["channels"] if c["channel"] == "Email")
    assert email["bounced"] == 1


def test_one_click_unsubscribe_counts_as_opted_out(factory, clock) -> None:
    ids = _world(factory, clock)
    with factory() as s:
        lead = _leads(s, ids["a"])["contacted"]
        record_event(
            s,
            entity_type="lead",
            entity_id=lead.id,
            type="lead.unsubscribed",
            actor_type="system",
            actor_id="unsubscribe",
            campaign_id=ids["a"],
            payload={},
            clock=clock,
        )
        s.commit()
        assert analytics.summary(s, ids["a"])["headline"]["opted_out"] == 1


def test_testing_mode_traffic_is_left_out(factory, clock) -> None:
    ids = _world(factory, clock)
    with factory() as s:
        lead = _leads(s, ids["a"])["contacted"]
        out = s.scalars(select(Message).where(Message.lead_id == lead.id, Message.direction == "out")).one()
        record_event(
            s,
            entity_type="message",
            entity_id=out.id,
            type=traffic.SANDBOX_EVENT,
            actor_type="system",
            actor_id="sandbox_email",
            payload={"lead_id": lead.id},
            clock=clock,
        )
        s.commit()
        assert analytics.summary(s, ids["a"])["headline"]["reached"] == 2


def test_pipeline_stop_counts_one_click_unsubscribe(factory, clock) -> None:
    from paralax.db.models import Campaign
    from paralax.services.research_views import pipeline

    ids = _world(factory, clock)
    with factory() as s:
        lead = _leads(s, ids["a"])["contacted"]
        out = s.scalars(select(Message).where(Message.lead_id == lead.id, Message.direction == "out")).one()

        def stop() -> int:
            return next(x.count for x in pipeline(s, s.get_one(Campaign, ids["a"])) if x.key == "stop")

        assert stop() == 0
        s.add(
            Suppression(
                type="person",
                value_hash=f"h-{lead.id}",
                reason="opt_out",
                source=f"unsubscribe:{out.id}",
                created_by="system",
            )
        )
        s.commit()
        assert stop() == 1
