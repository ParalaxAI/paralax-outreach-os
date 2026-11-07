"""Do-not-contact list. Any signed-in member can add. There is deliberately NO remove route."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from paralax.db.models import User
from paralax.services import ops
from paralax.web.auth import require_user
from paralax.web.deps import get_db
from paralax.web.render import flash, redirect, render

router = APIRouter()


@router.get("/suppression")
async def suppression_page(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    return render(
        request,
        db,
        "suppression.html",
        {"items": ops.recent_suppressions(db), "types": ops.SUPPRESSION_TYPES},
    )


@router.post("/suppression")
async def suppression_add(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    form = await request.form()
    try:
        ops.add_suppression(
            db,
            type=str(form.get("type", "")),
            value=str(form.get("value", ""))[:300],
            reason=str(form.get("reason", "")),
            user=user,
            clock=request.app.state.clock,
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        flash(request, str(exc), "error")
        return redirect("/suppression")
    except IntegrityError:
        db.rollback()
        flash(request, "That value is already suppressed.", "info")
        return redirect("/suppression")
    except ImportError:
        db.rollback()
        flash(request, "Suppression service is not available yet; nothing was added.", "error")
        return redirect("/suppression")
    flash(request, "Added to the do-not-contact list. It applies on every channel.", "info")
    return redirect("/suppression")
