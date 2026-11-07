from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import Alert, User
from paralax.services import ops
from paralax.web.auth import require_user
from paralax.web.deps import get_db
from paralax.web.render import flash, redirect, render

router = APIRouter()


@router.get("/alerts")
async def alerts_page(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):  # noqa: B008
    resolved = db.scalars(
        select(Alert).where(Alert.resolved_at.is_not(None)).order_by(Alert.resolved_at.desc()).limit(20)
    ).all()
    return render(
        request,
        db,
        "alerts.html",
        {"alerts": ops.safe_open_alerts(db, min_severity="info"), "resolved": resolved},
    )


async def _act(request: Request, db: Session, action) -> object:  # type: ignore[no-untyped-def]
    try:
        action()
        db.commit()
    except ImportError:
        db.rollback()
        flash(request, "Alerts service is not available yet.", "error")
    except (LookupError, ValueError) as exc:
        db.rollback()
        flash(request, str(exc) or "Alert not found.", "error")
    return redirect("/alerts")


@router.post("/alerts/{alert_id}/ack")
async def alert_ack(
    alert_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    clock = request.app.state.clock
    return await _act(request, db, lambda: ops.acknowledge_alert(db, alert_id, user=user, clock=clock))


@router.post("/alerts/{alert_id}/resolve")
async def alert_resolve(
    alert_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    clock = request.app.state.clock
    return await _act(request, db, lambda: ops.resolve_alert(db, alert_id, clock=clock))
