"""Notifier capability: deliver a short operator alert (subject + plain-text body)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


class NotifierNotConfigured(RuntimeError):
    """Raised when a notifier is built without the settings it needs."""


@runtime_checkable
class Notifier(Protocol):
    def send(self, subject: str, body: str) -> None: ...
