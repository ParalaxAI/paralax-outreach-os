"""With a database: load the record, persist the draft (idempotent, claims linked), pass the real send gates,
the Channel Operator's acceptance rule, an approved decision applied, and the KPIs."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from paralax.agents.copywriter.acceptance import accept, check_copywriter_handover
from paralax.agents.copywriter.kpis import first_message_reply_rate, proposal_approval_rate
from paralax.agents.copywriter.persist import persist
from paralax.db.models import Decision, HandoverCheck, Message, MessageClaim
from paralax.llm import FakeLLM
from paralax.orchestrator import queue
from tests.agents.copywriter.helpers import ACME_CLAIM, acme_draft, acme_input, add_peer_finding, run
from tests.guardrails.builders import assert_passes, build_world


@pytest.fixture
def world(session, clock):
    w = build_world(session, clock)
    w.peer = add_peer_finding(w)
    return w


def _write(world, clock, **kw):
    llm = FakeLLM({"copywriter.write": acme_draft(world.finding.id)})
    return run(
        llm, acme_input(world, **kw), session=world.session, clock=clock, campaign_id=world.campaign.id
    )


def test_db_record_is_loaded_and_the_draft_passes_self_check(world, clock) -> None:
    result = _write(world, clock)
    out = result.output
    assert out["decision"] == "write", out.get("reasons")
    assert out["lead_id"] == world.lead.id and out["self_check"]["attempts"] == 1
    claims = out["message"]["claims"]
    assert {c["finding_id"] for c in claims} == {world.finding.id, world.peer.id}
    assert out["information"]["proof"] == world.finding.id


def test_peer_count_without_a_finding_is_cut(session, clock) -> None:
    w = build_world(session, clock)  # no peer-count finding: the number cannot pass Gate 3
    llm = FakeLLM({"*": acme_draft(w.finding.id)})
    out = run(llm, acme_input(w), session=session, clock=clock).output
    assert out["decision"] == "escalate" and "evidence:unsupported_number:40" in out["reasons"]


def test_persist_is_idempotent_with_claims_linked(world, clock) -> None:
    s = world.session
    result = _write(world, clock)
    first = persist(s, result, campaign_id=world.campaign.id, clock=clock)
    assert first["created"] and first["status"] == "draft"
    msg = s.get(Message, first["message_id"])
    assert msg.is_first_touch and msg.sending_account_id is None and msg.batch_id == world.batch.id
    assert msg.variant_id == "jab1:default" and msg.playbook_version_id == "pv-test"
    assert msg.gate_results["copywriter"]["step"] == "jab1" and msg.gate_results["is_reply"] is False
    rows = s.scalars(select(MessageClaim).where(MessageClaim.message_id == msg.id)).all()
    assert {(r.claim_text, r.finding_id) for r in rows} >= {(ACME_CLAIM, world.finding.id)}
    assert {r.finding_id for r in rows} == {world.finding.id, world.peer.id}

    again = persist(s, result, campaign_id=world.campaign.id, clock=clock)
    assert again["message_id"] == msg.id and not again["created"] and again["updated"]
    assert len(s.scalars(select(MessageClaim).where(MessageClaim.message_id == msg.id)).all()) == len(rows)

    msg.status = "approved"  # once it has left draft, a re-run never touches it
    third = persist(s, result, campaign_id=world.campaign.id, clock=clock)
    assert third["message_id"] == msg.id and not third["updated"] and third["status"] == "approved"

    esc = persist(s, {"decision": "escalate", "reason": "x"}, campaign_id=world.campaign.id, clock=clock)
    assert esc == {
        "created": False,
        "updated": False,
        "message_id": None,
        "decision": "escalate",
        "reason": "x",
    }
    with pytest.raises(ValueError):
        persist(s, result, campaign_id="another-campaign", clock=clock)


def test_persisted_message_passes_the_real_send_gates_and_acceptance(world, clock) -> None:
    s = world.session
    res = persist(s, _write(world, clock), campaign_id=world.campaign.id, clock=clock)
    msg = s.get(Message, res["message_id"])
    assert accept(s, msg, clock=clock) == []
    assert check_copywriter_handover(s, msg, clock=clock)
    assert s.scalars(select(HandoverCheck)).one().passed

    # the Channel Operator assigns the account; then every send gate passes
    world.message.status = "failed"  # the builder's own message is not ours
    msg.sending_account_id, msg.contact_point_id, msg.thread_id = (
        world.account.id,
        world.cp.id,
        world.thread.id,
    )
    msg.status = "approved"
    world.message = msg
    assert_passes(world.run())


def test_acceptance_rejects_a_tampered_message(world, clock) -> None:
    s = world.session
    res = persist(s, _write(world, clock), campaign_id=world.campaign.id, clock=clock)
    msg = s.get(Message, res["message_id"])
    msg.body = msg.body.replace("Want me to send", "See https://paralax.ai. Want me to send")
    reasons = accept(s, msg, clock=clock)
    assert "content:link_in_first_message" in reasons and "copy:link_before_reply" in reasons
    assert not check_copywriter_handover(s, msg, clock=clock)


def test_an_approved_decision_is_applied_not_proposed_again(world, clock) -> None:
    s = world.session
    job = queue.enqueue(
        s, kind="agent.copywriter", idempotency_key="cw-j1", lead_id=world.lead.id, clock=clock
    )
    d = Decision(
        agent="copywriter",
        job_id=job.id,
        campaign_id=world.campaign.id,
        scope_type="lead",
        scope_ref={"lead_id": world.lead.id, "company_id": world.company.id},
        default_key="content.max_words.email",
        default_value=80,
        proposed_value=90,
        status="approved",
    )
    s.add(d)
    s.flush()
    draft = {**acme_draft(world.finding.id), "deviation": {"kind": "longer_message", "proposed_value": 90}}
    result = run(
        FakeLLM({"copywriter.write": draft}), acme_input(world), session=s, clock=clock, job_id=job.id
    )
    assert result.proposed_decisions == []
    assert result.output["applied_decision_ids"] == [d.id]
    res = persist(s, result, campaign_id=world.campaign.id, clock=clock)
    assert s.get(Message, res["message_id"]).applied_decision_ids == [d.id]


def test_kpis(world, clock) -> None:
    s = world.session
    res = persist(s, _write(world, clock), campaign_id=world.campaign.id, clock=clock)
    msg = s.get(Message, res["message_id"])
    world.message.status = "failed"
    msg.status, msg.sent_at = "sent", clock.now() - timedelta(days=2)
    s.add(
        Message(
            lead_id=world.lead.id,
            channel="email",
            direction="in",
            body="yes please",
            received_at=clock.now() - timedelta(days=1),
            status="delivered",
        )
    )
    s.flush()
    stats = first_message_reply_rate(s, campaign_id=world.campaign.id)
    assert stats == {"jab1:default": {"sent": 1, "replied": 1, "rate": 1.0, "meets_target": True}}

    for status in ("approved", "rejected", "rejected", "pending"):
        s.add(
            Decision(
                agent="copywriter",
                scope_type="lead",
                default_key="jab3.form",
                status=status,
                default_value="text",
                proposed_value="voice_note",
                campaign_id=world.campaign.id,
            )
        )
    s.flush()
    rate = proposal_approval_rate(s, campaign_id=world.campaign.id)
    assert rate["proposed"] == 4 and rate["approved"] == 1 and rate["rate"] == pytest.approx(1 / 3)
