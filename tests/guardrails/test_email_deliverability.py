"""Guardrails for email deliverability: a real email never leaves from a domain without SPF, DKIM and DMARC,
and an email that reads like spam is blocked (the Copywriter rewrites it first). Each test starts from the
compliant first-touch email of ``build_world`` and changes one thing."""

from __future__ import annotations

import pytest

from paralax.db.models import Policy, SendingDomain
from tests.guardrails.builders import BODY, assert_blocked, assert_passes, build_world

pytestmark = pytest.mark.guardrail


@pytest.fixture
def w(session, clock):
    return build_world(session, clock, channel="email")


def _real_smtp(w, **flags):  # type: ignore[no-untyped-def]
    w.account.provider = "own_smtp"
    dom = SendingDomain(domain="paralax-mail.com", pool_id=w.pool.id, current_daily_volume=25, **flags)
    w.session.add(dom)
    w.session.flush()
    w.account.domain_id = dom.id
    return dom


# ---- domain authentication (CO-022) ----------------------------------------------------------------


def test_real_smtp_send_needs_its_domain_set_up(w):
    w.account.provider = "own_smtp"
    assert_blocked(w.run(), "health", "health:email_domain_not_set_up")


@pytest.mark.parametrize("missing", ["spf", "dkim", "dmarc"])
def test_real_smtp_send_blocked_when_a_record_is_missing(w, missing):
    flags = {"spf_ok": True, "dkim_ok": True, "dmarc_ok": True, f"{missing}_ok": False}
    _real_smtp(w, **flags)
    assert_blocked(w.run(), "health", f"health:email_auth:{missing}")


def test_real_smtp_send_passes_with_all_three_records(w):
    _real_smtp(w, spf_ok=True, dkim_ok=True, dmarc_ok=True)
    assert_passes(w.run())


def test_domain_found_by_address_when_not_linked(w):
    dom = _real_smtp(w, spf_ok=True, dkim_ok=True, dmarc_ok=True)
    w.account.domain_id = None
    assert dom.domain == w.account.address.split("@")[1]
    assert_passes(w.run())


def test_fake_sender_is_not_checked(w):
    assert w.account.provider == "fake"
    assert_passes(w.run())


# ---- spam signals in the content (Gate 6) ----------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda w: w.set_body(BODY.replace("Want to see", "Click here for a free audit. Want to see")),
         "content:spam:phrase:click here"),
        (lambda w: w.set_body(BODY.replace("mystery-shopped", "MYSTERY-SHOPPED")), "content:spam:shouting"),
        (lambda w: w.set_body(BODY.replace("dealers?", "dealers?!")), "content:spam:exclamation_marks"),
        (lambda w: w.set_body(BODY.replace("Acme Motors last", "Acme\u200b Motors last")),
         "content:spam:hidden_characters"),
        (lambda w: setattr(w.message, "subject", "Re: Acme Motors"), "content:spam:subject_fake_reply"),
        (lambda w: setattr(w.message, "subject", "Acme Motors!"), "content:spam:subject_exclamation"),
    ],
)
def test_spam_signals_block_an_email(w, change, reason):
    change(w)
    assert_blocked(w.run(), "content", reason)


def test_spam_signals_apply_to_email_only(session, clock):
    wa = build_world(session, clock, channel="whatsapp")
    wa.set_body(BODY.replace("mystery-shopped", "MYSTERY-SHOPPED"))
    assert_passes(wa.run())


def test_spam_signals_can_be_switched_off_by_an_approved_policy(w):
    w.set_body(BODY.replace("mystery-shopped", "MYSTERY-SHOPPED"))
    w.session.add(Policy(campaign_id=w.campaign.id, default_key="content.spam_signals", value=False))
    assert_passes(w.run())
