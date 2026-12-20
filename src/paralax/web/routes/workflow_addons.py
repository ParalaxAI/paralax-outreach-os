"""Owned UI for the six additions; paid work requires explicit admin confirmation."""

import csv
import io
import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.ids import new_id
from paralax.db.models import Campaign, ImportRowAudit, ProspectExclusion, User, WorkflowOperation
from paralax.services import workflow_addons as service
from paralax.services.prospect_exclusions import add_exclusion
from paralax.services.workflow_imports import parse_csv
from paralax.web.auth import require_admin, require_user
from paralax.web.deps import get_db
from paralax.web.render import flash, redirect, render

# Same dependency convention as the existing FastAPI routes.
# ruff: noqa: B008
router = APIRouter()


def project(db, project_id, user):
    try:
        return service.owned_project(db, project_id, user)
    except LookupError as exc:
        raise HTTPException(404, "Business not found.") from exc


def operation(db, operation_id, user, *, lock=False):
    try:
        return service.owned_operation(db, operation_id, user, lock=lock)
    except LookupError as exc:
        raise HTTPException(404, "Operation not found.") from exc


@router.get("/projects/{project_id}/addons")
def workspace(
    project_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)
):
    row = project(db, project_id, user)
    campaigns = list(db.scalars(select(Campaign).where(Campaign.project_id == project_id)))
    return render(
        request,
        db,
        "workflow_addons.html",
        {
            "project": row,
            "campaigns": campaigns,
            "request_key": new_id(),
            "profile": service.latest_profile(db, project_id),
            "operations": list(
                db.scalars(
                    select(WorkflowOperation)
                    .where(WorkflowOperation.project_id == project_id)
                    .order_by(WorkflowOperation.created_at.desc())
                    .limit(40)
                )
            ),
            "exclusions": list(
                db.scalars(
                    select(ProspectExclusion)
                    .where(ProspectExclusion.project_id == project_id)
                    .order_by(ProspectExclusion.created_at.desc())
                    .limit(100)
                )
            ),
        },
    )


@router.post("/projects/{project_id}/operations")
async def create_operation(
    project_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)
):
    project(db, project_id, user)
    form = await request.form()
    kind, campaign_id = str(form.get("kind") or ""), str(form.get("campaign_id") or "") or None
    try:
        payload = {}
        if kind == "filters":
            query = str(form.get("query") or "").strip()
            if not 1 <= len(query) <= 2000:
                raise ValueError("Describe a search in at most 2,000 characters.")
            payload = {"query": query}
        elif kind == "import":
            value = str(form.get("csv") or "")
            upload = form.get("file")
            if upload and hasattr(upload, "read"):
                value = (await upload.read(1_000_001)).decode("utf-8-sig")
            parse_csv(value)
            payload = {"csv": value}
            if not campaign_id:
                raise ValueError("Select a destination campaign.")
        elif kind == "enrich":
            payload = {
                "filter_operation_id": str(form.get("filter_operation_id") or ""),
                "max_contacts": int(str(form.get("max_contacts") or "0")),
                "scan_limit": int(str(form.get("scan_limit") or "0")),
                "preset": str(form.get("preset") or "basic"),
                "confirm_paid": form.get("confirm_lookup") == "yes",
            }
        row = service.queue_operation(
            db,
            project_id=project_id,
            campaign_id=campaign_id,
            user=user,
            kind=kind,
            payload=payload,
            request_key=str(form.get("request_key") or request.headers.get("Idempotency-Key") or ""),
            clock=request.app.state.clock,
        )
        db.commit()
        return redirect(f"/workflow-operations/{row.id}")
    except (ValueError, UnicodeDecodeError) as exc:
        db.rollback()
        flash(request, str(exc), "error")
        return redirect(f"/projects/{project_id}/addons")


@router.get("/workflow-operations/{operation_id}")
def detail(
    operation_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)
):
    row = operation(db, operation_id, user)
    return render(
        request,
        db,
        "workflow_operation.html",
        {
            "operation": row,
            "project": project(db, row.project_id, user),
            "request_key": new_id(),
            "profile": service.latest_profile(db, row.project_id),
            "filters_json": json.dumps(
                row.result.get("filters")
                or {"company_filters": {"geo_include": ["AE"]}, "people_filters": {}},
                indent=2,
            ),
            "audits": list(
                db.scalars(
                    select(ImportRowAudit)
                    .where(ImportRowAudit.operation_id == row.id)
                    .order_by(ImportRowAudit.row_index)
                )
            ),
        },
    )


@router.get("/workflow-operations/{operation_id}/status")
def status(operation_id: str, db: Session = Depends(get_db), user: User = Depends(require_user)):
    row = operation(db, operation_id, user)
    return JSONResponse(
        {
            "id": row.id,
            "kind": row.kind,
            "status": row.status,
            "revision": row.revision,
            "error": row.error,
            "result": row.result,
        }
    )


