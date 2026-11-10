from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import Approval, Brief, Campaign, User
from paralax.services.campaigns import (
    APPROVAL_KINDS,
    ApprovalError,
    ApprovalNotFound,
    StaleApproval,
    decide_approval,
    pending_approval_counts,
    pending_approvals,
)
from paralax.web.approval_views import build_view
from paralax.web.auth import require_user
from paralax.web.deps import get_db
from paralax.web.render import flash, redirect, render

router = APIRouter()

KIND_LABELS = {
    "brief": "Brief",
    "target_list": "Target list",
    "message_sample": "Message samples",
    "decision": "Agent decisions",
    "escalation": "Escalations",
    "research_plan": "Research plans",
    "enquiry_script": "Enquiry scripts",
}
DECISION_LABELS = {
    "approved": "approved",
    "rejected": "rejected",
    "changes_requested": "sent back for changes",
}


@router.get("/approvals")
async def approvals_page(
    request: Request,
    kind: str = "brief",
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    if kind not in APPROVAL_KINDS:
        kind = "brief"
    items = []
    clock = request.app.state.clock
    for approval in pending_approvals(db, kind):
        campaign = db.get(Campaign, approval.campaign_id) if approval.campaign_id else None
        brief = db.get(Brief, approval.subject_id) if approval.subject_type == "brief" else None
        view = build_view(db, approval, clock=clock)  # read only: a GET writes nothing
        items.append({"approval": approval, "campaign": campaign, "brief": brief, "view": view})
    recent = db.scalars(
        select(Approval)
        .where(Approval.kind == kind, Approval.status != "pending")
        .order_by(Approval.decided_at.desc())
        .limit(10)
    ).all()
    return render(
        request,
        db,
        "approvals.html",
        {
            "kind": kind,
            "kinds": APPROVAL_KINDS,
            "kind_labels": KIND_LABELS,
            "counts": pending_approval_counts(db),
            "items": items,
            "recent": recent,
        },
    )


@router.post("/approvals/{approval_id}")
async def approvals_decide(
    approval_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    form = await request.form()
    decision = str(form.get("decision", ""))
    notes = str(form.get("notes", ""))[:5000]
    approval = db.get(Approval, approval_id)
    back = f"/approvals?kind={approval.kind}" if approval else "/approvals"
    try:
        decide_approval(
            db, approval_id, user=user, decision=decision, notes=notes, clock=request.app.state.clock
        )
    except ApprovalNotFound as exc:
        db.rollback()
        flash(request, str(exc), "error")
        return redirect("/approvals")
    except StaleApproval as exc:
        db.rollback()
        flash(request, f"Not approved: {exc}", "error")
        return redirect(back)
    except ApprovalError as exc:
        db.rollback()
        flash(request, str(exc), "error")
        return redirect(back)
    except ImportError as exc:  # a collaborator module (queue, evidence) is not deployed yet
        db.rollback()
        flash(request, f"Not recorded: a required component is missing ({exc.name}).", "error")
        return redirect(back)
    db.commit()
    flash(request, f"{KIND_LABELS.get(approval.kind, approval.kind)} {DECISION_LABELS[decision]}.", "info")
    return redirect(back)
