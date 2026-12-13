"""Connecting an email inbox on the Accounts page, and the sign-in test (sends nothing)."""

from __future__ import annotations

import smtplib
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from paralax.db.models import Event, SendingAccount, SendingDomain
from paralax.services import email_auth, email_inboxes
from tests.web.helpers import post

FORM = {
    "address": "Ali@Paralax.si",
    "sender_name": "Aliasger  Bhanpurawala",
    "preset": "google_workspace",
    "secret_ref": "inbox_ali_password",
}
DNS = {
    "paralax.si": ["v=spf1 include:_spf.google.com ~all"],
    "_dmarc.paralax.si": ["v=DMARC1; p=quarantine"],
    "google._domainkey.paralax.si": ["v=DKIM1; k=rsa; p=MIIB"],
}


@pytest.fixture
def dns(monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(email_auth, "dns_txt", lambda name: DNS.get(name, []))


def test_admin_connects_a_google_workspace_inbox(admin_client, factory, clock, dns) -> None:
    page = admin_client.get("/accounts").text
    assert "Connect an email inbox" in page and "No email inboxes connected yet" in page
    r = post(admin_client, "/accounts/email-inboxes", FORM, page="/accounts")
    assert r.status_code == 303
    with factory() as s:
        acc = s.scalars(select(SendingAccount).where(SendingAccount.channel == "email")).one()
        assert acc.address == "ali@paralax.si" and acc.display_name == "Aliasger Bhanpurawala"
        assert acc.provider == "google_workspace"
        assert acc.secret_ref == "INBOX_ALI_PASSWORD"  # noqa: S105 - the env var's name, stored by design
        assert acc.config["host"] == "smtp.gmail.com" and acc.config["port"] == 465
        assert acc.config["imap_host"] == "imap.gmail.com"
        # owner, 29 Nov 2026: no volume questions on the inbox; it sits at the 50-a-day ceiling and the
        # campaign's "Emails a week" decides how many go out
        assert (acc.current_daily_volume, acc.default_daily_volume) == (50, 50)
        assert acc.platform_limit == {"daily": 50}
        assert acc.config["cold_sends_from"] == (clock.now().date() + timedelta(days=14)).isoformat()
        dom = s.get(SendingDomain, acc.domain_id)
        assert dom is not None and dom.domain == "paralax.si"
        assert dom.current_daily_volume >= 50  # the domain's cap grows with its inboxes
        assert dom.spf_ok and dom.dkim_ok and dom.dmarc_ok
        assert s.scalars(select(Event).where(Event.type == "account.connected")).one()
        assert "password" not in str(acc.config).lower()
    page = admin_client.get("/accounts").text
    assert "ali@paralax.si" in page and "Warming up: starts" in page and "not set on this server" in page


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"address": "ronit@paralaxai.com"}, "address"),
        ({"address": "not-an-email"}, "address"),
        ({"sender_name": ""}, "sender_name"),
        ({"secret_ref": "my password"}, "secret_ref"),
        ({"max_per_day": "0"}, "max_per_day"),
        ({"start_per_day": "10", "max_per_day": "5"}, "max_per_day"),
    ],
)
def test_bad_input_is_refused(admin_client, factory, dns, change, field) -> None:
    r = post(admin_client, "/accounts/email-inboxes", {**FORM, **change}, page="/accounts")
    assert r.status_code == 422 and f'href="#in-{field}"' in r.text
    with factory() as s:
        assert s.scalars(select(SendingAccount).where(SendingAccount.channel == "email")).first() is None


def test_inbox_above_50_a_day_saves_with_a_warning(admin_client, factory, dns) -> None:
    """Owner, 12 Dec 2026: 50 a day is no longer a ceiling (it was refused before); it saves with a
    warning."""
    r = post(admin_client, "/accounts/email-inboxes", {**FORM, "max_per_day": "200"}, page="/accounts")
    assert r.status_code == 303
    with factory() as s:
        acc = s.scalars(select(SendingAccount).where(SendingAccount.channel == "email")).one()
        assert acc.default_daily_volume == 200
    assert "200 emails a day from one inbox is above 50" in admin_client.get("/accounts").text


