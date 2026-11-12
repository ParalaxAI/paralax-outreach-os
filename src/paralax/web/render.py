"""Template rendering with the shared page chrome: nav, alerts banner, health strip, flash messages."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.core.version import code_version
from paralax.services import ops
from paralax.web.auth import csrf_token

TEMPLATE_DIR = Path(__file__).parent / "templates"
STATIC_DIR = Path(__file__).parent / "static"
DEFAULT_TZ = "Asia/Dubai"


def tz_label(tz_name: str) -> str:
    """'Asia/Dubai' -> 'Dubai'."""
    return (tz_name or DEFAULT_TZ).rsplit("/", 1)[-1].replace("_", " ")


def _zone(tz_name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name or DEFAULT_TZ)
    except (KeyError, ValueError):
        return ZoneInfo(DEFAULT_TZ)


def make_time_formatter(clock: Clock, default_tz: str):  # type: ignore[no-untyped-def]
    def fmt_time(dt: datetime | None, tz: str | None = None) -> str:
        """'12:04 (Dubai)' today, otherwise '9 Nov 2026, 12:04 (Dubai)'."""
        if dt is None:
            return "—"
        tz_name = tz or default_tz
        zone = _zone(tz_name)
        local = dt.astimezone(zone)
        today = clock.now().astimezone(zone).date()
        hm = local.strftime("%H:%M")
        if local.date() == today:
            return f"{hm} ({tz_label(tz_name)})"
        return f"{local.day} {local.strftime('%b %Y')}, {hm} ({tz_label(tz_name)})"

    return fmt_time


def fmt_date(d: date | str | None) -> str:
    if isinstance(d, str):
        try:
            d = date.fromisoformat(d)
        except ValueError:
            return d or "—"
    return f"{d.day} {d.strftime('%b %Y')}" if d else "—"


def humanize(value: Any) -> str:
    return str(value).replace("_", " ")


def usd(value: Any) -> str:
    """$12.34; under a cent shows "<$0.01"; nothing spent shows "$0"."""
    v = float(value or 0.0)
    if v == 0:
        return "$0"
    if v < 0.01:
        return "<$0.01"
    return f"${v:,.2f}"


def tokens(value: Any) -> str:
    """1234 -> 1.2k, 2_500_000 -> 2.5M."""
    v = float(value or 0.0)
    if v >= 1_000_000:
        return f"{v / 1_000_000:.1f}M"
    if v >= 1000:
        return f"{v / 1000:.1f}k"
    return f"{v:.0f}"


def http_url(value: Any) -> str:
    """The URL when it is plain http(s), else "" (never render javascript:/data: links from stored data)."""
    url = str(value or "").strip()
    return url if url.lower().startswith(("http://", "https://")) else ""


def is_demo(settings: Any) -> bool:
    """Demo mode: ``DEMO_MODE=1``, or the database is a file named ``demo.db`` (``paralax demo-seed``)."""
    if getattr(settings, "demo_mode", False):
        return True
    url = str(getattr(settings, "database_url", "") or "")
    if not url.startswith("sqlite"):
        return False
    path = url.split("?", 1)[0].replace("\\", "/").rsplit("/", 1)[-1]
    return path.lower() == "demo.db"


def make_templates(clock: Clock, default_tz: str) -> Jinja2Templates:
    templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
    env = templates.env
    env.globals["fmt_time"] = make_time_formatter(clock, default_tz)
    env.globals["tz_label"] = tz_label
    env.filters["fmt_date"] = fmt_date
    env.filters["humanize"] = humanize
    env.filters["http_url"] = http_url
    env.filters["usd"] = usd
    env.filters["tokens"] = tokens
    from paralax.domain.countries import name_of

    env.filters["country_names"] = lambda codes: ", ".join(name_of(c) for c in (codes or []))
    return templates


def flash(request: Request, message: str, category: str = "info") -> None:
    msgs = list(request.session.get("flash", []))
    msgs.append({"message": message, "category": category})
    request.session["flash"] = msgs[-5:]


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def render(
    request: Request,
    db: Session | None,
    name: str,
    context: dict[str, Any] | None = None,
    *,
    status_code: int = 200,
):  # type: ignore[no-untyped-def]
    app = request.app
    settings = app.state.settings
    user = getattr(request.state, "user", None)
    ctx: dict[str, Any] = {
        "user": user,
        "csrf_token": csrf_token(request),
        "csrf_field": Markup('<input type="hidden" name="csrf_token" value="%s">') % csrf_token(request),
        "flashes": request.session.pop("flash", []),
        "version": code_version(),
        "default_tz": settings.default_timezone,
        "banner_alerts": [],
        "health": [],
        "queue": {},
        "path": request.url.path,
        "demo_mode": is_demo(settings),
    }
    if db is not None and user is not None:
        ctx["banner_alerts"] = ops.safe_open_alerts(db, min_severity="warning")
        ctx["health"] = ops.heartbeats(
            db, stale_after_seconds=settings.heartbeat_stale_seconds, clock=app.state.clock
        )
        ctx["queue"] = ops.queue_counts(db)
        gks = ops.global_kill_switch(db)
        ctx["global_kill_engaged"] = bool(gks and gks.engaged)
        ctx["go_live_held"] = ops.is_held(db)
        from paralax.services.campaigns import pending_approval_counts

        ctx["nav_approvals"] = sum(pending_approval_counts(db).values())  # the sidebar's Approvals badge
    ctx.update(context or {})
    return app.state.templates.TemplateResponse(request, name, ctx, status_code=status_code)
