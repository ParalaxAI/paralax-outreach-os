"""One-number testing (owner, 10 Nov 2026): the owner's single connected number is the mystery-shop number.
- real enquiries to real companies run only when the campaign's mystery-shop pilot switch is on (capped);
- the sandbox may still deliver redirected messages to the owner's own phone from that number;
- the number may check numbers on WhatsApp when it is the only one;
- mystery-shop chats older than the retention window lose their text."""

from __future__ import annotations

from datetime import UTC, timedelta

import pytest
from sqlalchemy import select

from paralax.db.models import ResearchEnquiry
from paralax.orchestrator import owner_test, sandbox
from paralax.orchestrator.whatsapp_checks import checker_candidates, checker_config
from paralax.services import ops
from paralax.services.campaign_options import set_options
from paralax.services.retention import run_retention
from tests.agents.proxy_researcher.ms_world import build_ms_world

pytestmark = pytest.mark.guardrail


def test_held_blocks_real_enquiries_until_the_campaign_pilot_switch_is_on(
    session, tmp_path, monkeypatch
) -> None:
    from paralax.storage.blobs import BlobStore

    monkeypatch.setattr("paralax.agents.proxy_researcher.persist.default_store", lambda: BlobStore(tmp_path))
    w = build_ms_world(session)
    ops.set_go_live_hold(session, held=True, user=None, clock=w.clock)
    got = w.start()
    assert got.status == "deferred" and got.rule == "go-live" and "pilot" in got.reason
    set_options(
        session, session.get(type(w.campaign), w.campaign.id), {"mystery_shop_pilot": True}, user_id="u"
    )
    assert w.start().status == "started"  # held, but the owner allowed the capped pilot for this campaign


def test_only_number_delivers_sandbox_messages_and_checks_numbers(session) -> None:
    from paralax.db.models import Message
    from paralax.orchestrator import pools

    w = build_ms_world(session)  # one number, role mystery_shop only
    w.account.created_at = w.clock.now() - timedelta(days=3)  # not freshly connected (CF-026)
    assert checker_candidates(session, w.clock.now(), checker_config()) == []  # live: the locked rule holds
    ops.set_go_live_hold(session, held=True, user=None, clock=w.clock)
    sandbox.set_test_number("+971507778888")
    try:
        assert [a.id for a in checker_candidates(session, w.clock.now(), checker_config())] == [w.account.id]
        assert pools.headroom(session, w.account, w.clock.now()) > 0  # the planner may use it for the sandbox
        # the gate lets the sandbox's redirected message through on the mystery-shop number
        from paralax.orchestrator.gates import health
        from paralax.orchestrator.gates.base import SendContext

        msg = Message(channel="whatsapp", direction="out", body="x", lead_id=None)
        ctx = SendContext(
            message=msg,
            now=w.clock.now(),
            session=session,
            sending_account=w.account,
            pool=w.pool,
            campaign=w.campaign,
        )
        reasons = [b.reason for b in health.check(ctx)]
        assert "health:mystery_shop_number" not in reasons and "health:account_not_for_sending" not in reasons
    finally:
        sandbox.set_test_number(None)


def test_mystery_shop_chats_lose_their_text_after_the_window(session, tmp_path, monkeypatch) -> None:
    from paralax.storage.blobs import BlobStore

    monkeypatch.setattr("paralax.agents.proxy_researcher.persist.default_store", lambda: BlobStore(tmp_path))
    w = build_ms_world(session)
    assert w.start().status == "started"
    w.reply("Yes available. Our manager will call you.", after=timedelta(minutes=5))
    e = session.scalars(select(ResearchEnquiry)).one()
    e.status, e.closed_at = "closed", w.clock.now()
    session.flush()
    dry = run_retention(session, clock=w.clock, dry_run=True)
    assert dry.enquiries == []  # too recent
    w.clock.set(w.clock.now().astimezone(UTC) + timedelta(days=200))
    dry = run_retention(session, clock=w.clock, dry_run=True)
    assert dry.enquiries == [e.id] and any(r.get("text") for r in e.transcript)  # dry run changes nothing
    res = run_retention(session, clock=w.clock)
    assert res.enquiries_erased == [e.id]
    assert all(r.get("erased") and "text" not in r for r in e.transcript) and e.extra["transcript_erased_at"]
    assert run_retention(session, clock=w.clock).enquiries_erased == []  # once
    assert owner_test.MAX_PER_DAY  # (imports kept honest)


