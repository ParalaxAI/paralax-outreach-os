"""Owner, 10 Nov: ticking WhatsApp on the brief is enough for the draft step to write WhatsApp first messages.
One first message per lead: WhatsApp if ticked and verified, else email if ticked."""

from __future__ import annotations

from sqlalchemy import select

from paralax.core.config import Settings
from paralax.db.models import Job, MessageBatch
from paralax.orchestrator.handlers import JobContext
from paralax.orchestrator.pipeline import draft_first_touches
from tests.guardrails.builders import build_world


def _run(session, clock, campaign_id, **payload):
    job = Job(
        kind="pipeline.draft_first_touches",
        payload={"campaign_id": campaign_id, **payload},
        idempotency_key="t",
        run_after=clock.now(),
    )
    ctx = JobContext(session=session, clock=clock, settings=Settings(), worker_id="t")
    return draft_first_touches(ctx, job)


def _jobs(session, channel):
    return [
        j
        for j in session.scalars(select(Job).where(Job.kind == "agent.copywriter"))
        if j.payload["input"].get("channel") == channel
    ]


def test_whatsapp_ticked_drafts_whatsapp_for_verified_numbers(session, clock) -> None:
    w = build_world(session, clock, channel="whatsapp")  # both leads have a verified WhatsApp number
    w.brief.limits = {**w.brief.limits, "channels_allowed": ["email", "whatsapp"]}
    w.other_cp.verification = "unverified"  # the other lead has no verified WhatsApp -> email
    session.flush()
    out = _run(session, clock, w.campaign.id)
    assert set(out["batches"]) == {"whatsapp", "email"}
    assert [j.payload["input"]["lead_id"] for j in _jobs(session, "whatsapp")] == [w.lead.id]
    assert [j.payload["input"]["lead_id"] for j in _jobs(session, "email")] == [w.other_lead.id]
    channels = {b.channel for b in session.scalars(select(MessageBatch))}
    assert channels == {"whatsapp", "email"}


def test_whatsapp_not_ticked_never_drafts_whatsapp(session, clock) -> None:
    w = build_world(session, clock, channel="whatsapp")
    w.brief.limits = {**w.brief.limits, "channels_allowed": ["email"]}
    session.flush()
    out = _run(session, clock, w.campaign.id)
    assert set(out["batches"]) == {"email"} and _jobs(session, "whatsapp") == []


def test_only_whatsapp_ticked_and_no_verified_number_drafts_nothing(session, clock) -> None:
    w = build_world(session, clock, channel="whatsapp")
    w.brief.limits = {**w.brief.limits, "channels_allowed": ["whatsapp"]}
    w.cp.verification = w.other_cp.verification = "unverified"
    session.flush()
    out = _run(session, clock, w.campaign.id)
    assert out["batches"] == {} and _jobs(session, "whatsapp") == []
