"""Account pool selection: headroom from adaptive volume, domain volume and platform limits; never a
resting/paused/banned account; a banned account's thread is never moved."""

from __future__ import annotations

from datetime import timedelta

import pytest

from paralax.db.models import (
    AccountPool,
    Campaign,
    CampaignCompany,
    Company,
    Lead,
    Message,
    Person,
    SendingAccount,
    SendingDomain,
    Thread,
)
from paralax.orchestrator.pools import choose_account, headroom


@pytest.fixture
def world(session):
    camp = Campaign(name="p")
    comp = Company(name="Acme", country="AE")
    session.add_all([camp, comp])
    session.flush()
    cc = CampaignCompany(campaign_id=camp.id, company_id=comp.id)
    person = Person(company_id=comp.id, full_name="Feras")
    session.add_all([cc, person])
    session.flush()
    lead = Lead(campaign_id=camp.id, person_id=person.id, campaign_company_id=cc.id)
    pool = AccountPool(channel="email", name="pool")
    session.add_all([lead, pool])
    session.flush()
    dom = SendingDomain(domain="getparalax.com", pool_id=pool.id, current_daily_volume=25)
    session.add(dom)
    session.flush()
    accs = [
        SendingAccount(
            pool_id=pool.id,
            domain_id=dom.id,
            channel="email",
            provider="fake",
            address=f"a{i}@getparalax.com",
            current_daily_volume=v,
        )
        for i, v in enumerate((10, 20))
    ]
    session.add_all(accs)
    session.flush()
    return {"lead": lead, "pool": pool, "dom": dom, "accs": accs}


def _sent(session, lead, acc, now, n):
    for _ in range(n):
        session.add(
            Message(lead_id=lead.id, channel="email", sending_account_id=acc.id, status="sent", sent_at=now)
        )
    session.flush()


def test_picks_most_headroom(session, clock, world) -> None:
    choice = choose_account(session, channel="email", lead_id=world["lead"].id, now=clock.now())
    assert choice.account.id == world["accs"][1].id and choice.headroom == 20


def test_headroom_shrinks_with_sends_and_domain_volume(session, clock, world) -> None:
    a0, a1 = world["accs"]
    _sent(session, world["lead"], a1, clock.now(), 18)
    assert headroom(session, a1, clock.now()) == 2
    assert headroom(session, a0, clock.now()) == 7  # domain 25 − 18 used by its sibling


def test_platform_limit_is_hard(session, clock, world) -> None:
    a1 = world["accs"][1]
    a1.platform_limit = {"daily": 3}
    assert headroom(session, a1, clock.now()) == 3


@pytest.mark.parametrize("status", ["resting", "paused", "suspended", "banned", "retired"])
def test_unusable_statuses_get_no_capacity(session, clock, world, status) -> None:
    a1 = world["accs"][1]
    a1.status = status
    assert headroom(session, a1, clock.now()) == 0


def test_rested_until_and_pool_review(session, clock, world) -> None:
    a1 = world["accs"][1]
    a1.rested_until = clock.now() + timedelta(hours=2)
    assert headroom(session, a1, clock.now()) == 0
    world["pool"].status = "paused_for_review"
    assert choose_account(session, channel="email", lead_id=world["lead"].id, now=clock.now()) is None


def test_banned_account_thread_is_never_moved(session, clock, world) -> None:
    a0 = world["accs"][0]
    session.add(
        Thread(lead_id=world["lead"].id, channel="email", sending_account_id=a0.id, provider_thread_id="t1")
    )
    a0.status = "banned"
    session.flush()
    assert choose_account(session, channel="email", lead_id=world["lead"].id, now=clock.now()) is None


def test_thread_continuity_keeps_the_same_account(session, clock, world) -> None:
    a0 = world["accs"][0]
    session.add(
        Thread(lead_id=world["lead"].id, channel="email", sending_account_id=a0.id, provider_thread_id="t1")
    )
    session.flush()
    assert (
        choose_account(session, channel="email", lead_id=world["lead"].id, now=clock.now()).account.id
        == a0.id
    )


# ------------------------------------------------------------------ CO-017 (12 Nov alignment audit)


def _msg(session, world, acc, *, first: bool = True, thread_id=None):
    m = Message(
        lead_id=world["lead"].id,
        channel="email",
        direction="out",
        status="approved",
        is_first_touch=first,
        sending_account_id=acc.id,
        thread_id=thread_id,
    )
    session.add(m)
    session.flush()
    return m


def _factory_for(session):
    from contextlib import contextmanager

    @contextmanager
    def factory():
        yield session

    return factory


def test_a_rested_accounts_first_touch_moves_to_a_healthy_account(session, clock, world) -> None:
    from sqlalchemy import select

    from paralax.db.models import Event
    from paralax.orchestrator.sends import _assign_account

    a0, a1 = world["accs"]
    a0.rested_until = clock.now() + timedelta(days=1)
    m = _msg(session, world, a0)
    assert _assign_account(_factory_for(session), m.id, clock) is True
    assert m.sending_account_id == a1.id
    ev = session.scalars(select(Event).where(Event.type == "message.account_released")).one()
    assert ev.payload == {"from_account_id": a0.id, "reason": "resting"}


def test_a_message_in_an_existing_chat_never_hops(session, clock, world) -> None:
    from paralax.orchestrator.sends import _assign_account

    a0, _a1 = world["accs"]
    t = Thread(lead_id=world["lead"].id, channel="email", sending_account_id=a0.id)
    session.add(t)
    session.flush()
    a0.status = "paused"
    m = _msg(session, world, a0, first=False, thread_id=t.id)
    assert _assign_account(_factory_for(session), m.id, clock) is True
    assert m.sending_account_id == a0.id  # waits on its own account; the health gate holds it


def test_a_healthy_pinned_account_is_kept(session, clock, world) -> None:
    from paralax.orchestrator.sends import _assign_account

    a0, _a1 = world["accs"]
    m = _msg(session, world, a0)
    assert _assign_account(_factory_for(session), m.id, clock) is True
    assert m.sending_account_id == a0.id


def test_a_resting_accounts_thread_waits_instead_of_hopping(session, clock, world) -> None:
    """CO-014: the follow-up waits for its thread's account; it does not move to another account."""
    a0, _a1 = world["accs"]
    session.add(Thread(lead_id=world["lead"].id, channel="email", sending_account_id=a0.id))
    a0.rested_until = clock.now() + timedelta(hours=48)
    session.flush()
    assert choose_account(session, channel="email", lead_id=world["lead"].id, now=clock.now()) is None
    a0.rested_until = None
    session.flush()
    assert (
        choose_account(session, channel="email", lead_id=world["lead"].id, now=clock.now()).account.id
        == a0.id
    )
