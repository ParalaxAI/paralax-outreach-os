"""HTTP helpers for web tests (CSRF-aware)."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

ADMIN_PW = "admin-pass-123"
MEMBER_PW = "member-pass-123"

_CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


def csrf_of(html: str) -> str:
    m = _CSRF_RE.search(html)
    assert m, "no csrf token in page"
    return m.group(1)


def get_csrf(client: TestClient, path: str = "/login") -> str:
    return csrf_of(client.get(path).text)


def login(client: TestClient, email: str, password: str):  # type: ignore[no-untyped-def]
    token = get_csrf(client)
    return client.post(
        "/login",
        data={"email": email, "password": password, "csrf_token": token, "next": "/"},
        follow_redirects=False,
    )


def post(client: TestClient, path: str, data: dict | None = None, *, page: str = "/"):  # type: ignore[no-untyped-def]
    """POST a form with the CSRF token taken from `page`, without following the redirect."""
    token = get_csrf(client, page)
    return client.post(path, data={**(data or {}), "csrf_token": token}, follow_redirects=False)
