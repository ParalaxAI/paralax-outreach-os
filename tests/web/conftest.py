from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from paralax.core.config import Settings
from paralax.web.app import create_app
from paralax.web.auth import create_user
from tests.web.fakes import install_fakes
from tests.web.helpers import ADMIN_PW, MEMBER_PW, login


@pytest.fixture
def fakes(monkeypatch):
    return install_fakes(monkeypatch)


@pytest.fixture
def users(factory):
    with factory() as s:
        admin = create_user(s, "Ada Admin", "admin@paralax.test", ADMIN_PW, role="admin")
        member = create_user(s, "Mo Member", "member@paralax.test", MEMBER_PW, role="member")
        s.commit()
        return {"admin": admin, "member": member}


@pytest.fixture
def app(factory, clock, fakes):
    settings = Settings(
        paralax_env="test",
        secret_key="test-secret-key-not-for-prod",  # noqa: S106
        heartbeat_stale_seconds=120,
    )
    return create_app(factory=factory, settings=settings, clock=clock)


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


@pytest.fixture
def admin_client(client, users):
    r = login(client, "admin@paralax.test", ADMIN_PW)
    assert r.status_code == 303
    return client


@pytest.fixture
def member_client(client, users):
    r = login(client, "member@paralax.test", MEMBER_PW)
    assert r.status_code == 303
    return client
