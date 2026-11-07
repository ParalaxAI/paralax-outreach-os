"""Pick the notifier for this environment."""

from __future__ import annotations

from paralax.adapters.capabilities.notifier import Notifier
from paralax.adapters.impl.notifier_fake import LogOnlyNotifier
from paralax.adapters.impl.notifier_gmail import GmailNotifier, gmail_configured
from paralax.core.config import Settings, get_settings


def get_notifier(settings: Settings | None = None) -> Notifier:
    """Gmail if configured, else log-only. The test environment never emails for real."""
    settings = settings or get_settings()
    if settings.paralax_env != "test" and gmail_configured(settings):
        return GmailNotifier(settings)
    return LogOnlyNotifier()
