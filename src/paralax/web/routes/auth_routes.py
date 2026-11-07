from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from paralax.web.auth import authenticate, client_ip, login_session, logout_session
from paralax.web.deps import get_db
from paralax.web.render import redirect, render

router = APIRouter()


def _safe_next(value: str | None) -> str:
    value = value or "/"
    if not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/"
    return value


@router.get("/login")
async def login_form(request: Request, next: str = "/"):  # noqa: A002
    if request.session.get("uid"):
        return redirect(_safe_next(next))
    return render(request, None, "login.html", {"next": _safe_next(next), "email": ""})


@router.post("/login")
async def login_submit(request: Request, db: Session = Depends(get_db)):  # noqa: B008
    form = await request.form()
    email = str(form.get("email", "")).strip()
    password = str(form.get("password", ""))
    next_path = _safe_next(str(form.get("next", "/")))
    limiter = request.app.state.login_limiter
    ip = client_ip(request)
    ctx = {"next": next_path, "email": email}

    if limiter.blocked(ip, email):
        ctx["error"] = "Too many failed attempts. Wait 10 minutes and try again."
        return render(request, None, "login.html", ctx, status_code=429)

    user = authenticate(db, email, password)
    if user is None:
        limiter.record_failure(ip, email)
        ctx["error"] = "Wrong email or password."
        return render(request, None, "login.html", ctx, status_code=401)

    limiter.reset(ip, email)
    user.last_login_at = request.app.state.clock.now()
    db.commit()
    login_session(request, user)
    return redirect(next_path)


@router.post("/logout")
async def logout(request: Request):
    logout_session(request)
    return redirect("/login")
