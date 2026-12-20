"""Archive raw operation data on erasure/retention; preserve anonymous per-row accounting."""

import json

from sqlalchemy import select

from paralax.db.models import (
    Approval,
    Company,
    ContactPoint,
    Finding,
    ImportRowAudit,
    Lead,
    Person,
    ProspectExclusion,
    WorkflowOperation,
)
from paralax.domain.normalize import email_domain, normalize_email
from paralax.domain.suppression import hash_value


def _archive(row):
    counts = {k: v for k, v in row.result.items() if k in ("total", "imported", "skipped", "scanned")}
    row.payload = {}
    row.result = {**counts, "privacy_archived": True}
    if row.status not in ("completed", "approved"):
        row.status = "cancelled"
    row.revision += 1


def scrub_operations(session, *, email=None, linkedin=None, person_id=None):
    emails = {normalize_email(email)} if email else set()
    domains = {email_domain(email)} if email else set()
    if person_id:
        person = session.get(Person, person_id)
        if person and person.company_id:
            company = session.get(Company, person.company_id)
            if company and company.normalized_domain:
                domains.add(company.normalized_domain)
        for point in session.scalars(select(ContactPoint).where(ContactPoint.person_id == person_id)):
            if point.channel == "email" and point.erased_at is None:
                emails.add(point.value_normalized)
    needles = {
        s.casefold() for s in [*emails, *domains, linkedin, str(person_id) if person_id else None] if s
    }
    for row in session.scalars(select(WorkflowOperation)):
        value = json.dumps([row.payload, row.result], ensure_ascii=False).casefold()
        if any(needle in value for needle in needles):
            _archive(row)
    if person_id:
        # Message sample snapshots and source excerpts are raw data too, not just operation payloads.
        lead_ids = set(session.scalars(select(Lead.id).where(Lead.person_id == person_id)))
        for approval in session.scalars(select(Approval).where(Approval.kind == "message_sample")):
            snapshot = dict(approval.snapshot or {})
            messages = snapshot.get("messages", [])
            if any(item.get("lead_id") in lead_ids for item in messages):
                snapshot["messages"] = [
                    {**item, "subject": "[Erased]", "body": "[Erased]"}
                    if item.get("lead_id") in lead_ids
                    else item
                    for item in messages
                ]
                approval.snapshot = snapshot
        person = session.get(Person, person_id)
        if person and person.company_id:
            for finding in session.scalars(
                select(Finding).where(
                    Finding.company_id == person.company_id,
                    Finding.method == "strategy_source",
                )
            ):
                finding.text, finding.source_url, finding.extra = "[Erased]", "", {}
    digests = {hash_value("email", e) for e in emails if e}
    for audit in session.scalars(select(ImportRowAudit)):
        if (
            audit.email_hash in digests
            or audit.company_domain in domains
            or (person_id and audit.person_id == person_id)
        ):
            audit.client_ref, audit.company_domain, audit.reason = "", "", "erased"
    for exclusion in session.scalars(select(ProspectExclusion)):
        if exclusion.kind == "email" and exclusion.value_hash in digests:
            exclusion.label = "Erased identifier"


def archive_operations(session, cutoff):
    count = 0
    for row in session.scalars(select(WorkflowOperation).where(WorkflowOperation.created_at <= cutoff)):
        if row.payload or not row.result.get("privacy_archived"):
            _archive(row)
            count += 1
    for audit in session.scalars(select(ImportRowAudit).where(ImportRowAudit.created_at <= cutoff)):
        audit.client_ref, audit.company_domain = "", ""
    return count
