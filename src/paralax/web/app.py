"""The internal dashboard (FastAPI + Jinja, plain forms, POST-redirect-GET)."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import Depends, FastAPI, Request
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session, sessionmaker
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import GZipMiddleware

from paralax.core.clock import Clock, SystemClock
from paralax.core.config import Settings, get_settings
from paralax.web.auth import LoginRateLimiter, LoginRequired, add_session_middleware, csrf_protect
from paralax.web.render import STATIC_DIR, make_templates, redirect, render
from paralax.web.routes import ROUTERS

SECURITY_HEADERS = {
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
    ),
}


class AppStaticFiles(StaticFiles):
    """Static files that browsers re-check on every page load, so a changed script or stylesheet shows at
    once. With no Cache-Control header browsers guess a freshness time and keep running old office code
    after an update (seen 21 Nov). A re-check costs one 304 when nothing changed (ETag). Vendored
    libraries carry their version in the path, so they are cached for a year."""

    def file_response(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        response = super().file_response(*args, **kwargs)
        path = str(args[0] if args else kwargs.get("full_path", "")).replace("\\", "/")
        if "/static/vendor/" in path:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(
    factory: sessionmaker[Session] | None = None,
    settings: Settings | None = None,
    clock: Clock | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    clock = clock or SystemClock()
    if factory is None:
        from paralax.db.session import session_factory

        factory = session_factory()

    app = FastAPI(
        title="Paralax Outreach OS",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        dependencies=[Depends(csrf_protect)],
    )
    app.state.factory = factory
    app.state.settings = settings
    app.state.clock = clock
    app.state.templates = make_templates(clock, settings.default_timezone)
    app.state.login_limiter = LoginRateLimiter(max_failures=5, window_seconds=600, clock=clock)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        response = await call_next(request)
        for key, value in SECURITY_HEADERS.items():
            response.headers.setdefault(key, value)
        return response

    add_session_middleware(app, settings)  # added last = outermost, so the session exists everywhere

    # Static files only are gzip-compressed (three.js for the Home office is ~690 KB raw, ~170 KB gzipped).
    # Pages are not compressed: they carry CSRF tokens next to reflected input (BREACH).
    app.mount(
        "/static", GZipMiddleware(AppStaticFiles(directory=str(STATIC_DIR)), minimum_size=1024), name="static"
    )
    for router in ROUTERS:
        app.include_router(router)

    @app.exception_handler(LoginRequired)
    async def _login_required(request: Request, exc: LoginRequired):  # type: ignore[no-untyped-def]
        target = "/login" if exc.next_path in ("", "/") else f"/login?next={quote(exc.next_path)}"
        return redirect(target)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):  # type: ignore[no-untyped-def]
        return render(
            request,
            None,
            "error.html",
            {"status": exc.status_code, "detail": exc.detail},
            status_code=exc.status_code,
        )

    return app
