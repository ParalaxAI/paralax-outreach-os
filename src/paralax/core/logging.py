"""Logging with secret redaction. Any configured secret value is masked before a record is emitted."""

from __future__ import annotations

import logging
import re

from paralax.core.config import get_settings

_SECRET_FIELDS = (
    "secret_key",
    "suppression_salt",
    "admin_password",
    "openai_api_key",
    "gemini_api_key",
    "anthropic_api_key",
    "compat_api_key",
    "alert_gmail_app_password",
)
_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"sk-[A-Za-z0-9_\-]{12,}"), "***"),
    (re.compile(r"(?i)\b(password|api[_-]?key|token|secret)(\s*[=:]\s*)\S+"), r"\1\2***"),
]


def _secret_values() -> list[str]:
    s = get_settings()
    vals = []
    for f in _SECRET_FIELDS:
        v = getattr(s, f).get_secret_value()
        if v and len(v) >= 6:
            vals.append(v)
    return vals


def redact(text: str) -> str:
    for v in _secret_values():
        text = text.replace(v, "***")
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = ()
        return True


def setup_logging(level: int = logging.INFO) -> None:
    handler = logging.StreamHandler()
    handler.addFilter(RedactingFilter())
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
