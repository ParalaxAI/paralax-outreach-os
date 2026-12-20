"""Connected, owned agency strategy and campaign workspace. No GET performs research or sends."""

# FastAPI follows the project's dependency-injection convention.
# ruff: noqa: B008
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.ids import new_id
from paralax.db.models import Job, ProjectProfileVersion, WorkflowOperation
from paralax.domain.countries import all_countries
from paralax.services import campaign_workspace as workspace
from paralax.services import market_strategy as strategy
from paralax.services.workflow_addons import latest_profile, owned_operation, owned_project
from paralax.services.workspace_drafts import draft_hash, edit_draft
from paralax.web.auth import require_admin, require_user
from paralax.web.deps import get_db
from paralax.web.render import flash, redirect, render

router = APIRouter()


def project_row(db, project_id, user):
    try:
        return owned_project(db, project_id, user)
    except LookupError as exc:
        raise HTTPException(404, "Agency workspace not found.") from exc


@router.get("/agency/new")
def agency_setup(request: Request, db: Session = Depends(get_db), user=Depends(require_user)):
    return render(request, db, "agency_setup.html", {"request_key": new_id()})


@router.post("/agency/new")
async def agency_save(request: Request, db: Session = Depends(get_db), user=Depends(require_user)):
    form = await request.form()
    try:
        project = strategy.create_agency(
            db,
            user=user,
            name=str(form.get("name") or ""),
            offer=str(form.get("offer") or ""),
            description=str(form.get("description") or ""),
            request_key=str(form.get("request_key") or ""),
            clock=request.app.state.clock,
        )
        db.commit()
        return redirect(f"/projects/{project.id}/strategy")
    except ValueError as exc:
        db.rollback()
        flash(request, str(exc), "error")
        return redirect("/agency/new")


@router.get("/projects/{project_id}/strategy")
def strategy_page(
    project_id: str,
    request: Request,
    operation_id: str = "",
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    project = project_row(db, project_id, user)
    operations = list(
        db.scalars(
            select(WorkflowOperation)
            .where(WorkflowOperation.project_id == project.id, WorkflowOperation.kind == "strategy")
            .order_by(WorkflowOperation.created_at.desc())
            .limit(20)
        )
    )
    row = None
    if operation_id:
        try:
            row = owned_operation(db, operation_id, user)
        except LookupError as exc:
            raise HTTPException(404, "Strategy not found.") from exc
        if row.kind != "strategy" or row.project_id != project.id:
            raise HTTPException(404, "Strategy not found.")
    elif operations:
        row = operations[0]
    source_profile = (
        db.get(ProjectProfileVersion, row.payload.get("profile_id"))
        if row and row.payload.get("profile_id")
        else None
    )
    profile = latest_profile(db, project.id)
    stale_strategy = bool(
        row and (source_profile is None or profile is None or source_profile.id != profile.id)
    )
    return render(
        request,
        db,
        "market_strategy.html",
        {
            "project": project,
            "profile": profile,
            "source_profile": source_profile,
            "stale_strategy": stale_strategy,
            "strategy_job": db.scalar(select(Job).where(Job.idempotency_key == f"strategy:{row.id}"))
            if row
            else None,
            "operation": row,
            "operations": operations,
            "request_key": new_id(),
            "countries": all_countries(),
            "choice_keys": {i: new_id() for i in range(10)},
        },
    )


@router.post("/projects/{project_id}/strategy")
async def strategy_start(
    project_id: str, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)
):
    project_row(db, project_id, user)
    form = await request.form()
    try:
        row = strategy.request_strategy(
            db,
            project_id=project_id,
            user=user,
            values={
                **dict(form),
                "countries": form.getlist("countries"),
                "use_index": form.get("use_index") == "yes",
            },
            request_key=str(form.get("request_key") or ""),
            clock=request.app.state.clock,
        )
        db.commit()
        return redirect(f"/projects/{project_id}/strategy?operation_id={row.id}")
    except ValueError as exc:
        db.rollback()
        flash(request, str(exc), "error")
        return redirect(f"/projects/{project_id}/strategy")


