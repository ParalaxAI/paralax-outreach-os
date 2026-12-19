from __future__ import annotations

from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.db.models import Approval, Brief, Campaign, ResearchEnquiry, User
from paralax.domain import countries as country_list
from paralax.services import limits_form, ranking_criteria
from paralax.services.campaign_options import (
    DEFAULT_OPTIONS,
    LABELS,
    MAP_CAP_MAX,
    PILOT_CAP_MAX,
    auto_target_list,
    campaign_options,
    map_cap,
    map_total,
    pilot_cap,
    set_auto_target_list,
    set_listing_scraping,
    set_map_cap,
    set_map_total,
    set_options,
    set_pilot_cap,
)
from paralax.services.campaign_progress import campaign_progress
from paralax.services.campaigns import (
    ARCHIVED,
    archive_campaign,
    campaign_today,
    create_campaign,
    latest_brief,
    restore_campaign,
    submit_brief,
)
from paralax.web import forms
from paralax.web.auth import require_admin, require_user
from paralax.web.deps import get_db
from paralax.web.render import flash, redirect, render

router = APIRouter()


def _timezones() -> list[str]:
    zones = {tz for c in country_list.all_countries() for tz in c.timezones}
    return sorted(zones | {"UTC"})


def _campaign_form_ctx(values: dict | None = None, errors: dict | None = None) -> dict:
    return {
        "countries_all": country_list.all_countries(),
        "timezones": _timezones(),
        "values": values or {"countries": ["AE"], "timezone": "Asia/Dubai", "name": ""},
        "errors": errors or {},
    }


def _campaign_rows(db: Session) -> list:
    campaigns = db.scalars(
        select(Campaign).where(Campaign.status != ARCHIVED).order_by(Campaign.created_at.desc())
    ).all()
    return [(c, campaign_progress(db, c)) for c in campaigns]


def _archived(db: Session) -> list[Campaign]:
    return list(
        db.scalars(select(Campaign).where(Campaign.status == ARCHIVED).order_by(Campaign.created_at.desc()))
    )


@router.get("/campaigns")
async def list_campaigns(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):  # noqa: B008
    return render(
        request,
        db,
        "campaigns.html",
        {"rows": _campaign_rows(db), "archived": _archived(db), **_campaign_form_ctx()},
    )


@router.post("/campaigns")
async def new_campaign(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):  # noqa: B008
    form = await request.form()
    result = forms.check_campaign(form)
    if not result.ok:
        ctx = {
            "rows": _campaign_rows(db),
            "archived": _archived(db),
            **_campaign_form_ctx(result.values, result.errors),
            "form_open": True,
        }
        return render(request, db, "campaigns.html", ctx, status_code=422)
    try:
        campaign = create_campaign(
            db,
            name=result.values["name"],
            timezone=result.values["timezone"],
            target_countries=result.values["countries"],
            owner_user_id=user.id,
            clock=request.app.state.clock,
        )
    except ValueError as exc:
        flash(request, str(exc), "error")
        return redirect("/campaigns")
    if result.values.get("kind") == "send_only":
        # owner, 10 Dec 2026: "Just send LinkedIn connection requests": no brief, no research
        from paralax.services.send_only import make_send_only

        make_send_only(db, campaign, user_id=user.id, clock=request.app.state.clock)
        db.commit()
        flash(
            request,
            f'Campaign "{campaign.name}" created. Next: choose the LinkedIn account and upload your list.',
            "info",
        )
        return redirect(f"/campaigns/{campaign.id}")
    db.commit()
    flash(request, f'Campaign "{campaign.name}" created. Next: fill in the brief below.', "info")
    return redirect(f"/campaigns/{campaign.id}")


def _get_campaign(db: Session, campaign_id: str) -> Campaign:
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return campaign


