"""Send-only LinkedIn campaigns (owner, 10 Dec 2026): the campaign page's upload, settings, Start / Pause /
Resume and attachment downloads. Logic: ``services.send_only``. Everyone signed in can see the page; only
admins change anything or download the files."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import CampaignCompany, Company, ContactPoint, Lead, Message, Person, User
from paralax.domain import send_only as so
from paralax.services import send_only as svc
from paralax.web.auth import require_admin, require_user
from paralax.web.deps import get_db
from paralax.web.render import flash, redirect, render

router = APIRouter()
PENDING_KEY = "send_only_upload_pending"  # Campaign.options: the previewed upload waiting for "Add"

STATUS_WORDS = {
    "draft": ("Waiting for Start", "muted"),
    "approved": ("To send", "muted"),
    "scheduled": ("Planned", "muted"),
    "sending": ("Sending", "muted"),
    "sent": ("Sent", "ok"),
    "delivered": ("Sent", "ok"),
}
OUTCOME_WORDS = {
    "skipped": ("Skipped", "muted"),
    "held": ("Held (company)", "warn"),
    "sent_before": ("Sent before (from the list)", "ok"),
}


def _campaign(db: Session, campaign_id: str):  # type: ignore[no-untyped-def]
    from paralax.db.models import Campaign

    c = db.get(Campaign, campaign_id)
    if c is None or not so.is_send_only(c):
        raise HTTPException(status_code=404, detail="Send-only campaign not found.")
    return c


def _blob_dir(request: Request) -> str:
    return str(getattr(request.app.state.settings, "blob_dir", "") or "var/blobs")


def _rows(db: Session, campaign_id: str, limit: int = 400) -> list[dict[str, Any]]:
    """The people in list order, with what happened to each."""
    q = (
        select(Message, Person, Company, ContactPoint)
        .join(Lead, Lead.id == Message.lead_id)
        .join(Person, Person.id == Lead.person_id)
        .join(CampaignCompany, CampaignCompany.id == Lead.campaign_company_id)
        .join(Company, Company.id == CampaignCompany.company_id)
        .outerjoin(ContactPoint, ContactPoint.id == Message.contact_point_id)
        .where(
            Lead.campaign_id == campaign_id,
            Message.channel == "linkedin",
            Message.direction == "out",
            Message.linkedin_kind == "connection_note",
        )
    )
    out = []
    for m, p, co, cp in db.execute(q):
        meta = (m.gate_results or {}).get(svc.MSG_KEY) or {}
        outcome = meta.get("outcome")
        if outcome in OUTCOME_WORDS:
            words, tone = OUTCOME_WORDS[outcome]
        elif m.status == "blocked":
            words, tone = "Stopped by a send check", "crit"
        else:
            words, tone = STATUS_WORDS.get(m.status, (m.status, "muted"))
        if cp is not None and cp.linkedin_connected_at is not None:
            words, tone = "Accepted", "ok"
        out.append(
            {
                "rank": meta.get("rank", 10**9),
                "name": p.full_name,
                "company": co.name,
                "url": p.profile_url,
                "note": m.body,
                "status": words,
                "tone": tone,
                "why": meta.get("why") or "",
                "sent_at": m.sent_at,
            }
        )
    out.sort(key=lambda r: (r["rank"] if isinstance(r["rank"], int | float) else 10**9, r["name"]))
    return out[:limit]


def page_ctx(db: Session, campaign, request: Request, **extra: Any) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    now: datetime = request.app.state.clock.now()
    g = svc.glance(db, campaign, now)
    pending = (campaign.options or {}).get(PENDING_KEY) or None
    return {
        "campaign": campaign,
        "g": g,
        "s": g.settings,
        "rows": _rows(db, campaign.id),
        "day_names": [(d, so.DAY_WORDS[d]) for d in so.DAY_NAMES],
        "per_day_warn": so.PER_DAY_WARN,
        "gap_floor": so.GAP_FLOOR_MINUTES,
        "settings_warnings": svc.settings_warnings(db, g.settings, now=now),
        "note_max_limit": so.NOTE_MAX_LIMIT,
        "pending": pending,
        "preview": None,
        # the form shows and saves the campaign's own settings, never the limits' overlay (``g.settings``)
        "settings_values": so.own_settings_of(campaign).as_dict(),
        "settings_errors": {},
        "upload_error": "",
        **extra,
    }


def render_page(request: Request, db: Session, campaign, status_code: int = 200, **extra: Any):  # type: ignore[no-untyped-def]
    return render(
        request,
        db,
        "campaign_send_only.html",
        page_ctx(db, campaign, request, **extra),
        status_code=status_code,
    )


def _preview_view(plan: svc.UploadPlan) -> dict[str, Any]:
    return {
        "summary": plan.summary(),
        "lists": plan.lists,
        "unrecognised": plan.unrecognised,
        "duplicates": plan.duplicates[:20],
        "already_in_campaign": plan.already_in_campaign[:20],
        "missing": plan.missing[:20],
        "unknown_status": plan.unknown_status[:20],
        "blocked": plan.blocked[:20],
        "failing": [
            {"where": r.where, "label": r.label, "note": r.note, "problems": r.problems}
            for r in plan.failing[:40]
        ],
        "sample": [
            {"label": r.label, "note": r.note, "template": r.from_template}
            for r in plan.rows
            if r.status == "send"
        ][:5],
        "attachments": [name for name, _ in plan.attachments],
        "ignored": plan.ignored[:20],
    }


@router.post("/campaigns/{campaign_id}/send-only/upload")
async def send_only_upload(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """Step 1 (preview): read and check the file, add nothing. Step 2 (add): add the previewed file."""
    from paralax.storage.blobs import BlobStore

    campaign = _campaign(db, campaign_id)
    form = await request.form()
    clock = request.app.state.clock
    store = BlobStore(_blob_dir(request))
    if form.get("action") == "add":
        pending = (campaign.options or {}).get(PENDING_KEY) or {}
        if not pending or form.get("pending") != pending.get("sha"):
            flash(request, "Preview the file again before adding it.", "error")
            return redirect(f"/campaigns/{campaign.id}")
        try:
            upload = svc.read_upload(pending["filename"], store.get(pending["key"]))
            plan = svc.plan_upload(db, campaign, upload, now=clock.now())
            res = svc.apply_upload(
                db,
                campaign,
                plan,
                source_name=pending["filename"],
                user_id=user.id,
                clock=clock,
                blob_dir=_blob_dir(request),
            )
        except (svc.SendOnlyError, OSError, ValueError) as exc:
            db.rollback()
            return render_page(request, db, campaign, status_code=422, upload_error=str(exc))
        opts = dict(campaign.options or {})
        opts.pop(PENDING_KEY, None)
        campaign.options = opts
        db.commit()
        words = f"Added {res.added} people ({res.to_send} to send"
        if res.already_sent:
            words += f", {res.already_sent} recorded as already sent"
        if res.skipped:
            words += f", {res.skipped} marked skipped"
        words += f") from {res.companies} new compan{'y' if res.companies == 1 else 'ies'}."
        if res.attachments:
            words += f" Kept {res.attachments} other file(s)."
        if plan.failing:
            words += f" {len(plan.failing)} row(s) with a failing note were NOT added: fix and re-upload."
        words += " Nobody was contacted." if not svc.is_started(campaign) else " They go at its pace."
        flash(request, words, "info")
        return redirect(f"/campaigns/{campaign.id}")

    upload_file = form.get("file")
    filename = str(getattr(upload_file, "filename", "") or "").strip()
    try:
        if not filename or not hasattr(upload_file, "read"):
            raise svc.SendOnlyError("choose a .csv, .xlsx or .zip file")
        body = await upload_file.read(svc.UPLOAD_MAX_BYTES + 1)  # type: ignore[union-attr]
        upload = svc.read_upload(filename, body)
        plan = svc.plan_upload(db, campaign, upload, now=clock.now())
    except (svc.SendOnlyError, OSError, ValueError) as exc:
        return render_page(request, db, campaign, status_code=422, upload_error=str(exc))
    key, sha = store.put(body, "send_only_upload")
    opts = dict(campaign.options or {})
    opts[PENDING_KEY] = {"key": key, "sha": sha, "filename": filename[:200], "at": clock.now().isoformat()}
    campaign.options = opts
    db.commit()
    return render_page(request, db, campaign, preview=_preview_view(plan), pending=opts[PENDING_KEY])


@router.post("/campaigns/{campaign_id}/send-only/settings")
async def send_only_settings(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    campaign = _campaign(db, campaign_id)
    form = await request.form()
    raw: dict[str, Any] = {
        k: form.get(k) for k in ("per_day", "start", "end", "gap_min", "gap_max", "finish_by")
    }
    raw.update(
        days=form.getlist("days"),
        account_id=form.get("account_id"),
        template=form.get("template"),
        note_max=form.get("note_max"),
    )
    _new, errors, summary = svc.save_settings(
        db, campaign, raw, user_id=user.id, clock=request.app.state.clock
    )
    if errors:
        db.rollback()
        return render_page(
            request, db, campaign, status_code=422, settings_values=raw, settings_errors=errors
        )
    db.commit()
    msg = "Settings saved. They apply from the next plan (within 15 minutes)."
    if summary.get("rerendered"):
        msg += f" {summary['rerendered']} unsent note(s) re-written from the new template."
    if summary.get("kept"):
        msg += f" {summary['kept']} kept their old text (the new text failed a check)."
    flash(request, msg, "info")
    for warning in summary.get("warnings") or []:
        flash(request, f"Saved, but note: {warning}", "warning")
    return redirect(f"/campaigns/{campaign.id}")


@router.post("/campaigns/{campaign_id}/send-only/start")
async def send_only_start(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    campaign = _campaign(db, campaign_id)
    form = await request.form()
    if form.get("confirm_start") != "on":
        flash(request, "Tick the confirmation to start sending.", "error")
        return redirect(f"/campaigns/{campaign.id}")
    try:
        n = svc.start(db, campaign, user=user, clock=request.app.state.clock)
    except svc.SendOnlyError as exc:
        db.rollback()
        flash(request, str(exc), "error")
        return redirect(f"/campaigns/{campaign.id}")
    db.commit()
    flash(request, f"Started: {n} connection request(s) will go out at the pace you set.", "info")
    return redirect(f"/campaigns/{campaign.id}")


@router.post("/campaigns/{campaign_id}/send-only/pause")
async def send_only_pause(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    campaign = _campaign(db, campaign_id)
    try:
        n = svc.pause(
            db, campaign, actor_id=user.id, clock=request.app.state.clock, reason="paused by the owner"
        )
    except svc.SendOnlyError as exc:
        db.rollback()
        flash(request, str(exc), "error")
        return redirect(f"/campaigns/{campaign.id}")
    db.commit()
    flash(request, f"Paused. Nothing more goes out ({n} planned request(s) put back in the queue).", "info")
    return redirect(f"/campaigns/{campaign.id}")


@router.post("/campaigns/{campaign_id}/send-only/resume")
async def send_only_resume(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    campaign = _campaign(db, campaign_id)
    try:
        svc.resume(db, campaign, user_id=user.id, clock=request.app.state.clock)
    except svc.SendOnlyError as exc:
        db.rollback()
        flash(request, str(exc), "error")
        return redirect(f"/campaigns/{campaign.id}")
    db.commit()
    flash(request, "Resumed. Requests go out again from the next plan.", "info")
    return redirect(f"/campaigns/{campaign.id}")


@router.get("/campaigns/{campaign_id}/attachments/{attachment_id}")
async def send_only_attachment(
    campaign_id: str,
    attachment_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """A file that came with the list. Always a download (never shown in the browser)."""
    campaign = _campaign(db, campaign_id)
    att, data = svc.attachment_bytes(db, campaign.id, attachment_id, blob_dir=_blob_dir(request))
    if att is None:
        raise HTTPException(status_code=404, detail="File not found.")
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in att.filename.rsplit("/", 1)[-1])[:120]
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{safe or "file"}"'},
    )


@router.get("/campaigns/{campaign_id}/linkedin-analytics")
async def send_only_analytics(
    campaign_id: str,
    request: Request,
    stage: str = "all",
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    """Old address: the campaign's LinkedIn analytics now live on the Analytics page (owner, 12 Dec 2026)."""
    campaign = _campaign(db, campaign_id)
    return RedirectResponse(
        f"/analytics?{urlencode({'kind': 'send', 'campaign': campaign.id, 'stage': stage})}", status_code=303
    )
