"""Accounts → "Connect LinkedIn" (admins only; owner, 30 Nov 2026). Logic: ``services.linkedin_connect``."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.orm import Session

from paralax.db.models import User
from paralax.web.auth import require_admin
from paralax.web.deps import get_db
from paralax.web.render import flash, redirect, render

log = logging.getLogger(__name__)

router = APIRouter()
PATH = "/accounts/connect-linkedin"


def unipile_client(request: Request) -> Any:
    """The Unipile client (tests put one on ``app.state.unipile``), or None when no key is set."""
    injected = getattr(request.app.state, "unipile", None)
    if injected is not None:
        return injected
    from paralax.adapters.impl._common import AdapterNotConfigured
    from paralax.adapters.impl.unipile import _client

    try:
        return _client(None)
    except AdapterNotConfigured:
        return None


def _listed(request: Request) -> tuple[list[Any], str]:
    """(LinkedIn accounts in Unipile, problem in plain words or "")."""
    from paralax.services.linkedin_connect import unipile_linkedin_accounts

    injected = getattr(request.app.state, "unipile", None) is not None
    client = unipile_client(request)
    if client is None:
        return [], "not_configured"
    try:
        return unipile_linkedin_accounts(client), ""
    except Exception as exc:  # noqa: BLE001 - shown in plain words; no secrets in the log
        log.warning("Unipile account list failed: %s", type(exc).__name__)
        return [], "unreachable"
    finally:
        if not injected and hasattr(client, "close"):
            client.close()


def _page(
    request: Request, db: Session, *, error: str = "", values: dict[str, str] | None = None, status=200
):
    from paralax.services.linkedin_connect import not_yet_connected

    accounts, problem = _listed(request)
    return render(
        request,
        db,
        "accounts_linkedin_connect.html",
        {
            "problem": problem,
            "accounts": not_yet_connected(db, accounts),
            "already": len(accounts) - len(not_yet_connected(db, accounts)),
            "error": error,
            "values": values or {"role": "send_read"},
        },
        status_code=status,
    )


@router.get(PATH)
async def linkedin_connect_form(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    return _page(request, db)


@router.post(PATH)
async def linkedin_connect(
    request: Request,
    ref: str = Form(""),
    handle: str = Form(""),
    display_name: str = Form(""),
    role: str = Form("send_read"),
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    from paralax.services.linkedin_connect import (
        ConnectRefused,
        register_linkedin_account,
        unreachable_probe,
    )

    values = {"ref": ref, "handle": handle, "display_name": display_name, "role": role}
    accounts, problem = _listed(request)
    if problem:
        return _page(request, db, error="Unipile can't be reached right now.", values=values, status=503)
    client = unipile_client(request)
    try:
        acc = register_linkedin_account(
            db,
            ref=ref.strip(),
            handle=handle,
            name=display_name,
            role=role,
            clock=request.app.state.clock,
            user_id=user.id,
            available=accounts,
            # owner, 10 Dec 2026 (D3): an old Unipile id that Unipile refuses (401/403/404) moves too
            old_ref_unreachable=unreachable_probe(client) if client is not None else None,
        )
    except ConnectRefused as exc:
        db.rollback()
        return _page(request, db, error=str(exc), values=values, status=400)
    finally:
        injected = getattr(request.app.state, "unipile", None) is not None
        if client is not None and not injected and hasattr(client, "close"):
            client.close()
    db.commit()
    flash(
        request,
        f"LinkedIn account {acc.address} ({acc.display_name}) connected: up to {acc.current_daily_volume} "
        "actions a day (messages, invitations and profile reads together).",
        "info",
    )
    return redirect("/accounts")
