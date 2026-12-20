"""Generation-first campaign entry. Existing manual and approval routes stay available."""

from __future__ import annotations

# FastAPI dependency injection follows the repository's route convention.
# ruff: noqa: B008
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.ids import new_id
from paralax.db.models import Campaign, ClientProject, CreationSession, Job, ProjectProfileVersion, User
from paralax.domain.countries import all_countries
from paralax.services import campaign_creator as creator
from paralax.web.auth import require_user
from paralax.web.deps import get_db
from paralax.web.render import flash, redirect, render

router = APIRouter()


def _row(db, creation_id, user, *, lock=False):
    try:
        return creator.owned_creation(db, creation_id, user, lock=lock)
    except LookupError as exc:
        raise HTTPException(404, "Draft not found.") from exc


@router.get("/campaigns/new")
async def new(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):  # noqa: B008
    projects = list(
        db.scalars(
            select(ClientProject).where(
                ClientProject.owner_user_id == user.id,
                ClientProject.status == "active",
            )
        )
    )
    drafts = list(
        db.scalars(
            select(CreationSession)
            .where(
                CreationSession.owner_user_id == user.id,
                CreationSession.status != "submitted",
                CreationSession.status != "cancelled",
            )
            .order_by(CreationSession.created_at.desc())
            .limit(12)
        )
    )
    profiles = {}
    for project in projects:
        profile = db.scalar(
            select(ProjectProfileVersion)
            .where(
                ProjectProfileVersion.project_id == project.id,
                ProjectProfileVersion.approved_at.is_not(None),
            )
            .order_by(ProjectProfileVersion.version.desc())
        )
        if profile:
            profiles[project.id] = profile.content
    requested_project = request.query_params.get("project_id")
    selected_project = requested_project if requested_project in profiles else next(iter(profiles), "")
    return render(
        request,
        db,
        "creator_start.html",
        {
            "projects": [p for p in projects if p.id in profiles],
            "profiles": profiles,
            "selected_project": selected_project,
            "countries": all_countries(),
            "drafts": drafts,
            "request_key": new_id(),
        },
    )


@router.get("/creator/suggestions")
async def suggestions(
    request: Request,
    q: str = "",
    db: Session = Depends(get_db),
    user: User = Depends(require_user),  # noqa: B008
):
    return JSONResponse({"items": creator.autocomplete(db, q)})


@router.post("/creator")
async def start(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):  # noqa: B008
    submitted_form = await request.form()
    form = dict(submitted_form)
    if form.get("mode") == "agency":
        form["countries"] = submitted_form.getlist("countries")
    try:
        row = creator.start_creation(db, user=user, inputs=form, clock=request.app.state.clock)
        db.commit()
    except ValueError as exc:
        db.rollback()
        flash(request, str(exc), "error")
        return redirect("/campaigns/new")
    return redirect(f"/creator/{row.id}")


@router.get("/creator/{creation_id}")
async def review(
    creation_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),  # noqa: B008
):
    row = _row(db, creation_id, user)
    job = db.scalar(select(Job).where(Job.idempotency_key == f"creator.prepare:{row.id}:1"))
    return render(
        request,
        db,
        "creator_review.html",
        {
            "creation": row,
            "draft": row.draft,
            "job": job,
            "today": request.app.state.clock.now().date().isoformat(),
        },
    )


@router.get("/creator/{creation_id}/status")
async def status(
    creation_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),  # noqa: B008
):
    row = _row(db, creation_id, user)
    job = db.scalar(select(Job).where(Job.idempotency_key == f"creator.prepare:{row.id}:1"))
    return JSONResponse({"status": row.status, "job_status": job.status if job else "missing"})


@router.post("/creator/{creation_id}/save")
async def save(
    creation_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),  # noqa: B008
):
    row = _row(db, creation_id, user, lock=True)
    form = await request.form()
    try:
        segments = []
        for i, old in enumerate(row.draft.get("segments", [])):
            segments.append(
                {
                    **old,
                    **{
                        key: [
                            line.strip()[:300]
                            for line in str(form.get(f"{key}_{i}") or "").splitlines()
                            if line.strip()
                        ][:20]
                        for key in ("inclusion", "exclusion")
                    },
                    **{
                        key: str(form.get(f"{key}_{i}") or "")[:1000]
                        for key in ("name", "problem", "buyer_role", "rationale")
                    },
                }
            )
        action = str(form.get("action") or "")
        if action == "add":
            if len(segments) >= 5:
                raise ValueError("Keep at most five audience drafts.")
            segments.append(
                {
                    "name": "Custom audience",
                    "buyer_role": "",
                    "problem": "",
                    "rationale": "Owner-proposed audience; review before approval.",
                    "source_ids": ["owner_input"],
                    "inclusion": [],
                    "exclusion": [],
                }
            )
        elif action.startswith("remove:"):
            index = int(action.split(":", 1)[1])
            if len(segments) == 1 or not 0 <= index < len(segments):
                raise ValueError("Keep at least one audience draft.")
            segments.pop(index)
        creator.save_draft(
            db, row, revision=int(str(form.get("revision", "0"))), draft={**dict(form), "segments": segments}
        )
        db.commit()
        flash(request, "Draft saved. Review the goal and sending scope before submitting.", "info")
    except ValueError as exc:
        db.rollback()
        flash(request, str(exc), "error")
    return redirect(f"/creator/{creation_id}")


@router.post("/creator/{creation_id}/submit")
async def submit(
    creation_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),  # noqa: B008
):
    row = _row(db, creation_id, user, lock=True)
    form = await request.form()
    try:
        creator.submit_creation(
            db,
            row,
            user=user,
            revision=int(str(form.get("revision", "0"))),
            selected=[int(x) for x in form.getlist("segments")],
            **{
                key: str(form.get(key) or "")
                for key in (
                    "goal_number",
                    "goal_date",
                    "goal_metric",
                    "channel",
                    "budget",
                    "sender_name",
                )
            },
            clock=request.app.state.clock,
        )
        db.commit()
        return redirect(f"/projects/{row.project_id}")
    except ValueError as exc:
        db.rollback()
        flash(request, str(exc), "error")
        return redirect(f"/creator/{creation_id}")


@router.post("/creator/{creation_id}/cancel")
async def cancel(
    creation_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),  # noqa: B008
):
    row = _row(db, creation_id, user, lock=True)
    if row.status != "submitted":
        row.status = "cancelled"
        for job in db.scalars(select(Job).where(Job.idempotency_key == f"creator.prepare:{row.id}:1")):
            if job.status in ("queued", "waiting"):
                job.status = "cancelled"
    db.commit()
    return redirect("/campaigns/new")


@router.get("/projects/{project_id}")
async def project(
    project_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),  # noqa: B008
):
    from paralax.services.workflow_results import campaign_outcomes, workflow_stages

    row = db.get(ClientProject, project_id)
    if row is None or (row.owner_user_id != user.id and user.role != "admin"):
        raise HTTPException(404, "Business not found.")
    campaigns = list(db.scalars(select(Campaign).where(Campaign.project_id == project_id)))
    return render(
        request,
        db,
        "project_workspace.html",
        {
            "project": row,
            "campaigns": campaigns,
            "profiles": {c.id: db.get(ProjectProfileVersion, c.profile_id) for c in campaigns},
            "outcomes": {c.id: campaign_outcomes(db, c.id, clock=request.app.state.clock) for c in campaigns},
            "stages": {c.id: workflow_stages(db, c) for c in campaigns},
        },
    )
