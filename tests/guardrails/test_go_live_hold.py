"""The go-live hold (owner, 10 Nov 2026): a campaign runs in testing mode (research, drafts, approvals)
but no message or mystery-shop enquiry reaches a real company until an admin switches on Go live on Home.
Tests to the owner's own test number still go."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import select

from paralax.db.models import ResearchEnquiry, SendingAccount, User
from paralax.orchestrator import owner_test
from paralax.services import ops
from tests.agents.proxy_researcher.ms_world import build_ms_world

pytestmark = pytest.mark.guardrail


def _admin(session, role="admin"):
    u = User(name="Ronit", email=f"{role}@paralax.test", password_hash="x", role=role)  # noqa: S106
    session.add(u)
    session.flush()
    return u


def test_mystery_shop_enquiry_waits_while_held_and_goes_once_live(session, tmp_path, monkeypatch) -> None:
    from paralax.storage.blobs import BlobStore

    monkeypatch.setattr(
        "paralax.agents.proxy_researcher.persist.default_store", lambda: BlobStore(tmp_path / "b")
    )
    w = build_ms_world(session)
    ops.set_go_live_hold(session, held=True, user=None, actor="cli", clock=w.clock)
    got = w.start()
    assert got.status == "deferred" and got.rule == "go-live" and "not live yet" in got.reason
    assert session.scalars(select(ResearchEnquiry)).first() is None and w.fake.chats == {}
    ops.set_go_live_hold(session, held=False, user=_admin(session), clock=w.clock)
    assert w.start().status == "started"


def test_owner_test_still_goes_while_held(session) -> None:
    w = build_ms_world(session)
    out = SendingAccount(
        pool_id=w.pool.id,
        channel="whatsapp",
        provider="fake",
        address="+971500000011",
        provider_account_ref="paralax-out-1",
        config={"roles": ["send"]},
        status="active",
    )
    session.add(out)
    session.flush()
    w.fake.add_account("paralax-out-1")
    ops.set_go_live_hold(session, held=True, user=None, clock=w.clock)
    got = owner_test.send(
        session,
        kind="outreach",
        settings=SimpleNamespace(owner_test_whatsapp="+971507778888"),
        clock=w.clock,
        sender=w.fake,
    )
    assert got["to"] == "…8888"


def test_only_an_admin_can_go_live(session, clock) -> None:
    ops.set_go_live_hold(session, held=True, user=None, clock=clock)
    with pytest.raises(PermissionError):
        ops.set_go_live_hold(session, held=False, user=None, clock=clock)
    with pytest.raises(PermissionError):
        ops.set_go_live_hold(session, held=False, user=_admin(session, "member"), clock=clock)
    assert ops.is_held(session)
