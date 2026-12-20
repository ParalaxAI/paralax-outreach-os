"""Workspace edits never bypass the existing approvals, DNC or nine send checks."""

import pytest

from paralax.db.models import Approval, Job
from paralax.domain.suppression import suppress
from paralax.services.batches import request_sample_approval
from paralax.services.campaigns import ApprovalAlreadyDecided, decide_approval
from paralax.services.workspace_drafts import draft_hash, edit_draft
from tests.unit.test_strategy_workspace import editable_world

pytestmark = pytest.mark.guardrail


def test_edit_returns_old_approval_and_rebinds_waiting_work_without_sending(session, clock):
    world, user = editable_world(session, clock)
    old = request_sample_approval(session, world.batch, requested_by=user.id, clock=clock)
    job = Job(
        kind="message.send",
        campaign_id=world.campaign.id,
        payload={"message_id": world.message.id},
        idempotency_key="waiting-send",
        status="waiting",
        waiting_for=f"approval:{old.id}",
        run_after=clock.now(),
    )
    session.add(job)
    session.flush()
    row = edit_draft(
        session,
        campaign_id=world.campaign.id,
        message_id=world.message.id,
        user=user,
        subject=world.message.subject,
        body=world.message.body,
        base_hash=draft_hash(world.message),
        request_key="reviewed-edit",
        clock=clock,
    )
    assert old.status == "changes_requested" and job.status == "waiting"
    assert job.waiting_for == f"approval:{row.result['approval_id']}"
    with pytest.raises(ApprovalAlreadyDecided):
        decide_approval(session, old.id, user=user, decision="approved", clock=clock)
    report = world.run()
    assert len(report.checked) == 9 and not report.allowed
    assert "approvals:batch_not_released" in report.reasons()


def test_new_sample_approval_cannot_remove_stop_suppression(session, clock):
    world, user = editable_world(session, clock)
    row = edit_draft(
        session,
        campaign_id=world.campaign.id,
        message_id=world.message.id,
        user=user,
        subject=world.message.subject,
        body=world.message.body,
        base_hash=draft_hash(world.message),
        request_key="stopped-edit",
        clock=clock,
    )
    approval = session.get_one(Approval, row.result["approval_id"])
    decide_approval(session, approval.id, user=user, decision="approved", clock=clock)
    suppress(session, type="email", value=world.cp.value_normalized, reason="STOP", clock=clock)
    report = world.run()
    assert len(report.checked) == 9 and not report.allowed and "dnc" in report.blocked_gates
