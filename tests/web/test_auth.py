from __future__ import annotations

import pytest

from tests.web.helpers import ADMIN_PW, get_csrf, login, post


@pytest.mark.parametrize("path", ["/", "/campaigns", "/approvals", "/leads", "/suppression", "/alerts"])
def test_unauthenticated_redirects_to_login(client, path) -> None:
    r = client.get(path, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"].startswith("/login")


def test_login_page_renders_without_auth(client) -> None:
    r = client.get("/login")
    assert r.status_code == 200
    assert 'name="csrf_token"' in r.text
    assert r.headers["x-frame-options"] == "DENY"


def test_login_success_and_logout(client, users) -> None:
    r = login(client, "ADMIN@paralax.test", ADMIN_PW)
    assert r.status_code == 303 and r.headers["location"] == "/"
    home = client.get("/")
    assert home.status_code == 200
    assert "Ada Admin" in home.text
    r = post(client, "/logout")
    assert r.status_code == 303
    assert client.get("/", follow_redirects=False).status_code == 303


def test_wrong_password(client, users) -> None:
    r = login(client, "admin@paralax.test", "nope-nope-nope")
    assert r.status_code == 401
    assert "Wrong email or password" in r.text
    assert client.get("/", follow_redirects=False).status_code == 303


def test_unknown_email(client, users) -> None:
    r = login(client, "ghost@paralax.test", "whatever-123")
    assert r.status_code == 401


def test_rate_limit_after_five_failures(client, users, clock) -> None:
    for _ in range(5):
        assert login(client, "admin@paralax.test", "wrong-password").status_code == 401
    # even the right password is refused while the limit holds
    r = login(client, "admin@paralax.test", ADMIN_PW)
    assert r.status_code == 429
    assert "Too many failed attempts" in r.text
    clock.advance(minutes=11)
    assert login(client, "admin@paralax.test", ADMIN_PW).status_code == 303


def test_post_without_csrf_is_403(admin_client) -> None:
    r = admin_client.post("/campaigns", data={"name": "x"}, follow_redirects=False)
    assert r.status_code == 403


def test_post_with_wrong_csrf_is_403(admin_client) -> None:
    r = admin_client.post("/campaigns", data={"name": "x", "csrf_token": "forged"}, follow_redirects=False)
    assert r.status_code == 403


def test_login_post_without_csrf_is_403(client, users) -> None:
    get_csrf(client)
    r = client.post(
        "/login", data={"email": "admin@paralax.test", "password": ADMIN_PW}, follow_redirects=False
    )
    assert r.status_code == 403


def test_open_redirect_blocked(client, users) -> None:
    token = get_csrf(client)
    r = client.post(
        "/login",
        data={
            "email": "admin@paralax.test",
            "password": ADMIN_PW,
            "csrf_token": token,
            "next": "//evil.example",
        },
        follow_redirects=False,
    )
    assert r.headers["location"] == "/"
