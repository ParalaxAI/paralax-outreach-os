"""Accounts → "Connect a number" (admins only): link a dedicated Paralax WhatsApp number through WAHA.

1. The admin enters whose number it is, the number, and what it is for: **Sends messages** (roles ["send"]) or
**Only checks numbers** (roles ["check"]: the "is this number on WhatsApp" check, never used to send; the pool
and the health gate skip it, like a LinkedIn read-only account).
2. Refused in code: any number in ``PARALAX_NEVER_SEND_FROM`` (the DubiCars number goes there), a number that
   is already connected, and an invalid number.
3. A WAHA session (``paralax-<digits>``) is created and a ``SendingAccount`` (provider "waha", status
   "connecting") is stored. The page shows the QR code: the image is fetched by OUR server from WAHA, so the
   WAHA API key never reaches the browser. The page refreshes itself every few seconds.
4. When WAHA reports WORKING (this page or the ``session.status`` webhook), every chat already on the number
   is recorded as foreign (never adopted), then the account becomes active.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.events import record_event
from paralax.db.models import AccountPool, SendingAccount, User
from paralax.web.auth import require_admin
from paralax.web.deps import get_db
from paralax.web.render import flash, redirect, render

log = logging.getLogger(__name__)

router = APIRouter()

ROLE_CHOICES = {"send": ["send"], "check": ["check"]}
SEND_POOL = "WhatsApp pool"
CHECK_POOL = "WhatsApp number checkers"
REFRESH_SECONDS = 5
STATUS_WORDS = {
    "": "Starting the connection…",
    "STARTING": "Starting the connection…",
    "SCAN_QR_CODE": "Waiting for the QR code to be scanned",
    "PASSKEY_REQUIRED": "WhatsApp is asking for a passkey on the phone",
    "PASSKEY_CONFIRMATION_REQUIRED": "WhatsApp is asking to confirm on the phone",
    "WORKING": "Connected",
    "FAILED": "The connection failed. Start again.",
    "STOPPED": "The connection is stopped. Start again.",
}


def waha_adapter(request: Request) -> Any:
    """The WAHA adapter (tests put one on ``app.state.waha``), or None when WAHA isn't configured."""
    injected = getattr(request.app.state, "waha", None)
    if injected is not None:
        return injected
    from paralax.adapters.impl._common import AdapterNotConfigured
    from paralax.adapters.impl.waha import waha_from_env

    try:
        request.app.state.waha = waha_from_env()
    except AdapterNotConfigured:
        return None
    return request.app.state.waha


def _form(
    request: Request, db: Session, *, error: str = "", values: dict[str, str] | None = None, status=200
):
    return render(
        request,
        db,
        "accounts_connect.html",
        {
            "error": error,
            "values": values or {"role": "send"},
            "configured": waha_adapter(request) is not None,
        },
        status_code=status,
    )


