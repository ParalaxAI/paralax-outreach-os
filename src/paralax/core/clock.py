"""Injectable clock. All times are timezone-aware UTC; display converts to the campaign time zone."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class FrozenClock:
    """Test clock. Advance it explicitly."""

    def __init__(self, at: datetime | None = None) -> None:
        self._now = at or datetime(2026, 11, 9, 8, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, **kwargs: float) -> None:
        self._now = self._now + timedelta(**kwargs)

    def set(self, at: datetime) -> None:
        self._now = at


def utcnow() -> datetime:
    return datetime.now(UTC)