def test_owner_can_raise_the_pilot_cap_and_it_is_logged(session, tmp_path, monkeypatch) -> None:
    from paralax.db.models import Event
    from paralax.services.campaign_options import pilot_cap, set_pilot_cap
    from paralax.storage.blobs import BlobStore
    from tests.agents.proxy_researcher.ms_world import add_company

    monkeypatch.setattr("paralax.agents.proxy_researcher.persist.default_store", lambda: BlobStore(tmp_path))
    w = build_ms_world(session)
    assert pilot_cap(w.campaign) is None
    set_pilot_cap(session, w.campaign, 6, user_id="owner", clock=w.clock)
    assert pilot_cap(w.campaign) == 6
    ev = session.scalars(select(Event).where(Event.type == "campaign.pilot_cap_changed")).one()
    assert ev.payload == {"from": None, "to": 6}
    with pytest.raises(ValueError):
        set_pilot_cap(session, w.campaign, 0, user_id="owner", clock=w.clock)
    with pytest.raises(ValueError):
        set_pilot_cap(session, w.campaign, 500, user_id="owner", clock=w.clock)
    assert w.start().status == "started"
    for i in range(5):  # the default would stop at 5; the raised cap allows a sixth
        cc = add_company(w, f"Cap Motors {i}", f"+97150666000{i}")
        w.clock.set(w.clock.now() + timedelta(minutes=10))
        assert w.start(cc).status == "started", i
    seventh = add_company(w, "Cap Motors Seven", "+971506660099")
    w.clock.set(w.clock.now() + timedelta(minutes=10))
    got = w.start(seventh)
    assert got.status == "deferred" and "mystery-pilot" in got.reason


def _imported_world(session, tmp_path, monkeypatch, *, public: bool):
    """A dealer whose WhatsApp number came from the owner's list: unverified, published only if attested."""
    from paralax.db.models import ContactPoint
    from paralax.storage.blobs import BlobStore

    monkeypatch.setattr("paralax.agents.proxy_researcher.persist.default_store", lambda: BlobStore(tmp_path))
    w = build_ms_world(session)
    w.cp.verification, w.cp.publicly_listed = "unverified", public  # as the importer stores it
    w.account.created_at = w.clock.now() - timedelta(days=3)  # not freshly connected (CF-026)
    ops.set_go_live_hold(session, held=True, user=None, clock=w.clock)
    set_options(
        session, session.get(type(w.campaign), w.campaign.id), {"mystery_shop_pilot": True}, user_id="u"
    )
    assert session.get(ContactPoint, w.cp.id).verification == "unverified"
    return w


def test_imported_dealer_number_is_checked_on_whatsapp_then_the_enquiry_goes(
    session, tmp_path, monkeypatch
) -> None:
    sandbox.set_test_number("+971507778888")
    try:
        w = _imported_world(session, tmp_path, monkeypatch, public=True)
        assert w.start().status == "started"
        assert w.cp.verification == "verified" and w.cp.verifier
    finally:
        sandbox.set_test_number(None)


def test_imported_dealer_numbers_not_attested_as_published_are_not_used(
    session, tmp_path, monkeypatch
) -> None:
    sandbox.set_test_number("+971507778888")
    try:
        w = _imported_world(session, tmp_path, monkeypatch, public=False)
        got = w.start()
        assert got.status == "skipped" and "--numbers-public" in got.reason
        assert w.cp.verification == "unverified"  # nothing was checked or sent
    finally:
        sandbox.set_test_number(None)
