"""Request-scoped dependencies: DB session, clock, settings (all injected through app.state)."""

from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.core.config import Settings


async def get_db(request: Request) -> AsyncIterator[Session]:
    """One session per request. Handlers commit explicitly; anything uncommitted is rolled back."""
    session: Session = request.app.state.factory()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def get_clock(request: Request) -> Clock:
    return request.app.state.clock


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings
