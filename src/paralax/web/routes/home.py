from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import Campaign, HumanTask, Lead, Person, User
from paralax.db.models.campaigns import listed_campaigns
from paralax.services import office, ops
from paralax.services.campaign_progress import APPROVAL_LABELS, campaign_progress
from paralax.services.campaigns import pending_approval_counts
from paralax.web import chat_views
from paralax.web.auth import require_admin, require_user
from paralax.web.deps import get_db
from paralax.web.render import flash, redirect, render

router = APIRouter()


@router.get("/")
async def home(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):  # noqa: B008
    counts = pending_approval_counts(db)
    approvals = [
        (APPROVAL_LABELS.get(kind, kind), f"/approvals?kind={kind}", n) for kind, n in sorted(counts.items())
    ]
    takeovers = []
    for task in db.scalars(
        select(HumanTask).where(HumanTask.status == "open").order_by(HumanTask.created_at)
    ):
        lead = db.get(Lead, task.lead_id) if task.lead_id else None
        person = db.get(Person, lead.person_id) if lead else None
        from paralax.web.inbox import task_reasons

        plain = task_reasons(task)
        takeovers.append(
            {
                "who": (person.full_name if person and person.full_name else "A contact"),
                # plain words only: the raw task text can contain ids (it stays on the conversation page)
                "why": "; ".join(plain) if plain else "Needs a person to reply",
                "href": f"/inbox/{lead.id}" if lead else "/inbox",
                "at": task.created_at,
            }
        )
    campaigns = db.scalars(listed_campaigns().order_by(Campaign.created_at.desc())).all()
    settings = request.app.state.settings
    health = ops.heartbeats(
        db, stale_after_seconds=settings.heartbeat_stale_seconds, clock=request.app.state.clock
    )
    now = request.app.state.clock.now()
    agent = request.query_params.get("agent", "")
    campaign = request.query_params.get("campaign", "") or chat_views.default_campaign_id(db)
    tab = request.query_params.get("tab", "overview")
    panel = office.agent_dashboard(db, agent, now, tab=tab) if agent else None
    if panel is not None and panel["tab"] == "chat":
        _add_chat(db, panel, campaign, now, about=request.query_params.get("chat_company", ""))
    if panel is not None and panel["tab"] == "trail":
        q = request.query_params
        _add_trail(db, panel, q.get("campaign", ""), q.get("q", ""), q.get("page", "1"))
    return render(
        request,
        db,
        "home.html",
        {
            "office": office.office_state(db, now),
            "panel": panel,
            "team_chat": chat_views.chat_box(db, "", campaign or None, now),
            "feed": chat_views.activity_view(db),
            "alerts": ops.safe_open_alerts(db, min_severity="warning"),
            "approvals": approvals,
            "pending_total": sum(counts.values()),
            "takeovers": takeovers,
            "campaign_rows": [(c, campaign_progress(db, c)) for c in campaigns],
            "kill_switches": ops.kill_switches(db),
            "system_health": health,
        },
    )


@router.get("/office/state.json")
async def office_state(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):  # noqa: B008
    """Every desk's status for the 3D office (polled every few seconds while the page is visible)."""
    state = office.office_state(db, request.app.state.clock.now())
    return JSONResponse(state, headers={"Cache-Control": "no-store"})


@router.get("/office/agent/{name}")
async def office_agent_panel(
    name: str,
    request: Request,
    tab: str = "overview",
    campaign: str = "",
    q: str = "",
    page: str = "1",
    chat_company: str = "",
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    """One employee's dashboard as an HTML fragment for the half-page panel
    (tab: chat | overview | trail | technical)."""
    now = request.app.state.clock.now()
    panel = office.agent_dashboard(db, name, now, tab=tab)
    if panel is None:
        raise HTTPException(status_code=404, detail="No such employee.")
    if panel["tab"] == "chat":
        _add_chat(db, panel, campaign or chat_views.default_campaign_id(db), now, about=chat_company)
    if panel["tab"] == "trail":
        _add_trail(db, panel, campaign, q, page)
    return render(request, db, "office_panel.html", {"panel": panel, "fragment": True})


def _add_trail(db: Session, panel: dict, campaign_id: str, query: str, page: str) -> None:
    """What the agent did and why, per company (agent trail), with its live lines on top."""
    from paralax.services import trail_view

    cid = campaign_id or trail_view.default_campaign(db, panel["name"])
    try:
        page_no = max(1, int(page or 1))
    except ValueError:
        page_no = 1
    panel["trail"] = trail_view.agent_trail(
        db, panel["name"], campaign_id=cid, query=query[:100], page=page_no
    )
    panel["trail"]["campaigns"] = trail_view.campaigns_for(db, panel["name"])
    panel["live"] = chat_views.activity_view(db, agent=panel["name"], campaign_id=cid, limit=5)


def _add_chat(db: Session, panel: dict, campaign_id: str, now, about: str = "") -> None:  # noqa: ANN001
    """The agent's chat and its own live lines, for the panel's Chat tab. ``about``: a company id from "Tell
    <agent> something about this" (agent trail); the message box says which company it is about."""
    panel["chat"] = chat_views.chat_box(db, panel["name"], campaign_id or None, now)
    if about:
        from paralax.db.models import Company

        co = db.get(Company, about)
        if co is not None:
            panel["chat"]["about"] = {"id": co.id, "name": co.name}
    panel["live"] = chat_views.activity_view(db, agent=panel["name"], campaign_id=campaign_id, limit=12)


@router.post("/go-live")
async def go_live(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    form = await request.form()
    action = str(form.get("action", ""))
    if action == "release":
        if str(form.get("confirm", "")).strip().upper() != "GO LIVE":
            flash(request, "Not live: type GO LIVE to confirm.", "error")
            return redirect("/#go-live")
        ops.set_go_live_hold(db, held=False, user=user, reason="owner go-live", clock=request.app.state.clock)
        db.commit()
        flash(request, "Live: approved messages now go to real companies.", "warning")
    elif action == "hold":
        ops.set_go_live_hold(
            db, held=True, user=user, reason="back to testing", clock=request.app.state.clock
        )
        db.commit()
        flash(request, "Held: nothing reaches a real company until you go live again.", "info")
    else:
        flash(request, "Unknown action.", "error")
    return redirect("/#go-live")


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
