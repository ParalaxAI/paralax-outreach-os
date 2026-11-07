"""Email verifier capability. "Verified contacts only" is a locked rule, so ``is_verified`` is strict.

Statuses:
- valid: the mailbox accepts mail.
- invalid: rejected, or the provider says never to mail it (spam traps, abuse, global suppression ...).
- catch_all: the domain accepts everything, so the mailbox can't be confirmed.
- unknown: the provider couldn't decide (timeout, greylisting).
- disposable: a throw-away domain.
- role: a provider-classified role mailbox it advises not to mail (e.g. ZeroBounce do_not_mail/role_based).
``role_account`` is a separate flag: a *valid* role address (info@, sales@) stays ``valid`` with the flag set.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

VerificationStatus = Literal["valid", "invalid", "catch_all", "unknown", "disposable", "role"]


class Verification(BaseModel):
    email: str
    status: VerificationStatus
    provider: str = ""
    role_account: bool = False
    suggested_correction: str | None = None
    provider_raw: dict[str, Any] = Field(default_factory=dict)
    checked_at: datetime


@runtime_checkable
class EmailVerifier(Protocol):
    def verify(self, email: str) -> Verification: ...


def is_verified(v: Verification, *, accept_catch_all: bool = False, accept_role: bool = False) -> bool:
    """True only for ``valid`` (catch-all / role-status addresses only when explicitly accepted)."""
    if v.status == "valid":
        return True
    if v.status == "catch_all":
        return accept_catch_all
    if v.status == "role":
        return accept_role
    return False


def contact_point_verification(v: Verification, **kw: bool) -> str:
    """Map to ContactPoint.verification (verified | failed | risky)."""
    if is_verified(v, **kw):
        return "verified"
    if v.status in ("invalid", "disposable"):
        return "failed"
    return "risky"
