"""Login, sessions, CSRF and roles for the dashboard.

- Passwords: argon2 (argon2-cffi).
- Sessions: Starlette signed-cookie SessionMiddleware (https_only in prod, SameSite=lax).
- CSRF: a per-session token, required as the hidden field ``csrf_token`` on every unsafe request.
- Login rate limit: in memory, max 5 failures per (IP, email) in 10 minutes -> 429.
"""

from __future__ import annotations

import hmac
import logging
import secrets
from collections import deque
from dataclasses import dataclass
from datetime import timedelta
from threading import Lock

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from paralax.core.clock import Clock, SystemClock
from paralax.core.config import Settings
from paralax.db.models import User
from paralax.web.deps import get_db

log = logging.getLogger(__name__)

ROLES = ("admin", "member")
CSRF_FIELD = "csrf_token"
SESSION_USER_KEY = "uid"
SESSION_CSRF_KEY = "csrf"
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
# Machine-to-machine endpoints with their own authentication (WAHA webhooks: HMAC-SHA512 on the raw body,
# web/routes/webhooks.py; booking webhooks: the provider's HMAC-SHA256, web/routes/booking_webhooks.py).
# No browser session, so no CSRF token; nothing else is exempt.
CSRF_EXEMPT_PATHS = frozenset(
    {
        "/webhooks/waha",
        "/webhooks/whatsapp-cloud",
        "/webhooks/booking/calcom",
        "/webhooks/booking/calendly",
    }
)
# One-click unsubscribe (RFC 8058): the mail app POSTs without our CSRF token; the signed URL is the check.
CSRF_EXEMPT_PREFIXES = ("/u/",)

_hasher = PasswordHasher()


# ---------------------------------------------------------------- passwords and users


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


# A real hash to verify against when the email is unknown, so timing does not reveal which emails exist.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def get_user_by_email(session: Session, email: str) -> User | None:
    return session.scalars(select(User).where(func.lower(User.email) == normalize_email(email))).first()


def create_user(session: Session, name: str, email: str, password: str, role: str = "member") -> User:
    email = normalize_email(email)
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    if not email or "@" not in email:
        raise ValueError("a valid email is required")
    if len(password or "") < 8:
        raise ValueError("password must be at least 8 characters")
    if get_user_by_email(session, email) is not None:
        raise ValueError("a user with this email already exists")
    user = User(
        name=(name or "").strip() or email, email=email, password_hash=hash_password(password), role=role
    )
    session.add(user)
    session.flush()
    return user


def authenticate(session: Session, email: str, password: str) -> User | None:
    user = get_user_by_email(session, email)
    if user is None or not user.active:
        verify_password(_DUMMY_HASH, password or "")
        return None
    if not verify_password(user.password_hash, password or ""):
        return None
    if _hasher.check_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    return user


# ---------------------------------------------------------------- rate limiting


class LoginRateLimiter:
    """Counts failed logins per key in a sliding window. In-memory: per process, reset on restart."""

    def __init__(self, max_failures: int = 5, window_seconds: int = 600, clock: Clock | None = None) -> None:
        self.max_failures = max_failures
        self.window = timedelta(seconds=window_seconds)
        self.clock = clock or SystemClock()
        self._failures: dict[tuple[str, str], deque] = {}
        self._lock = Lock()

    def _prune(self, key: tuple[str, str]) -> deque:
        q = self._failures.setdefault(key, deque())
        cutoff = self.clock.now() - self.window
        while q and q[0] <= cutoff:
            q.popleft()
        return q

    def blocked(self, ip: str, email: str) -> bool:
        with self._lock:
            return len(self._prune((ip, normalize_email(email)))) >= self.max_failures

    def record_failure(self, ip: str, email: str) -> None:
        with self._lock:
            self._prune((ip, normalize_email(email))).append(self.clock.now())

    def reset(self, ip: str, email: str) -> None:
        with self._lock:
            self._failures.pop((ip, normalize_email(email)), None)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


# ---------------------------------------------------------------- sessions and CSRF


def add_session_middleware(app, settings: Settings) -> None:  # type: ignore[no-untyped-def]
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key.get_secret_value(),
        session_cookie="paralax_session",
        max_age=12 * 3600,
        same_site="lax",
        https_only=settings.paralax_env == "prod",
    )


def csrf_token(request: Request) -> str:
    token = request.session.get(SESSION_CSRF_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        request.session[SESSION_CSRF_KEY] = token
    return token


async def csrf_protect(request: Request) -> None:
    """App-wide dependency: every unsafe request must carry the session's CSRF token."""
    if request.method not in UNSAFE_METHODS:
        return
    if request.url.path in CSRF_EXEMPT_PATHS or request.url.path.startswith(CSRF_EXEMPT_PREFIXES):
        return
    expected = request.session.get(SESSION_CSRF_KEY)
    sent = request.headers.get("x-csrf-token")
    if not sent:
        content_type = request.headers.get("content-type", "")
        if content_type.startswith(("application/x-www-form-urlencoded", "multipart/form-data")):
            form = await request.form()
            value = form.get(CSRF_FIELD)
            sent = value if isinstance(value, str) else None
    if not expected or not sent or not hmac.compare_digest(str(expected), str(sent)):
        raise HTTPException(
            status_code=403, detail="Missing or invalid CSRF token. Reload the page and retry."
        )


def login_session(request: Request, user: User) -> None:
    """Start a fresh session for this user (new CSRF token: no session fixation)."""
    request.session.clear()
    request.session[SESSION_USER_KEY] = user.id
    request.session[SESSION_CSRF_KEY] = secrets.token_urlsafe(32)


def logout_session(request: Request) -> None:
    request.session.clear()


# ---------------------------------------------------------------- dependencies


@dataclass(frozen=True)
class CurrentUser:
    id: str
    name: str
    email: str
    role: str


class LoginRequired(Exception):
    """Raised by require_user; the app turns it into a redirect to /login."""

    def __init__(self, next_path: str = "/") -> None:
        super().__init__("login required")
        self.next_path = next_path


LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})


def dev_autologin_user(request: Request, db: Session) -> User | None:
    """The PARALAX_DEV_AUTOLOGIN user, for a local preview without the login screen. Only when
    PARALAX_ENV=dev and the request comes from this machine; never on a server (prod) or from the network."""
    settings = getattr(request.app.state, "settings", None)
    email = getattr(settings, "paralax_dev_autologin", "") if settings else ""
    if not email or getattr(settings, "paralax_env", "") != "dev":
        return None
    if client_ip(request) not in LOOPBACK:
        return None
    user = get_user_by_email(db, email)
    if user is None or not user.active:
        return None
    log.info("dev autologin: signed in %s on localhost", user.id)
    login_session(request, user)
    return user


def require_user(request: Request, db: Session = Depends(get_db)) -> User:  # noqa: B008
    uid = request.session.get(SESSION_USER_KEY)
    user = db.get(User, uid) if uid else None
    if user is None or not user.active:
        user = dev_autologin_user(request, db)
    if user is None or not user.active:
        if uid:
            request.session.clear()
        raise LoginRequired(next_path=request.url.path)
    # A plain copy for templates: still usable after the DB session closes (e.g. on error pages).
    request.state.user = CurrentUser(id=user.id, name=user.name, email=user.email, role=user.role)
    return user


def require_admin(user: User = Depends(require_user)) -> User:  # noqa: B008
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admins only.")
    return user
