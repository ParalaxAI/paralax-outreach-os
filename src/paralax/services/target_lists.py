"""Gate 2 (human): approval of the qualified target list.

The approval snapshot lists the campaign companies (with priority and name). Approving re-hashes their
CURRENT state, so if anything changed after the request (a company re-prioritised, renamed) the approval
is refused as stale. On approval those companies are marked `in_approved_target_list` (Gate 1 checks it at
send time) and jobs waiting for this approval resume.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.core.ids import new_id
from paralax.db.events import record_event
from paralax.db.models import Approval, CampaignCompany, Company, User
from paralax.services.campaigns import (
    canonical_json,
    register_approval_effect,
    register_subject_hasher,
    sha256_hex,
)


def _snapshot(session: Session, campaign_company_ids: list[str]) -> dict[str, Any]:
    rows = []
    for cc in session.scalars(
        select(CampaignCompany)
        .where(CampaignCompany.id.in_(campaign_company_ids))
        .order_by(CampaignCompany.id)
    ):
        company = session.get_one(Company, cc.company_id)
        rows.append(
            {
                "campaign_company_id": cc.id,
                "company_id": company.id,
                "name": company.name,
                "priority": cc.priority,
                "country": company.country,
            }
        )
    return {"companies": rows}


def _hash(snapshot: dict[str, Any]) -> str:
    return sha256_hex(canonical_json(snapshot))


def _subject_hash(session: Session, approval_id: str) -> str | None:
    approval = session.get(Approval, approval_id)
    if approval is None:
        return None
    ids = [c["campaign_company_id"] for c in (approval.snapshot or {}).get("companies", [])]
    return _hash(_snapshot(session, ids))


register_subject_hasher("target_list", _subject_hash)


def request_target_list_approval(
    session: Session, *, campaign_id: str, campaign_company_ids: list[str], requested_by: str, clock: Clock
) -> Approval:
    snap = _snapshot(session, campaign_company_ids)
    approval_id = new_id()
    approval = Approval(
        id=approval_id,
        kind="target_list",
        campaign_id=campaign_id,
        subject_type="target_list",
        subject_id=approval_id,
        snapshot=snap,
        snapshot_hash=_hash(snap),
        requested_by=requested_by,
    )
    session.add(approval)
    session.flush()
    record_event(
        session,
        entity_type="approval",
        entity_id=approval.id,
        type="approval.requested",
        actor_type="agent",
        actor_id=requested_by,
        campaign_id=campaign_id,
        payload={"kind": "target_list", "companies": len(snap["companies"])},
        clock=clock,
    )
    return approval


def _on_decided(session: Session, approval: Approval, decision: str, user: User, clock: Clock) -> None:
    if decision != "approved":
        return
    from paralax.orchestrator.queue import resume_waiting

    for row in (approval.snapshot or {}).get("companies", []):
        cc = session.get(CampaignCompany, row["campaign_company_id"])
        if cc is not None:
            cc.in_approved_target_list = True
    resumed = resume_waiting(session, f"approval:{approval.id}", clock)
    record_event(
        session,
        entity_type="campaign",
        entity_id=approval.campaign_id or "",
        type="target_list.approved",
        actor_type="user",
        actor_id=user.id,
        campaign_id=approval.campaign_id,
        payload={"approval_id": approval.id, "jobs_resumed": resumed},
        clock=clock,
    )


register_approval_effect("target_list", _on_decided)
