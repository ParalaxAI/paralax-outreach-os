"""Sending limits (owner, 12 Dec 2026): the card on the campaign page and on Accounts. Admins change them;
everyone signed in sees them. Logic: ``services.limits_form``; every limit is read through
``services.campaign_limits``."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from paralax.db.models import Campaign, SendingAccount, User
from paralax.services import limits_form as lf
from paralax.web.auth import require_admin
from paralax.web.deps import get_db
from paralax.web.render import flash, redirect, render

router = APIRouter()
FILLED = "Recommended values filled in below. Nothing is saved until you press Save."
CAMPAIGN_GROUPS = ("whatsapp", "linkedin", "email")


def render_campaign(request: Request, db: Session, campaign: Campaign, card: lf.CampaignCard, status: int):  # type: ignore[no-untyped-def]
    """The campaign's own page (send-only or not) with this card."""
    from paralax.domain.send_only import is_send_only

    if is_send_only(campaign):
        from paralax.web.routes.send_only import render_page

        return render_page(request, db, campaign, status_code=status, limits=card)
    from paralax.web.routes.campaigns import _detail_ctx

    ctx = _detail_ctx(db, campaign, request.app.state.clock, limits=card)
    return render(request, db, "campaign_detail.html", ctx, status_code=status)


def _back(raw: Any) -> str:
    back = str(raw or "")
    if back.startswith("/campaigns/") and back.count("/") == 2:
        return back
    return "/accounts"


def _rerender_account(request: Request, db: Session, back: str, block: lf.AccountBlock, status: int):  # type: ignore[no-untyped-def]
    now = request.app.state.clock.now()
    if back.startswith("/campaigns/"):
        campaign = db.get(Campaign, back.split("/")[2])
        if campaign is not None:
            card = lf.campaign_card(db, campaign, now, account_override=block)
            return render_campaign(request, db, campaign, card, status)
    from paralax.web.routes.accounts import _accounts_ctx

    ctx = _accounts_ctx(request, db, limits_override=block)
    return render(request, db, "accounts.html", ctx, status_code=status)


@router.post("/accounts/limits")
async def account_limits_by_address(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """The card's form names the account by channel and address (pages show no ids)."""
    from paralax.web.routes.accounts import _account_from_form

    form = await request.form()
    return await _save_account(request, db, user, _account_from_form(db, form), form)


@router.post("/accounts/{account_id}/limits")
async def account_limits_save(
    account_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    account = db.get(SendingAccount, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    return await _save_account(request, db, user, account, await request.form())


async def _save_account(request: Request, db: Session, user: User, account: SendingAccount, form: Any):  # type: ignore[no-untyped-def]
    back = _back(form.get("back"))
    clock = request.app.state.clock
    now = clock.now()
    # the Mode choice as posted ("" = automatic; None = not in the form, keep what is stored)
    mode = None if "mode" not in form else str(form.get("mode") or "")
    if form.get("use_recommended") == "account":
        effective = mode if mode in lf.cl.MODES else lf.cl.account_limits(account, now).mode
        inputs = lf.form_inputs(form)
        inputs.update(lf.recommended_account_inputs(account, effective, now))
        block = lf.account_block(
            db, account, now, inputs=inputs, mode=mode, notice=FILLED, exclude_campaign=_campaign_id(back)
        )
        return _rerender_account(request, db, back, block, 200)
    values, errors = lf.parse_account(form, account.channel)
    if errors:
        block = lf.account_block(
            db,
            account,
            now,
            inputs=lf.form_inputs(form),
            mode=mode,
            errors=errors,
            exclude_campaign=_campaign_id(back),
        )
        return _rerender_account(request, db, back, block, 422)
    changed = lf.save_account(db, account, values, user_id=user.id, clock=clock)
    db.commit()
    name = account.display_name or account.address
    if changed:
        flash(request, f"{name}: sending limits saved. They apply to every campaign on this account.", "info")
        block = lf.account_block(db, account, now)
        for warning in block.warnings:
            flash(request, f"Saved, but note: {warning}", "warning")
    else:
        flash(request, f"{name}: nothing changed.", "info")
    return redirect(f"{back}#{quote(f'limits-{account.channel}-{account.address}')}")


def _campaign_id(back: str) -> str | None:
    return back.split("/")[2] if back.startswith("/campaigns/") else None


@router.post("/campaigns/{campaign_id}/limits")
async def campaign_limits_save(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    form = await request.form()
    clock = request.app.state.clock
    now = clock.now()
    channels = lf.campaign_channels(db, campaign)
    group = str(form.get("use_recommended") or "")
    if group in CAMPAIGN_GROUPS and group in channels:
        mode = lf.channel_mode(lf.campaign_accounts(db, campaign), group, now)
        inputs = lf.form_inputs(form)
        inputs.update(
            lf.recommended_campaign_inputs(
                group,
                mode,
                per_day=lf.share_recommended(db, campaign, group, mode),
                share=lf.shows_share(campaign, group),
            )
        )
        card = lf.campaign_card(db, campaign, now, inputs=inputs, notice=FILLED)
        return render_campaign(request, db, campaign, card, 200)
    values, errors = lf.parse_campaign(form, channels)
    if errors:
        card = lf.campaign_card(db, campaign, now, inputs=lf.form_inputs(form), errors=errors)
        return render_campaign(request, db, campaign, card, 422)
    changed = lf.save_campaign(db, campaign, values, user_id=user.id, clock=clock)
    db.commit()
    if changed:
        flash(request, "This campaign's sending limits saved. They apply from the next plan.", "info")
        for block in lf.campaign_card(db, campaign, now).channels:
            for warning in block.warnings:
                flash(request, f"Saved, but note ({block.channel_name}): {warning}", "warning")
    else:
        flash(request, "Nothing changed in this campaign's sending limits.", "info")
    return redirect(f"/campaigns/{campaign.id}#sending-limits")
