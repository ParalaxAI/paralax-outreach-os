"""The link a prospect opens to read their company's report (jab 2).

A report's HTML lives on this machine; the prospect needs a web address. The address is
``<PUBLIC_BASE_URL>/r/<report id>/<token>`` where the token is an HMAC of the report id under the app's secret
key: it cannot be guessed from the id, needs no new database column, and a report that is replaced by a new
version simply gets a new link. With no ``PUBLIC_BASE_URL`` (no server yet) there is no link and jab 2 says so
instead of sending a dead one."""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

TOKEN_LENGTH = 32


def report_token(secret: str, report_id: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), f"report:{report_id}".encode(), hashlib.sha256).hexdigest()
    return digest[:TOKEN_LENGTH]


def token_ok(secret: str, report_id: str, token: str) -> bool:
    return hmac.compare_digest(report_token(secret, report_id), token or "")


def report_url(settings: Any, report_id: str) -> str:
    """The prospect-facing address of a report, or "" when no public address is configured."""
    base = str(getattr(settings, "public_base_url", "") or "").strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        return ""
    secret = settings.secret_key.get_secret_value()
    return f"{base}/r/{report_id}/{report_token(secret, report_id)}"
