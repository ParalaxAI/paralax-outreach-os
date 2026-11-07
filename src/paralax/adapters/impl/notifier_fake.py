"""Test / dev notifiers."""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)


class FakeNotifier:
    """Records every message. Set ``fail`` to make ``send`` raise."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[tuple[str, str]] = []

    def send(self, subject: str, body: str) -> None:
        if self.fail:
            raise RuntimeError("fake notifier failure")
        self.sent.append((subject, body))


class LogOnlyNotifier:
    """Used when no email notifier is configured: the alert still lands on the dashboard."""

    def send(self, subject: str, body: str) -> None:
        log.warning("alert email not configured; critical alert NOT emailed: %s", subject)
