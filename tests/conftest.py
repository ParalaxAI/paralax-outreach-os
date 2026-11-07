"""Shared fixtures. Each test gets a fresh SQLite database file with the full schema (via metadata)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

os.environ.setdefault("PARALAX_ENV", "test")
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-for-prod")
os.environ.setdefault("SUPPRESSION_SALT", "test-salt")

from paralax.core.clock import FrozenClock  # noqa: E402
from paralax.db import models  # noqa: E402,F401
from paralax.db.base import Base  # noqa: E402
from paralax.db.session import make_engine  # noqa: E402


@pytest.fixture
def engine(tmp_path) -> Iterator[Engine]:
    eng = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture
def session(factory: sessionmaker[Session]) -> Iterator[Session]:
    s = factory()
    try:
        yield s
    finally:
        s.rollback()
        s.close()


@pytest.fixture
def clock() -> FrozenClock:
    # Monday 9 Nov 2026, 08:00 UTC = 12:00 Dubai
    return FrozenClock(datetime(2026, 11, 9, 8, 0, tzinfo=UTC))