def _brief_form_values(campaign: Campaign, brief: Brief | None) -> dict:
    """Pre-fill: the latest brief's answers, or sensible defaults for a first brief."""
    if brief is None:
        return {
            "direction": "",
            "offer": "",
            "offer_price_hint": "",
            "geography": ", ".join(country_list.name_of(c) for c in (campaign.target_countries or [])),
            "sender_name": "",
            "sender_company": forms.DEFAULT_COMPANY,
            "sender_signature": "",
            "goal_number_choice": "",
            "goal_number_custom": "",
            "goal_metric_choice": "",
            "goal_metric_custom": "",
            "goal_date": "",
            "channels": list(forms.DEFAULT_CHANNELS),
            "languages": list(forms.DEFAULT_LANGUAGES),
            "budget": "",
            "do_not_target": "",
            "good_target": "",
            "emails_per_week": "",
            "research_guidance": "",
        }
    lim = brief.limits or {}
    num = None
    if brief.goal_number is not None and float(brief.goal_number).is_integer():
        num = int(brief.goal_number)
    metric = brief.goal_metric or ""
    return {
        "direction": brief.direction or "",
        "offer": brief.offer or "",
        "offer_price_hint": brief.offer_price_hint or "",
        "geography": brief.geography or "",
        "sender_name": brief.sender_name or "",
        "sender_company": brief.sender_company or forms.DEFAULT_COMPANY,
        "sender_signature": brief.sender_signature or "",
        "goal_number_choice": str(num) if num in forms.GOAL_NUMBERS else (forms.CUSTOM if num else ""),
        "goal_number_custom": str(num) if num and num not in forms.GOAL_NUMBERS else "",
        "goal_metric_choice": metric if metric in forms.GOAL_METRICS else (forms.CUSTOM if metric else ""),
        "goal_metric_custom": metric if metric and metric not in forms.GOAL_METRICS else "",
        "goal_date": brief.goal_date.isoformat() if brief.goal_date else "",
        "channels": list(lim.get("channels_allowed") or []),
        "languages": list(lim.get("languages") or []),
        "budget": "" if lim.get("budget") in (None, "") else str(lim.get("budget")),
        "do_not_target": "\n".join(lim.get("do_not_target") or []),
        "good_target": str(lim.get("good_target") or ""),
        "emails_per_week": str(lim.get("emails_per_week") or ""),
        "research_guidance": brief.research_guidance or "",
    }


def _detail_ctx(
    db: Session,
    campaign: Campaign,
    clock,
    *,
    values: dict | None = None,
    errors: dict | None = None,
    import_preview: dict | None = None,
    import_error: str = "",
    pilot_cap_error: str = "",
    map_cap_error: str = "",
    ranking_error: str = "",
    limits: Any = None,
) -> dict:
    brief = latest_brief(db, campaign.id)
    briefs = db.scalars(
        select(Brief).where(Brief.campaign_id == campaign.id).order_by(Brief.version.desc())
    ).all()
    pending = None
    if brief is not None:
        pending = db.scalars(
            select(Approval).where(
                Approval.subject_type == "brief",
                Approval.subject_id == brief.id,
                Approval.status == "pending",
            )
        ).first()
    approved_brief = db.get(Brief, campaign.approved_brief_id) if campaign.approved_brief_id else None
    from paralax.services.workflow_results import workflow_stages
    return {
        "campaign": campaign,
        "brief": brief,
        "briefs": briefs,
        "pending": pending,
        "approved_brief": approved_brief,
        "progress": campaign_progress(db, campaign),
        "workflow_stages": workflow_stages(db, campaign) if campaign.project_id else [],
        "values": values or _brief_form_values(campaign, brief),
        "errors": errors or {},
        "form_open": bool(errors) or brief is None,
        "today": campaign_today(campaign, clock).isoformat(),
        "goal_numbers": forms.GOAL_NUMBERS,
        "goal_metrics": forms.GOAL_METRICS,
        "channels_all": forms.CHANNELS,
        "languages_all": forms.LANGUAGES,
        "options": campaign_options(campaign),
        "option_labels": LABELS,
        "pilot_cap": pilot_cap(campaign),
        "pilot_cap_max": PILOT_CAP_MAX,
        "pilot_sent": db.scalar(
            select(func.count(ResearchEnquiry.id)).where(ResearchEnquiry.campaign_id == campaign.id)
        )
        or 0,
        "import_preview": import_preview,
        "import_error": import_error,
        "pilot_cap_error": pilot_cap_error,
        "map_cap": map_cap(campaign),
        "map_total": map_total(campaign),
        "auto_targets": auto_target_list(campaign),
        "map_cap_max": MAP_CAP_MAX,
        "map_cap_error": map_cap_error,
        "ranking": ranking_criteria.card_view(campaign, approved_brief or brief),
        "ranking_error": ranking_error,
        "limits": limits or limits_form.campaign_card(db, campaign, clock.now()),
    }


@router.get("/campaigns/{campaign_id}")
async def campaign_detail(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    campaign = _get_campaign(db, campaign_id)
    from paralax.domain.send_only import is_send_only

    if is_send_only(campaign):
        from paralax.web.routes.send_only import render_page

        card = limits_form.campaign_card(db, campaign, request.app.state.clock.now())
        return render_page(request, db, campaign, limits=card)
    return render(request, db, "campaign_detail.html", _detail_ctx(db, campaign, request.app.state.clock))


@router.post("/campaigns/{campaign_id}/archive")
async def campaign_archive(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """Archive, never delete: the campaign leaves every list and stops, and can be restored."""
    campaign = _get_campaign(db, campaign_id)
    done = archive_campaign(db, campaign, user_id=user.id, clock=request.app.state.clock)
    db.commit()
    extra = []
    if done["jobs"]:
        extra.append(f"{done['jobs']} queued job{'s' if done['jobs'] != 1 else ''} stopped")
    if done["approvals"]:
        extra.append(f"{done['approvals']} pending approval{'s' if done['approvals'] != 1 else ''} withdrawn")
    tail = f" ({'; '.join(extra)})" if extra else ""
    flash(request, f'Campaign "{campaign.name}" archived{tail}. Nothing was deleted.', "info")
    return redirect("/campaigns")


@router.post("/campaigns/{campaign_id}/restore")
async def campaign_restore(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    campaign = _get_campaign(db, campaign_id)
    restore_campaign(db, campaign, user_id=user.id, clock=request.app.state.clock)
    db.commit()
    flash(request, f'Campaign "{campaign.name}" restored.', "info")
    return redirect(f"/campaigns/{campaign.id}")


@router.post("/campaigns/{campaign_id}/options")
async def campaign_options_update(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """Owner switches for accepted risks. Admin only; every change is an event."""
    campaign = _get_campaign(db, campaign_id)
    form = await request.form()
    changes = {key: form.get(key) == "on" for key in DEFAULT_OPTIONS}
    set_options(db, campaign, changes, user_id=user.id, clock=request.app.state.clock)
    db.commit()
    flash(request, "Campaign switches saved.", "info")
    return redirect(f"/campaigns/{campaign.id}")


@router.post("/campaigns/{campaign_id}/pilot-cap")
async def campaign_pilot_cap_update(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    campaign = _get_campaign(db, campaign_id)
    form = await request.form()
    try:
        cap = int(str(form.get("cap") or ""))
        set_pilot_cap(db, campaign, cap, user_id=user.id, clock=request.app.state.clock)
    except ValueError as exc:
        return render(
            request,
            db,
            "campaign_detail.html",
            _detail_ctx(db, campaign, request.app.state.clock, pilot_cap_error=str(exc)),
            status_code=422,
        )
    db.commit()
    flash(request, f"Mystery-shop pilot cap set to {cap} enquiries.", "info")
    return redirect(f"/campaigns/{campaign.id}")


@router.post("/campaigns/{campaign_id}/listing-scraping")
async def campaign_listing_scraping_update(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """Admin only: let the Market Mapper read listing platforms (booking.com, Agoda, DubiCars...) first."""
    campaign = _get_campaign(db, campaign_id)
    form = await request.form()
    on = str(form.get("on", "")) == "1"
    set_listing_scraping(db, campaign, on, user_id=user.id, clock=request.app.state.clock)
    db.commit()
    flash(request, "Listing platforms switched " + ("on." if on else "off."), "warning" if on else "info")
    return redirect(f"/campaigns/{campaign.id}")


@router.post("/campaigns/{campaign_id}/map-cap")
async def campaign_map_cap_update(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """Lead finding in waves: companies per wave (empty: no cap), the total (empty: one wave only) and whether
    target lists approve themselves while testing mode is on."""
    campaign = _get_campaign(db, campaign_id)
    form = await request.form()
    raw = str(form.get("cap") or "").strip()
    raw_total = str(form.get("total") or "").strip()
    clock = request.app.state.clock
    try:
        cap = int(raw) if raw else None
        total = int(raw_total) if raw_total else None
        set_map_cap(db, campaign, cap, user_id=user.id, clock=clock)
        set_map_total(db, campaign, total, user_id=user.id, clock=clock)
        set_auto_target_list(db, campaign, form.get("auto_targets") == "on", user_id=user.id, clock=clock)
    except ValueError as exc:
        text = str(exc)
        msg = (
            text
            if ("company cap" in text or "total" in text)
            else ("Enter whole numbers, or leave a box empty.")
        )
        return render(
            request,
            db,
            "campaign_detail.html",
            _detail_ctx(db, campaign, clock, map_cap_error=msg),
            status_code=422,
        )
    db.commit()
    flash(request, "Lead-finding waves saved.", "info")
    return redirect(f"/campaigns/{campaign.id}")


@router.post("/campaigns/{campaign_id}/ranking-criteria")
async def campaign_ranking_criteria_update(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """The owner's own ranking criteria for the Qualifier (QL-039): must-haves and preferences, one per line.
    Admin only; the change is an event and Hana posts the new criteria in her chat."""
    campaign = _get_campaign(db, campaign_id)
    form = await request.form()
    clock = request.app.state.clock
    try:
        ranking_criteria.set_owner_criteria(
            db,
            campaign,
            must_haves=str(form.get("must_haves") or ""),
            preferences=str(form.get("preferences") or ""),
            user_id=user.id,
            clock=clock,
        )
    except ValueError as exc:
        db.rollback()
        return render(
            request,
            db,
            "campaign_detail.html",
            _detail_ctx(db, campaign, clock, ranking_error=str(exc)),
            status_code=422,
        )
    db.commit()
    flash(request, "Ranking criteria saved. Companies scored from now on are checked against them.", "info")
    return redirect(f"/campaigns/{campaign.id}#ranking-criteria")


async def _import_plan_from_form(form):  # type: ignore[no-untyped-def]
    """Parse an uploaded spreadsheet in a temporary local file; no uploaded data is retained."""
    from paralax.services import company_import

    upload = form.get("file")
    filename = str(getattr(upload, "filename", "") or "").strip()
    suffix = Path(filename).suffix.lower()
    if suffix not in {".xlsx", ".csv"}:
        raise ValueError("choose an .xlsx or .csv company list")
    body = await upload.read()
    if not body:
        raise ValueError("the company list is empty")
    if len(body) > 10 * 1024 * 1024:
        raise ValueError("the company list must be 10 MB or smaller")
    tmp_name = ""
    try:
        with NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(body)
            tmp_name = tmp.name
        return company_import.parse(tmp_name), filename
    finally:
        if tmp_name:
            Path(tmp_name).unlink(missing_ok=True)


@router.post("/campaigns/{campaign_id}/import-companies")
async def campaign_companies_import(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """Preview or import the owner's company list. Importing never contacts anyone."""
    from paralax.domain.send_only import is_send_only
    from paralax.services import company_import

    campaign = _get_campaign(db, campaign_id)
    if is_send_only(campaign):
        flash(request, "A send-only campaign takes its list in the upload on its own page.", "error")
        return redirect(f"/campaigns/{campaign.id}")
    form = await request.form()
    try:
        plan, filename = await _import_plan_from_form(form)
    except (OSError, ValueError) as exc:
        return render(
            request,
            db,
            "campaign_detail.html",
            _detail_ctx(db, campaign, request.app.state.clock, import_error=str(exc)),
            status_code=422,
        )
    preview = {"summary": plan.summary(), "skipped": plan.skipped[:10], "issues": plan.issues[:20]}
    if form.get("action") != "import":
        return render(
            request,
            db,
            "campaign_detail.html",
            _detail_ctx(db, campaign, request.app.state.clock, import_preview=preview),
        )
    if form.get("confirm_import") != "on":
        return render(
            request,
            db,
            "campaign_detail.html",
            _detail_ctx(
                db,
                campaign,
                request.app.state.clock,
                import_preview=preview,
                import_error="Tick the confirmation before importing the list.",
            ),
            status_code=422,
        )
    result = company_import.apply(
        db,
        campaign,
        plan,
        numbers_public=form.get("numbers_public") == "on",
        source_name=filename,
        clock=request.app.state.clock,
    )
    started = 0
    if campaign.approved_brief_id:
        # The pipeline is deliberately imported only after the owner confirms an actual import. A preview
        # must work even when background workers are unavailable, and must never schedule research.
        from paralax.orchestrator.pipeline import start_imported_research

        started = start_imported_research(db, campaign.id, request.app.state.clock)
    db.commit()
    message = (
        f"Imported {result.created} companies and {result.contacts} contact details. Nobody was contacted."
    )
    if started:
        message += f" Research started for {started} imported companies."
    flash(request, message, "info")
    return redirect(f"/campaigns/{campaign.id}")


@router.post("/campaigns/{campaign_id}/brief")
async def campaign_brief(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    campaign = _get_campaign(db, campaign_id)
    from paralax.domain.send_only import is_send_only

    if is_send_only(campaign):
        flash(request, "A send-only campaign has no brief: set it up and press Start on its page.", "error")
        return redirect(f"/campaigns/{campaign.id}")
    form = await request.form()
    clock = request.app.state.clock
    result = forms.check_brief(form, today=campaign_today(campaign, clock))
    if not result.ok:
        ctx = _detail_ctx(db, campaign, clock, values=result.values, errors=result.errors)
        return render(request, db, "campaign_detail.html", ctx, status_code=422)
    v = result.values
    try:
        brief = submit_brief(
            db,
            campaign,
            direction=v["direction"],
            offer=v["offer"],
            offer_price_hint=v["offer_price_hint"],
            sender_name=v["sender_name"],
            sender_company=v["sender_company"],
            sender_signature=v["sender_signature"],
            research_guidance=v["research_guidance"],
            geography=v["geography"],
            goal_number=str(v["goal_number"]),
            goal_metric=v["goal_metric"],
            goal_date=v["goal_date"],
            limits={
                "budget": v["budget"],
                "channels_allowed": v["channels"],
                "languages": v["languages"],
                "do_not_target": v["do_not_target"],
                "good_target": v["good_target"],
                "emails_per_week": v["emails_per_week"],
            },
            user_id=user.id,
            clock=clock,
        )
    except ValueError as exc:
        db.rollback()
        flash(request, str(exc), "error")
        return redirect(f"/campaigns/{campaign.id}")
    db.commit()
    if brief.validation.get("ok"):
        flash(
            request,
            f"Brief version {brief.version} passed the checks and is waiting for your approval.",
            "info",
        )
    else:
        flash(request, f"Brief version {brief.version} needs changes. The reasons are shown below.", "error")
    return redirect(f"/campaigns/{campaign.id}")