@router.post("/workflow-operations/{operation_id}/review")
async def review(
    operation_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)
):
    row = operation(db, operation_id, user, lock=True)
    form = await request.form()
    try:
        revision = int(str(form.get("revision") or "0"))
        if row.kind == "refresh":
            service.accept_refresh(
                db,
                row,
                user=user,
                revision=revision,
                fields=form.getlist("fields"),
                edits={k: str(form.get(k) or "") for k in ("name", "description", "offer", "geography")},
                clock=request.app.state.clock,
            )
        else:
            filters = json.loads(str(form.get("filters") or "{}"))
            if form.get("edit_basic") == "yes" and isinstance(filters, dict):
                companies = dict(filters.get("company_filters") or {})
                people = dict(filters.get("people_filters") or {})
                companies.update(
                    definition=str(form.get("definition") or "").strip(),
                    definition_exclude=str(form.get("definition_exclude") or "").strip(),
                    geo_include=[
                        v.strip().upper() for v in str(form.get("countries") or "").split(",") if v.strip()
                    ],
                )
                people.update(
                    job_titles=[v.strip() for v in str(form.get("job_titles") or "").split(",") if v.strip()],
                    job_titles_exclude=str(form.get("job_titles_exclude") or "").strip(),
                )
                filters = {"company_filters": companies, "people_filters": people}
            service.approve_filters(db, row, user=user, revision=revision, filters=filters)
        db.commit()
        flash(request, "Reviewed changes saved. No campaign was activated.", "info")
    except ValueError as exc:
        db.rollback()
        flash(request, str(exc), "error")
    return redirect(f"/workflow-operations/{operation_id}")


@router.post("/workflow-operations/{operation_id}/control")
async def control(
    operation_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)
):
    row = operation(db, operation_id, user, lock=True)
    form = await request.form()
    action = str(form.get("action") or "")
    if action == "cancel" and row.status not in ("completed", "approved"):
        row.status, row.revision = "cancelled", row.revision + 1
    elif action == "poll" and row.kind == "enrich" and row.result.get("pending"):
        row.status, row.error, row.revision = "polling", "", row.revision + 1
        row.result = {**row.result, "read_retries": 0}
        service.schedule(db, row, request.app.state.clock)
    else:
        flash(request, "Only known provider task references can be polled again.", "error")
    db.commit()
    return redirect(f"/workflow-operations/{operation_id}")


@router.get("/workflow-operations/{operation_id}/rows.csv")
def download_rows(operation_id: str, db: Session = Depends(get_db), user: User = Depends(require_user)):
    row = operation(db, operation_id, user)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["row_index", "client_ref", "outcome", "reason", "person_id"])
    for audit in db.scalars(
        select(ImportRowAudit).where(ImportRowAudit.operation_id == row.id).order_by(ImportRowAudit.row_index)
    ):
        # Spreadsheet formula injection protection; stored client_ref remains the user's exact reference.
        ref = audit.client_ref
        if ref.lstrip().startswith(("=", "+", "-", "@")):
            ref = "'" + ref
        writer.writerow([audit.row_index, ref, audit.outcome, audit.reason, audit.person_id or ""])
    return Response(
        output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="import-outcomes.csv"'},
    )


@router.post("/projects/{project_id}/exclusions")
async def exclusions(
    project_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)
):
    project(db, project_id, user)
    form = await request.form()
    try:
        exclusion_id = str(form.get("exclusion_id") or "")
        if exclusion_id:
            row = db.get(ProspectExclusion, exclusion_id)
            if row is None or row.project_id != project_id:
                raise HTTPException(404, "Exclusion not found.")
            row.active = False
        else:
            add_exclusion(
                db,
                project_id,
                kind=str(form.get("kind") or ""),
                value=str(form.get("value") or ""),
                label=str(form.get("label") or "Lookup exclusion"),
            )
        db.commit()
    except ValueError as exc:
        db.rollback()
        flash(request, str(exc), "error")
    return redirect(f"/projects/{project_id}/addons")


@router.post("/projects/{project_id}/retarget")
async def retarget(
    project_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)
):
    project(db, project_id, user)
    form = await request.form()
    try:
        campaign = db.get(Campaign, str(form.get("campaign_id") or ""))
        if campaign is None or campaign.project_id != project_id:
            raise ValueError("Choose a campaign in this business.")
        edits = json.loads(str(form.get("edits") or "{}"))
        if isinstance(edits, dict):
            for field in ("name", "offer", "problem", "geography", "buyer_role", "inclusion", "exclusion"):
                value = str(form.get(field) or "").strip()
                if value:
                    edits[field] = (
                        [line.strip() for line in value.splitlines() if line.strip()]
                        if field in ("inclusion", "exclusion")
                        else value
                    )
        replacement = service.retarget(
            db,
            campaign,
            user=user,
            edits=edits,
            request_key=str(form.get("request_key") or request.headers.get("Idempotency-Key") or ""),
            clock=request.app.state.clock,
        )
        db.commit()
        return redirect(f"/campaigns/{replacement.id}")
    except ValueError as exc:
        db.rollback()
        flash(request, str(exc), "error")
        return redirect(f"/projects/{project_id}/addons")


@router.post("/workflow-operations/{operation_id}/import-candidates")
async def import_candidates(
    operation_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)
):
    row = operation(db, operation_id, user, lock=True)
    if row.result.get("provider") == "explee":
        raise HTTPException(409, "Retired provider results are audit history, not new campaign inputs.")
    if row.kind != "enrich" or row.status != "completed" or row.result.get("privacy_archived"):
        raise HTTPException(409, "Only completed, retained enrichment results can be imported.")
    form = await request.form()
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=["first_name", "last_name", "company_domain", "email"])
    writer.writeheader()
    for contact in row.result.get("contacts", []):
        writer.writerow({k: contact[k] for k in writer.fieldnames})
    try:
        value = output.getvalue()
        parse_csv(value)
        imported = service.queue_operation(
            db,
            project_id=row.project_id,
            campaign_id=row.campaign_id,
            user=user,
            kind="import",
            payload={"csv": value, "source_operation_id": row.id},
            request_key=str(form.get("request_key") or request.headers.get("Idempotency-Key") or ""),
            clock=request.app.state.clock,
        )
        db.commit()
        return redirect(f"/workflow-operations/{imported.id}")
    except ValueError as exc:
        db.rollback()
        flash(request, str(exc), "error")
        return redirect(f"/workflow-operations/{operation_id}")