def test_same_inbox_twice_is_refused(admin_client, dns) -> None:
    post(admin_client, "/accounts/email-inboxes", FORM, page="/accounts")
    r = post(admin_client, "/accounts/email-inboxes", FORM, page="/accounts")
    assert r.status_code == 422 and "already connected" in r.text


def test_member_cannot_connect_or_test(member_client, dns) -> None:
    assert "Connect an email inbox" not in member_client.get("/accounts").text
    assert post(member_client, "/accounts/email-inboxes", FORM, page="/accounts").status_code == 403
    r = post(member_client, "/accounts/email-inboxes/test", {"address": "ali@paralax.si"}, page="/accounts")
    assert r.status_code == 403


def test_sign_in_test_records_the_result(admin_client, factory, dns, monkeypatch) -> None:
    post(admin_client, "/accounts/email-inboxes", FORM, page="/accounts")
    monkeypatch.setattr(
        email_inboxes, "try_sign_in", lambda acc: email_inboxes.SignInResult("ok", "ok")
    )
    r = post(admin_client, "/accounts/email-inboxes/test", {"address": "ali@paralax.si"}, page="/accounts")
    assert r.status_code == 303
    assert "works" in admin_client.get("/accounts").text


# ---- the sign-in check itself ------------------------------------------------------------------------------


class _Conn:
    def __init__(self, fail: Exception | None = None) -> None:
        self.fail, self.calls = fail, []

    def login(self, user: str, password: str) -> None:
        self.calls.append(("login", user))
        if self.fail:
            raise self.fail

    def quit(self) -> None:
        self.calls.append(("quit",))

    def logout(self) -> None:
        self.calls.append(("logout",))


def _acc() -> SendingAccount:
    return SendingAccount(
        channel="email",
        address="ali@paralax.si",
        secret_ref="TEST_INBOX_PW",  # noqa: S106 - env var name
        config={"host": "smtp.gmail.com", "port": 465, "security": "ssl", "imap_host": "imap.gmail.com"},
    )


def test_sign_in_logs_in_and_out_and_sends_nothing(monkeypatch) -> None:
    monkeypatch.setenv("TEST_INBOX_PW", "app-password")
    smtp, imap = _Conn(), _Conn()
    res = email_inboxes.try_sign_in(_acc(), smtp_factory=lambda *a: smtp, imap_factory=lambda *a: imap)
    assert res.ok
    assert smtp.calls == [("login", "ali@paralax.si"), ("quit",)]
    assert imap.calls == [("login", "ali@paralax.si"), ("logout",)]


def test_sign_in_reports_a_refused_password_without_showing_it(monkeypatch) -> None:
    monkeypatch.setenv("TEST_INBOX_PW", "app-password")
    bad = _Conn(smtplib.SMTPAuthenticationError(535, b"bad"))
    res = email_inboxes.try_sign_in(_acc(), smtp_factory=lambda *a: bad, imap_factory=lambda *a: _Conn())
    assert not res.ok and "refused" in res.smtp and res.imap == "ok"
    assert "app-password" not in res.smtp


def test_sign_in_without_the_password_setting(monkeypatch) -> None:
    monkeypatch.delenv("TEST_INBOX_PW", raising=False)
    res = email_inboxes.try_sign_in(_acc())
    assert not res.ok and "TEST_INBOX_PW" in res.smtp


def test_warming_until() -> None:
    from datetime import UTC, datetime

    acc = _acc()
    acc.timezone = "Asia/Dubai"
    acc.config = {"cold_sends_from": "2026-12-11"}
    assert email_inboxes.warming_until(acc, datetime(2026, 12, 10, 19, tzinfo=UTC)) == date(2026, 12, 11)
    assert email_inboxes.warming_until(acc, datetime(2026, 12, 10, 21, tzinfo=UTC)) is None  # 01:00 in Dubai
