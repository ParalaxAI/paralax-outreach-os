from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from paralax.db.models import User
from paralax.services import ops
from paralax.services.campaigns import pending_approval_counts
from paralax.web.auth import require_admin, require_user
from paralax.web.deps import get_db
from paralax.web.render import flash, redirect, render

router = APIRouter()


@router.get("/")
async def home(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):  # noqa: B008
    counts = pending_approval_counts(db)
    return render(
        request,
        db,
        "home.html",
        {
            "alerts": ops.safe_open_alerts(db, min_severity="info"),
            "approval_counts": counts,
            "pending_total": sum(counts.values()),
            "kill_switches": ops.kill_switches(db),
        },
    )


@router.post("/kill-switch/global")
async def global_kill_switch(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    form = await request.form()
    action = str(form.get("action", ""))
    reason = str(form.get("reason", ""))[:500]
    if action not in ("engage", "release"):
        flash(request, "Unknown kill switch action.", "error")
        return redirect("/")
    ops.set_global_kill_switch(
        db, engaged=action == "engage", user=user, reason=reason, clock=request.app.state.clock
    )
    db.commit()
    flash(
        request,
        "Global kill switch ENGAGED: all sending is stopped."
        if action == "engage"
        else "Global kill switch released.",
        "warning" if action == "engage" else "info",
    )
    return redirect("/")
