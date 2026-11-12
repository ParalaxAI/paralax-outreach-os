"""Local preview without the login screen (PARALAX_DEV_AUTOLOGIN): dev + localhost only, never on a server."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from paralax.core.config import Settings
from paralax.web.app import create_app

LOCAL = ("127.0.0.1", 50000)
REMOTE = ("203.0.113.7", 50000)


def _client(factory, clock, *, env: str, email: str, client_addr) -> TestClient:  # type: ignore[no-untyped-def]
    settings = Settings(
        paralax_env=env,
        secret_key="test-secret-key-not-for-prod",  # noqa: S106
        paralax_dev_autologin=email,
    )
    return TestClient(create_app(factory=factory, settings=settings, clock=clock), client=client_addr)


def test_dev_on_localhost_opens_without_login(factory, clock, users, fakes) -> None:
    with _client(factory, clock, env="dev", email="admin@paralax.test", client_addr=LOCAL) as c:
        r = c.get("/", follow_redirects=False)
        assert r.status_code == 200 and "Ada Admin" in r.text and "The office" in r.text
        # the session it started is a normal one: later pages work too
        assert c.get("/campaigns", follow_redirects=False).status_code == 200


@pytest.mark.parametrize(
    ("env", "email", "addr"),
    [
        ("prod", "admin@paralax.test", LOCAL),  # a server never auto-signs-in
        ("test", "admin@paralax.test", LOCAL),
        ("dev", "admin@paralax.test", REMOTE),  # not from this machine
        ("dev", "", LOCAL),  # switch off
        ("dev", "nobody@paralax.test", LOCAL),  # no such user
    ],
)
def test_otherwise_the_login_screen_stays(factory, clock, users, fakes, env, email, addr) -> None:
    with _client(factory, clock, env=env, email=email, client_addr=addr) as c:
        r = c.get("/", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login"