@router.get("/projects/{project_id}/strategy/{operation_id}/status")
def strategy_status(
    project_id: str, operation_id: str, db: Session = Depends(get_db), user=Depends(require_user)
):
    project_row(db, project_id, user)
    try:
        row = owned_operation(db, operation_id, user)
    except LookupError as exc:
        raise HTTPException(404, "Strategy not found.") from exc
    if row.project_id != project_id or row.kind != "strategy":
        raise HTTPException(404, "Strategy not found.")
    job = db.scalar(select(Job).where(Job.idempotency_key == f"strategy:{row.id}"))
    return JSONResponse({"status": row.status, "job_status": job.status if job else "missing"})


@router.post("/projects/{project_id}/strategy/{operation_id}")
async def strategy_review(
    project_id: str,
    operation_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user=Depends(require_admin),
):
    project_row(db, project_id, user)
    try:
        row = owned_operation(db, operation_id, user, lock=True)
    except LookupError as exc:
        raise HTTPException(404, "Strategy not found.") from exc
    if row.project_id != project_id or row.kind != "strategy":
        raise HTTPException(404, "Strategy not found.")
    form = await request.form()
    back = f"/projects/{project_id}/strategy?operation_id={row.id}"
    try:
        revision = int(str(form.get("revision") or "0"))
        action = form.get("action")
        if action == "choose":
            creation = strategy.choose_opportunity(
                db,
                row,
                user=user,
                index=int(str(form.get("index"))),
                revision=revision,
                request_key=str(form.get("request_key") or ""),
                clock=request.app.state.clock,
                buyer_role=str(form.get("buyer_role") or "").strip() or None,
            )
            db.commit()
            return redirect(f"/creator/{creation.id}")
        if action == "add":
            strategy.save_manual_card(db, row, user=user, values=dict(form), revision=revision)
        elif action == "review":
            if row.status != "ready" or row.revision != revision:
                raise ValueError("Reload the current strategy before reviewing it.")
            positioning = str(form.get("positioning") or "").strip()
            terms = [v.strip() for v in str(form.get("search_terms") or "").splitlines() if v.strip()]
            if not 1 <= len(positioning) <= 2000 or len(terms) > 8 or any(len(v) > 160 for v in terms):
                raise ValueError("Review the positioning and search-phrase lengths.")
            confirmed = set(form.getlist("confirmed"))
            competitors = [
                {**item, "confirmed": str(i) in confirmed}
                for i, item in enumerate(row.result.get("competitors", []))
            ]
            row.result = {
                **row.result,
                "positioning": positioning,
                "search_terms": terms,
                "competitors": competitors,
                "owner_reviewed": True,
            }
            row.revision += 1
        else:
            raise ValueError("Choose a review action.")
        db.commit()
    except (ValueError, TypeError) as exc:
        db.rollback()
        flash(request, str(exc), "error")
    return redirect(back)


@router.get("/campaigns/{campaign_id}/workspace")
def campaign_page(
    campaign_id: str,
    request: Request,
    tab: str = "companies",
    company_id: str | None = None,
    lead_id: str | None = None,
    message_id: str | None = None,
    q: str = "",
    page: int = 1,
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    try:
        campaign = workspace.owned_campaign(db, campaign_id, user)
        data = workspace.view(
            db,
            campaign,
            tab=tab,
            company_id=company_id,
            lead_id=lead_id,
            message_id=message_id,
            q=q,
            page=page,
        )
    except LookupError as exc:
        raise HTTPException(404, "Campaign item not found.") from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if data["selected"]:
        data["base_hash"] = draft_hash(data["selected"][0])
    data["request_key"] = new_id()
    return render(request, db, "campaign_workspace.html", data)


@router.post("/campaigns/{campaign_id}/workspace/messages/{message_id}")
async def draft_save(
    campaign_id: str,
    message_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user=Depends(require_admin),
):
    form = await request.form()
    back = f"/campaigns/{campaign_id}/workspace?tab=messages&message_id={message_id}"
    try:
        edit_draft(
            db,
            campaign_id=campaign_id,
            message_id=message_id,
            user=user,
            subject=str(form.get("subject") or ""),
            body=str(form.get("body") or ""),
            base_hash=str(form.get("base_hash") or ""),
            request_key=str(form.get("request_key") or ""),
            clock=request.app.state.clock,
        )
        db.commit()
        flash(
            request, "Draft saved. A fresh sample approval includes every workspace-edited message.", "info"
        )
    except LookupError as exc:
        db.rollback()
        raise HTTPException(404, "Draft not found.") from exc
    except ValueError as exc:
        db.rollback()
        flash(request, str(exc), "error")
    return redirect(back)
