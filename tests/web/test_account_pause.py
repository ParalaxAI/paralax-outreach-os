"""Pause / resume an account from Accounts (owner, 2 Dec 2026): an owner pause stops sends, reads, inbox
checks and provider health calls, sticks until the owner resumes, and is admins only."""

from __future__ import annotations

from sqlalchemy import select

from paralax.db.models import AccountPool, Event, SendingAccount
from paralax.services.account_controls import owner_paused
from tests.web.helpers import post

LI = {"channel": "linkedin", "address": "harman"}


def _linkedin(factory) -> str:
    with factory() as s:
        pool = AccountPool(channel="linkedin", name="LinkedIn pool")
        s.add(pool)
        s.flush()
        acc = SendingAccount(
            pool_id=pool.id,
            channel="linkedin",
            provider="unipile",
            address="harman",
            display_name="Harman",
            provider_account_ref="acc_1",
            status="active",
        )
        s.add(acc)
        s.commit()
        return acc.id


def test_owner_pause_and_resume(admin_client, factory) -> None:
    acc_id = _linkedin(factory)
    assert 'action="/accounts/pause"' in admin_client.get("/accounts").text
    assert post(admin_client, "/accounts/pause", LI, page="/accounts").status_code == 303
    with factory() as s:
        acc = s.get(SendingAccount, acc_id)
        assert acc.status == "paused" and owner_paused(acc)
        assert s.scalars(select(Event).where(Event.type == "sending_account.paused")).one()
    page = admin_client.get("/accounts").text
    assert "Paused by you" in page and 'action="/accounts/resume"' in page
    assert post(admin_client, "/accounts/resume", LI, page="/accounts").status_code == 303
    with factory() as s:
        acc = s.get(SendingAccount, acc_id)
        assert acc.status == "active" and not owner_paused(acc)


def test_a_paused_account_is_not_polled_or_health_checked(factory, clock) -> None:
    from paralax.orchestrator.account_health import check_provider
    from paralax.orchestrator.chat_poll import poll_chats
    from paralax.services.account_controls import pause_by_owner

    acc_id = _linkedin(factory)
    touched: list[str] = []

    class Spy:
        def __getattr__(self, name):
            touched.append(name)
            raise AssertionError(f"Unipile was called: {name}")

    with factory() as s:
        acc = s.get(SendingAccount, acc_id)
        pause_by_owner(s, acc, user_id="u", clock=clock)
        s.flush()
        totals = poll_chats(s, clock, inbox_for=lambda a: Spy())
        assert totals["accounts"] == 0 and totals["failed"] == 0
        assert check_provider(s, acc, Spy(), clock=clock) is None
    assert touched == []


def test_the_owner_can_resume_an_account_paralax_paused(admin_client, factory) -> None:
    acc_id = _linkedin(factory)
    with factory() as s:
        s.get(SendingAccount, acc_id).status = "paused"  # as pause_for_platform_problem leaves it
        s.commit()
    page = admin_client.get("/accounts").text
    assert "Paused by Paralax after a problem" in page
    assert post(admin_client, "/accounts/resume", LI, page="/accounts").status_code == 303
    with factory() as s:
        assert s.get(SendingAccount, acc_id).status == "active"


def test_owner_skips_the_linkedin_warm_up(admin_client, factory, clock) -> None:
    """The 688857d "Skip warm-up" form became the Mode control (owner, 12 Dec 2026): Full sending, with the
    account's own actions a day."""
    from paralax.orchestrator import linkedin_budget as lb

    acc_id = _linkedin(factory)
    with factory() as s:
        acc = s.get(SendingAccount, acc_id)
        acc.current_daily_volume = 10
        acc.health = {lb.WARMUP_KEY: clock.now().isoformat()}
        s.commit()
    page = admin_client.get("/accounts").text
    assert 'action="/accounts/limits"' in page and "/accounts/linkedin-warmed-up" not in page
    r = post(
        admin_client,
        "/accounts/limits",
        {**LI, "mode": "full", "daily_actions": "50", "back": "/accounts"},
        page="/accounts",
    )
    assert r.status_code == 303
    with factory() as s:
        acc = s.get(SendingAccount, acc_id)
        assert acc.config["limits"] == {"mode": "full", "daily_actions": 50}
        assert lb.daily_cap(acc, clock.now()) == 50 and not lb.in_warmup(acc, clock.now())
        assert s.scalars(select(Event).where(Event.type == "sending_account.limits_changed")).one()


def test_members_cannot_skip_the_warm_up(member_client, factory) -> None:
    from tests.web.helpers import get_csrf

    acc_id = _linkedin(factory)
    token = get_csrf(member_client, "/accounts")
    member_client.post(
        "/accounts/limits",
        data={**LI, "csrf_token": token, "mode": "full", "daily_actions": "50"},
        follow_redirects=False,
    )
    with factory() as s:
        assert "limits" not in (s.get(SendingAccount, acc_id).config or {})


def test_members_cannot_pause(member_client, factory) -> None:
    acc_id = _linkedin(factory)
    r = member_client.post("/accounts/pause", data=LI)
    assert r.status_code in (302, 303, 403)
    with factory() as s:
        assert s.get(SendingAccount, acc_id).status == "active"
