"""Edit only unsent, unreleased drafts; preserve lineage and require fresh Gate 3 coverage."""

from sqlalchemy import select

from paralax.db.events import record_event
from paralax.db.models import (
    Approval,
    Job,
    Lead,
    Message,
    MessageBatch,
    Person,
    SendAttempt,
    WorkflowOperation,
)
from paralax.services.batches import request_sample_approval
from paralax.services.campaign_workspace import owned_campaign
from paralax.services.campaigns import canonical_json, decide_approval, sha256_hex


def draft_hash(message):
    return sha256_hex(canonical_json({"subject": message.subject, "body": message.body}))


def edit_draft(session, *, campaign_id, message_id, user, subject, body, base_hash, request_key, clock):
    if user.role != "admin":
        raise ValueError("An admin must review draft changes.")
    campaign = owned_campaign(session, campaign_id, user, lock=True)
    if not campaign.project_id:
        raise ValueError("Use the existing review flow for a campaign without an agency workspace.")
    subject, body = subject.strip(), body.strip()
    if len(subject) > 300 or not 1 <= len(body) <= 10000 or not request_key or len(request_key) > 64:
        raise ValueError("Enter a subject under 300 and body between one and 10,000 characters.")
    value = {"message_id": message_id, "subject": subject, "body": body, "base_hash": base_hash}
    digest = sha256_hex(canonical_json(value))
    key = f"{user.id}:{campaign.id}:edit:{request_key}"
    old = session.scalar(select(WorkflowOperation).where(WorkflowOperation.request_key == key))
    if old:
        if old.payload_hash != digest:
            raise ValueError("This request key belongs to different edits.")
        return old
    message = session.get(Message, message_id, with_for_update=True)
    lead = session.get(Lead, message.lead_id) if message else None
    person = session.get(Person, lead.person_id) if lead else None
    if (
        message is None
        or lead is None
        or lead.campaign_id != campaign.id
        or person is None
        or person.erased_at
    ):
        raise LookupError("Draft not found.")
    if message.direction != "out" or message.status not in ("draft", "checked", "in_sample"):
        raise ValueError("Only an unreleased outgoing draft can be edited.")
    if draft_hash(message) != base_hash:
        raise ValueError("This draft changed. Reload it before editing.")
    batch = session.get(MessageBatch, message.batch_id, with_for_update=True) if message.batch_id else None
    if (
        batch is None
        or batch.campaign_id != campaign.id
        or batch.status not in ("drafting", "returned", "sample_pending")
    ):
        raise ValueError("The draft needs an unreleased campaign batch.")
    ids = list(session.scalars(select(Message.id).where(Message.batch_id == batch.id)))
    if session.scalar(select(SendAttempt.id).where(SendAttempt.message_id.in_(ids)).limit(1)):
        raise ValueError("This batch has a send attempt; use the existing reconciliation/review flow.")
    previous = session.get(Approval, batch.sample_approval_id) if batch.sample_approval_id else None
    previous_id = batch.sample_approval_id
    if previous and previous.status == "pending":
        decide_approval(
            session,
            previous.id,
            user=user,
            decision="changes_requested",
            notes="Draft edited in campaign workspace; a fresh sample review is required.",
            clock=clock,
        )
    message.subject, message.body, message.status = subject, body, "draft"
    # Retain claims, contact, agent/playbook and evidence links. Every send gate still rechecks actual text.
    message.gate_results = {}
    batch.status = "drafting"
    session.flush()
    required_ids = {message.id}
    edited_id = WorkflowOperation.result["message_id"].as_string()
    required_ids.update(
        session.scalars(
            select(edited_id).where(
                WorkflowOperation.campaign_id == campaign.id,
                WorkflowOperation.kind == "message_revision",
                edited_id.in_(ids),
            )
        )
    )
    approval = request_sample_approval(
        session, batch, requested_by=user.id, clock=clock, required_message_ids=sorted(required_ids)
    )
    if previous_id:
        for job in session.scalars(
            select(Job).where(
                Job.campaign_id == campaign.id,
                Job.kind == "message.send",
                Job.status == "waiting",
                Job.waiting_for == f"approval:{previous_id}",
            )
        ):
            if job.payload.get("message_id") in ids:
                job.waiting_for = f"approval:{approval.id}"
    row = WorkflowOperation(
        owner_user_id=user.id,
        project_id=campaign.project_id,
        campaign_id=campaign.id,
        kind="message_revision",
        request_key=key,
        payload_hash=digest,
        payload={**value, "person_id": person.id},
        result={"approval_id": approval.id, "message_id": message.id},
        status="completed",
    )
    session.add(row)
    record_event(
        session,
        entity_type="message",
        entity_id=message.id,
        type="message.review_revision",
        actor_type="user",
        actor_id=user.id,
        campaign_id=campaign.id,
        payload={"base_hash": base_hash, "revised_hash": draft_hash(message), "approval_id": approval.id},
        clock=clock,
    )
    session.flush()
    return row
