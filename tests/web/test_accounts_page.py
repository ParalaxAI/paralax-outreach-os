"""The Accounts page: sending accounts and pools across email, WhatsApp and LinkedIn, in plain words."""

from __future__ import annotations

import re
import sys
from contextlib import contextmanager
from datetime import timedelta

import pytest
from sqlalchemy import select

from paralax import cli
from paralax.db import session as db_session
from paralax.db.models import AccountPool, SendingAccount, SendingDomain
from paralax.orchestrator import linkedin_budget as lb
from tests.guardrails.builders import build_world

UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
DETAILS_RE = re.compile(r'<details class="tech">.*?</details>', re.S)
GAP = "Sales Navigator shows no tenure for this person"


@pytest.fixture
def accounts(factory, clock, fakes, monkeypatch):
    # the web tests stand in a fake suppression module; nobody in this world is suppressed
    monkeypatch.setattr(
        sys.modules["paralax.domain.suppression"], "is_suppressed", lambda *a, **k: [], raising=False
    )
    with factory() as s:
        w = build_world(s, clock, channel="linkedin")
        li = w.account
        li.current_daily_volume = 60
        li.provider = "unipile"
        li.provider_account_ref = "UNIPILE-LI-REF-1"
        li.platform_limit = {"inmail_credits": {"balance": 12, "renews_at": "2026-12-01"}}
        li.last_health_check_at = clock.now() - timedelta(hours=1)
        for _ in range(3):
            lb.reserve_profile_read(
                s,
                agent="person_profiler",
                campaign_id=w.campaign.id,
                lead_id=w.lead.id,
                sn_gap=GAP,
                clock=clock,
            )

        email_pool = AccountPool(channel="email", name="Email pool")
        wa_pool = AccountPool(channel="whatsapp", name="WhatsApp pool", status="paused_for_review")
        s.add_all([email_pool, wa_pool])
        s.flush()
        dom = SendingDomain(domain="paralax-mail.com", pool_id=email_pool.id, spf_ok=True, dkim_ok=True)
        s.add(dom)
        s.flush()
        s.add_all(
            [
                SendingAccount(
                    pool_id=email_pool.id,
                    domain_id=dom.id,
                    channel="email",
                    provider="own_smtp",
                    address="ali@paralax-mail.com",
                    display_name="Ali Hassan",
                    status="warming",
                    current_daily_volume=10,
                    health={"bounces": 2, "notes": ["Inbox placement test due"]},
                ),
                SendingAccount(
                    pool_id=wa_pool.id,
                    channel="whatsapp",
                    provider="unipile",
                    address="+971501112233",
                    display_name="Sara Khan",
                    status="active",
                    current_daily_volume=20,
                    rested_until=clock.now() + timedelta(hours=6),
                ),
            ]
        )
        s.commit()
        return w


def test_page_shows_every_channel_in_plain_words(admin_client, accounts) -> None:
    r = admin_client.get("/accounts")
    assert r.status_code == 200
    html = r.text
    assert '<a href="/accounts" class="active">Accounts</a>' in html
    # email: warming, sends, domain ticks, health notes
    assert "ali@paralax-mail.com" in html and "Ali Hassan" in html and "Warming up" in html
    assert "0 of 10 sent today" in html
    assert "✓ SPF" in html and "✓ DKIM" in html and "✗ DMARC" in html
    assert "2 bounced emails" in html and "Inbox placement test due" in html
    # WhatsApp: resting with a time
    assert "+971501112233" in html and "Sara Khan" in html and "Resting until" in html
    # LinkedIn: one budget covers sends + reads; read cap; InMail credits
    assert "ronit-paralax" in html and "Sends and reads" in html
    assert "3 of 60 messages and profile reads today" in html
    assert "3 of 50 profile reads today" in html
    assert "12 left, renews 1 Dec 2026" in html
    # pools
    assert "Paused for review" in html and "Email pool" in html and "linkedin pool" in html
    assert "No real accounts are connected yet" not in html


def test_no_ids_outside_details(admin_client, accounts) -> None:
    html = admin_client.get("/accounts").text
    visible = DETAILS_RE.sub("", html)
    assert not UUID_RE.search(visible)
    assert "UNIPILE-LI-REF-1" not in visible
    assert accounts.account.id in html  # only behind Details


