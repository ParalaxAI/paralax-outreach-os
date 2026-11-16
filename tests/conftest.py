"""Shared fixtures. Each test gets a fresh SQLite database file with the full schema (via metadata).

Postgres run (opt-in, before the server move): set ``PARALAX_TEST_POSTGRES_URL`` to an admin URL on a
Postgres server (e.g. ``postgresql+psycopg://postgres@localhost:5432/postgres``). Each test then gets its own
database, cloned from a template that holds the full schema."""

from __future__ import annotations

import itertools
import os
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

os.environ.setdefault("PARALAX_ENV", "test")
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-for-prod")
os.environ.setdefault("SUPPRESSION_SALT", "test-salt")

from paralax.core.clock import FrozenClock  # noqa: E402
from paralax.db import models  # noqa: E402,F401
from paralax.db.base import Base  # noqa: E402
from paralax.db.session import make_engine  # noqa: E402

PG_ADMIN_URL = os.environ.get("PARALAX_TEST_POSTGRES_URL", "")
_PG_TEMPLATE = f"paralax_test_template_{os.getpid()}"
_pg_seq = itertools.count()


def _pg_admin() -> Engine:
    return create_engine(PG_ADMIN_URL, isolation_level="AUTOCOMMIT")


@pytest.fixture(scope="session")
def _pg_template() -> Iterator[str]:
    admin = _pg_admin()
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{_PG_TEMPLATE}"'))
        c.execute(text(f'CREATE DATABASE "{_PG_TEMPLATE}"'))
    eng = make_engine(make_url(PG_ADMIN_URL).set(database=_PG_TEMPLATE).render_as_string(hide_password=False))
    Base.metadata.create_all(eng)
    eng.dispose()
    yield _PG_TEMPLATE
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{_PG_TEMPLATE}"'))
    admin.dispose()


@pytest.fixture
def engine(tmp_path, request) -> Iterator[Engine]:
    if not PG_ADMIN_URL:
        eng = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
        Base.metadata.create_all(eng)
        yield eng
        eng.dispose()
        return
    template = request.getfixturevalue("_pg_template")
    name = f"paralax_test_{os.getpid()}_{next(_pg_seq)}"
    admin = _pg_admin()
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}" TEMPLATE "{template}"'))
    eng = make_engine(make_url(PG_ADMIN_URL).set(database=name).render_as_string(hide_password=False))
    yield eng
    eng.dispose()
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin.dispose()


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


@pytest.fixture
def opt_out_required(monkeypatch: pytest.MonkeyPatch) -> None:
    """Switch the outbound opt-out line back ON for a test. The owner turned it off on 16 Nov 2026
    (compliance pack ``opt_out.required``); these tests prove the line is still enforced when it is on."""
    from paralax.compliance.base import get_pack

    pack = get_pack("AE")
    assert pack is not None
    monkeypatch.setitem(pack.rules["opt_out"], "required", True)

