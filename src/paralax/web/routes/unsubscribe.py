"""``/u/{token}``: one-click unsubscribe from our emails (RFC 8058). No login, no CSRF token.

``POST`` is what a mail app sends when the reader presses its own Unsubscribe button (body
``List-Unsubscribe=One-Click``); it stops all contact at once and answers 200. ``GET`` is a person following
the link: it shows one button that POSTs, because a link must never unsubscribe on its own (mail scanners open
links). A bad token gets a 404 that says nothing about whether the address exists."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from paralax.services import unsubscribe as unsub
from paralax.web.deps import get_db
from paralax.web.render import render

router = APIRouter()

_HEADERS = {"X-Robots-Tag": "noindex, nofollow, noarchive", "Referrer-Policy": "no-referrer"}


def _message_id(request: Request, token: str) -> str:
    message_id = unsub.read_token(request.app.state.settings.secret_key.get_secret_value(), token)
    if message_id is None:
        raise HTTPException(status_code=404, detail="This unsubscribe link is not valid.")
    return message_id


@router.get("/u/{token}")
async def unsubscribe_page(token: str, request: Request, db: Session = Depends(get_db)):  # noqa: B008
    t = unsub.target(db, _message_id(request, token))
    if t is None:
        raise HTTPException(status_code=404, detail="This unsubscribe link is not valid.")
    ctx = {"token": token, "address": unsub.mask(t.address), "done": False}
    resp = render(request, db, "unsubscribe.html", ctx)
    resp.headers.update(_HEADERS)
    return resp


@router.post("/u/{token}")
async def unsubscribe_now(token: str, request: Request, db: Session = Depends(get_db)):  # noqa: B008
    message_id = _message_id(request, token)
    form = await request.form()
    via = "one_click" if form.get("List-Unsubscribe") == "One-Click" else "page"
    t = unsub.target(db, message_id)
    if t is None or not unsub.unsubscribe(db, message_id, clock=request.app.state.clock, via=via):
        raise HTTPException(status_code=404, detail="This unsubscribe link is not valid.")
    db.commit()
    ctx = {"token": token, "address": unsub.mask(t.address), "done": True}
    resp = render(request, db, "unsubscribe.html", ctx)
    resp.headers.update(_HEADERS)
    return resp