def test_inmail_unknown_says_not_reported(admin_client, factory, accounts) -> None:
    with factory() as s:
        acc = s.get(SendingAccount, accounts.account.id)
        acc.platform_limit = {}
        s.commit()
    assert "not reported yet" in admin_client.get("/accounts").text


def test_empty_state(member_client) -> None:
    r = member_client.get("/accounts")
    assert r.status_code == 200
    assert "No real accounts are connected yet" in r.text
    assert "Unipile" in r.text and "Sales Navigator" in r.text
    assert "<form" not in DETAILS_RE.sub("", r.text).split("<main", 1)[1]


def test_requires_login(client) -> None:
    r = client.get("/accounts", follow_redirects=False)
    assert r.status_code == 303 and "/login" in r.headers["location"]


# ------------------------------------------------------------------------------- CLI: add-chat-account


@pytest.fixture
def cli_db(monkeypatch, factory):
    @contextmanager
    def scope(f=None):  # type: ignore[no-untyped-def]
        s = factory()
        try:
            yield s
            s.commit()
        finally:
            s.close()

    monkeypatch.setattr(db_session, "session_scope", scope)
    return factory


def test_add_chat_account_linkedin_creates_pool_and_account(cli_db, capsys) -> None:
    argv = [
        "add-chat-account",
        "--channel",
        "linkedin",
        "--address",
        "ronit-pahuja",
        "--name",
        "Ronit Pahuja",
        "--provider-account-ref",
        "acc_123",
    ]
    assert cli.main(argv) == 0
    assert "60 actions a day" in capsys.readouterr().out
    assert cli.main(argv) == 0  # idempotent
    assert "already exists" in capsys.readouterr().out
    with cli_db() as s:
        acc = s.scalars(select(SendingAccount)).one()
        pool = s.get_one(AccountPool, acc.pool_id)
        assert (acc.channel, acc.provider, acc.status, acc.timezone) == (
            "linkedin",
            "unipile",
            "active",
            "Asia/Dubai",
        )
        assert acc.current_daily_volume == 60 and acc.default_daily_volume == 60
        assert acc.config == {"roles": ["send", "read"]} and acc.provider_account_ref == "acc_123"
        assert acc.secret_ref == ""
        assert (pool.name, pool.channel, pool.status) == ("LinkedIn pool", "linkedin", "active")


def test_add_chat_account_whatsapp_into_named_pool(cli_db, capsys) -> None:
    base = [
        "add-chat-account",
        "--channel",
        "whatsapp",
        "--provider-account-ref",
        "wa_1",
        "--pool",
        "UAE numbers",
    ]
    assert cli.main([*base, "--address", "+971500000001", "--name", "Sara"]) == 0
    assert cli.main([*base, "--address", "+971500000002", "--name", "Omar"]) == 0
    with cli_db() as s:
        accs = s.scalars(select(SendingAccount)).all()
        assert len(accs) == 2 and {a.current_daily_volume for a in accs} == {20}
        assert len(s.scalars(select(AccountPool)).all()) == 1


def test_add_chat_account_rejects_bad_roles(cli_db) -> None:
    common = ["--address", "x", "--name", "X", "--provider-account-ref", "r"]
    assert cli.main(["add-chat-account", "--channel", "linkedin", *common, "--roles", "admin"]) == 2
    assert cli.main(["add-chat-account", "--channel", "whatsapp", *common, "--roles", "read"]) == 2
    with pytest.raises(SystemExit):
        cli.main(["add-chat-account", "--channel", "email", *common])


def test_whatsapp_number_shows_age_and_warmup_stage(admin_client, accounts) -> None:
    """Owner decision 10 Nov: each WhatsApp number's age and warm-up stage are on the Accounts page."""
    page = admin_client.get("/accounts").text
    assert "New chats today: up to" in page
    stages = ("Week 1", "Just connected", "Ramp waiting", "Warm-up done", "Established", "Resting", "Paused")
    assert any(f"<strong>{s}" in page for s in stages)