@router.get("/accounts/connect")
async def connect_form(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    return _form(request, db)


@router.post("/accounts/connect")
async def connect_start(
    request: Request,
    display_name: str = Form(""),
    phone: str = Form(""),
    role: str = Form("send"),
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    from paralax.adapters.impl.waha import session_name_for
    from paralax.cli import CHAT_DEFAULT_DAILY
    from paralax.domain.never_send import is_never_send
    from paralax.domain.normalize import normalize_phone
    from paralax.orchestrator.account_health import PoolPausedForReview, ensure_pool_accepts_accounts

    values = {"display_name": display_name, "phone": phone, "role": role}
    name = (display_name or "").strip()
    e164 = normalize_phone(phone)
    if not name:
        return _form(request, db, error="Say whose number this is.", values=values, status=400)
    if not e164:
        return _form(request, db, error="That is not a valid phone number.", values=values, status=400)
    if role not in ROLE_CHOICES:
        return _form(request, db, error="Choose what the number is for.", values=values, status=400)
    if is_never_send(e164):
        log.warning("connect refused: number is on the never-send-from list")
        return _form(
            request,
            db,
            error="This number is on the never-send-from list (PARALAX_NEVER_SEND_FROM). It can't be "
            "connected to Paralax.",
            values=values,
            status=400,
        )
    existing = db.scalars(
        select(SendingAccount).where(SendingAccount.channel == "whatsapp", SendingAccount.address == e164)
    ).first()
    if existing is not None:
        if existing.provider == "waha" and existing.status == "connecting":
            return redirect(f"/accounts/{existing.id}/connect")
        return _form(request, db, error="This number is already connected.", values=values, status=400)
    waha = waha_adapter(request)
    if waha is None:
        return _form(
            request,
            db,
            error="WAHA isn't set up yet: add WAHA_BASE_URL and WAHA_API_KEY to .env and start WAHA "
            "(paralax waha up).",
            values=values,
            status=503,
        )

    pool_name = SEND_POOL if role == "send" else CHECK_POOL
    pool = db.scalars(
        select(AccountPool).where(AccountPool.name == pool_name, AccountPool.channel == "whatsapp")
    ).first()
    if pool is None:
        pool = AccountPool(channel="whatsapp", name=pool_name)
        db.add(pool)
        db.flush()
    if role == "send":
        try:
            ensure_pool_accepts_accounts(
                db, pool.id
            )  # locked: a complaint spike is never answered with numbers
        except PoolPausedForReview:
            return _form(
                request,
                db,
                error=f"{pool_name} is paused for review after a complaint spike; no number can be added.",
                values=values,
                status=400,
            )

    session_name = session_name_for(e164)
    try:
        waha.start_session(session_name)
    except Exception as exc:  # noqa: BLE001 - shown in plain words; details only in the log (no secrets)
        log.warning("WAHA session start failed: %s", type(exc).__name__)
        return _form(
            request,
            db,
            error="Could not reach WAHA to start the connection. Is it running?",
            values=values,
            status=502,
        )
    daily = CHAT_DEFAULT_DAILY["whatsapp"] if role == "send" else 0
    account = SendingAccount(
        pool_id=pool.id,
        channel="whatsapp",
        provider="waha",
        address=e164,
        display_name=name,
        provider_account_ref=session_name,
        config={"roles": ROLE_CHOICES[role]},
        status="connecting",
        timezone="Asia/Dubai",
        default_daily_volume=daily,
        current_daily_volume=daily,
    )
    db.add(account)
    db.flush()
    record_event(
        db,
        entity_type="sending_account",
        entity_id=account.id,
        type="account.connect_started",
        actor_type="user",
        actor_id=user.id,
        payload={"provider": "waha", "roles": ROLE_CHOICES[role]},
        clock=request.app.state.clock,
    )
    db.commit()
    return redirect(f"/accounts/{account.id}/connect")


def _waha_account(db: Session, account_id: str) -> SendingAccount:
    acc = db.get(SendingAccount, account_id)
    if acc is None or acc.provider != "waha" or acc.channel != "whatsapp":
        raise HTTPException(status_code=404, detail="No WhatsApp number connected through WAHA with that id.")
    return acc


@router.get("/accounts/{account_id}/connect")
async def connect_status(
    account_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    from paralax.orchestrator.waha_events import apply_session_status

    acc = _waha_account(db, account_id)
    waha = waha_adapter(request)
    status = ""
    unreachable = waha is None
    if waha is not None:
        try:
            status = waha.session_status(acc.provider_account_ref)
        except Exception as exc:  # noqa: BLE001
            log.warning("WAHA status read failed: %s", type(exc).__name__)
            unreachable = True
    if status == "WORKING" and acc.status in ("connecting", "paused"):
        apply_session_status(
            db, acc, status, clock=request.app.state.clock, inbox=waha.bound(acc.provider_account_ref)
        )
        db.commit()
    waiting = acc.status in ("connecting", "paused") and not unreachable
    return render(
        request,
        db,
        "accounts_connect_status.html",
        {
            "account": acc,
            "roles": list((acc.config or {}).get("roles") or []),
            "waha_status": status,
            "status_words": STATUS_WORDS.get(status, status.replace("_", " ").capitalize()),
            "show_qr": waiting and status == "SCAN_QR_CODE",
            "refresh": REFRESH_SECONDS if waiting and status != "WORKING" else 0,
            "can_restart": not unreachable and status in ("", "FAILED", "STOPPED"),
            "unreachable": unreachable,
        },
    )


@router.post("/accounts/{account_id}/connect/restart")
async def connect_restart(
    account_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    acc = _waha_account(db, account_id)
    waha = waha_adapter(request)
    if waha is None:
        raise HTTPException(status_code=503, detail="WAHA isn't set up yet.")
    try:
        waha.start_session(acc.provider_account_ref)
    except Exception as exc:  # noqa: BLE001
        log.warning("WAHA session restart failed: %s", type(exc).__name__)
        flash(request, "Could not reach WAHA to start the connection.", "error")
    return redirect(f"/accounts/{acc.id}/connect")


@router.get("/accounts/{account_id}/qr.png")
async def connect_qr(
    account_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    acc = _waha_account(db, account_id)
    waha = waha_adapter(request)
    if waha is None:
        raise HTTPException(status_code=503, detail="WAHA isn't set up yet.")
    try:
        png = waha.get_qr(acc.provider_account_ref)
    except Exception as exc:  # noqa: BLE001 - not in the QR state, or WAHA unreachable
        log.info("WAHA QR not available: %s", type(exc).__name__)
        raise HTTPException(status_code=404, detail="No QR code right now.") from exc
    return Response(
        content=png,
        media_type="image/png",
        headers={"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache"},
    )
