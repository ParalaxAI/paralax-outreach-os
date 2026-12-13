"""Guardrails for email deliverability: a real email never leaves from a domain without SPF, DKIM and DMARC,
and an email that reads like spam is blocked (the Copywriter rewrites it first). Each test starts from the
compliant first-touch email of ``build_world`` and changes one thing."""

from __future__ import annotations

from datetime import timedelta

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


# ---- the inbox itself: main domain, warm-up, honest sender (CO-020, CO-024, CO-021) -----------------------


def test_main_domain_never_sends(w):
    w.account.address = "ronit@paralaxai.com"
    assert_blocked(w.run(), "health", "health:never_send_from_this_domain")


def test_subdomain_of_main_domain_never_sends(w):
    w.account.address = "ronit@mail.paralaxai.com"
    assert_blocked(w.run(), "health", "health:never_send_from_this_domain")


def test_inbox_still_warming_up_sends_nothing(w):
    w.account.config = {"cold_sends_from": (w.now.date() + timedelta(days=3)).isoformat()}
    assert_blocked(w.run(), "health", "health:email_warming_up_until:")


def test_inbox_sends_once_warm_up_date_arrives(w):
    w.account.config = {"cold_sends_from": w.now.date().isoformat()}
    assert_passes(w.run())


def test_email_must_be_signed_by_the_inbox_owner(w):
    w.account.display_name = "Aliasger Bhanpurawala"  # the draft is signed "Ronit, Paralax"
    assert_blocked(w.run(), "compliance", "compliance:sender_name_missing")


def test_email_signed_by_the_inbox_owner_passes(w):
    w.account.display_name = "Aliasger Bhanpurawala"
    w.set_body(BODY.replace("Ronit, Paralax", "Aliasger, Paralax"))
    assert_passes(w.run())


def test_main_domain_and_warming_inboxes_get_no_capacity(w):
    from paralax.orchestrator.pools import headroom

    assert headroom(w.session, w.account, w.now) > 0
    w.account.config = {"cold_sends_from": (w.now.date() + timedelta(days=1)).isoformat()}
    assert headroom(w.session, w.account, w.now) == 0
    w.account.config = {}
    w.account.address = "ronit@paralaxai.com"
    assert headroom(w.session, w.account, w.now) == 0


@pytest.mark.parametrize("provider", ["fake", "seed"])
def test_test_sender_never_sends_on_the_server(w, monkeypatch, provider):
    from paralax.orchestrator.pools import headroom

    w.account.provider = provider
    monkeypatch.setenv("PARALAX_ENV", "prod")
    assert_blocked(w.run(), "health", "health:test_sender_on_server")
    assert headroom(w.session, w.account, w.now) == 0


def test_test_sender_still_works_off_the_server(w):
    w.account.provider = "fake"
    assert_passes(w.run())


def test_friday_afternoon_first_email_is_blocked(w):
    from datetime import UTC, datetime

    w.clock.set(datetime(2026, 11, 13, 8, 0, tzinfo=UTC))  # Friday 12:00 Dubai
    assert_blocked(w.run(), "compliance", "compliance:outside_allowed_hours")


def test_friday_morning_first_email_passes(w):
    from datetime import UTC, datetime

    w.clock.set(datetime(2026, 11, 13, 7, 0, tzinfo=UTC))  # Friday 11:00 Dubai
    assert_passes(w.run())


def test_friday_cut_off_reschedules_to_monday() -> None:
    from datetime import UTC, datetime

    from paralax.compliance.uae import UAEPack
    from paralax.orchestrator.sends import _next_allowed

    nxt = _next_allowed(UAEPack(), datetime(2026, 11, 13, 8, 0, tzinfo=UTC))  # Friday 12:00 Dubai
    assert nxt is not None and nxt.astimezone(UAEPack()._tz).weekday() == 0  # Monday
    reply = _next_allowed(UAEPack(), datetime(2026, 11, 13, 8, 0, tzinfo=UTC), is_reply=True)
    assert reply is not None and reply.astimezone(UAEPack()._tz).weekday() == 4  # replies keep Friday


# ---- inbox volumes are the account's own settings (owner, 12 Dec 2026) ----------------------------------


def _limits(w, **values):  # type: ignore[no-untyped-def]
    w.account.config = {**(w.account.config or {}), "limits": values}


def test_inbox_above_50_saves_with_a_warning():
    from datetime import date

    from paralax.services.email_inboxes import check_form

    form = check_form(
        {
            "address": "ali@paralax.si",
            "sender_name": "Aliasger Bhanpurawala",
            "secret_ref": "INBOX_ALI_PASSWORD",
            "start_per_day": "80",
            "max_per_day": "80",
        },
        today=date(2026, 12, 14),
    )
    assert form.ok, form.errors
    assert (form.values["start_per_day"], form.values["max_per_day"]) == (80, 80)
    assert form.warnings and "50" in form.warnings[0]
    assert not check_form({"max_per_day": "50"}, today=date(2026, 12, 14)).warnings
    assert "max_per_day" in check_form({"max_per_day": "0"}, today=date(2026, 12, 14)).errors


def test_inbox_daily_figure_is_the_lower_of_daily_actions_and_per_inbox(w):
    from paralax.orchestrator.pools import headroom

    _limits(w, daily_actions=40, email_per_inbox_per_day=3)
    for _ in range(3):
        w.add_sent()
    assert headroom(w.session, w.account, w.now) == 0
    assert_blocked(w.run(), "health", "health:daily_volume_exhausted")
    _limits(w, daily_actions=3, email_per_inbox_per_day=40)
    assert headroom(w.session, w.account, w.now) == 0
    _limits(w, daily_actions=40, email_per_inbox_per_day=40)
    assert headroom(w.session, w.account, w.now) == 37
    assert_passes(w.run())
    _limits(w, email_per_inbox_per_day=60)  # only one set: it decides (the daily volume is 25)
    assert headroom(w.session, w.account, w.now) == 57
    _limits(w, daily_actions=2)
    assert headroom(w.session, w.account, w.now) == 0


def test_domain_cap_is_the_sum_of_its_inboxes(w):
    from paralax.orchestrator.pools import headroom
    from paralax.services.email_inboxes import domain_cap

    dom = _real_smtp(w, spf_ok=True, dkim_ok=True, dmarc_ok=True)
    dom.current_daily_volume = 2
    for _ in range(2):
        w.add_sent()
    assert domain_cap(w.session, dom, w.now) == 2  # unset: the domain's own volume, as today
    assert_blocked(w.run(), "health", "health:domain_daily_volume_exhausted")
    assert headroom(w.session, w.account, w.now) == 0
    _limits(w, email_per_inbox_per_day=60)
    assert domain_cap(w.session, dom, w.now) == 60
    assert_passes(w.run())
    assert headroom(w.session, w.account, w.now) == 58  # the inbox's own 60 a day, 2 used


def test_full_sending_inbox_gets_capacity_before_its_warm_up_date(w):
    from paralax.orchestrator.pools import headroom

    w.account.config = {"cold_sends_from": (w.now.date() + timedelta(days=3)).isoformat()}
    assert headroom(w.session, w.account, w.now) == 0
    _limits(w, mode="full")
    assert headroom(w.session, w.account, w.now) == 25
    assert_passes(w.run())


def _form_added_inbox(w):  # type: ignore[no-untyped-def]
    """An inbox connected through the 'Connect an email inbox' form (``add_inbox``), carrying the message."""
    from paralax.services.email_inboxes import add_inbox, check_form

    form = check_form(
        {"address": "ronit@paralax-out.com", "sender_name": "Ronit Pahuja",
         "secret_ref": "INBOX_RONIT_PASSWORD", "cold_sends_from": w.now.date().isoformat()},
        today=w.now.date(),
    )  # fmt: skip
    acc = add_inbox(w.session, form, clock=w.clock)
    dom = w.session.get(SendingDomain, acc.domain_id)
    dom.spf_ok = dom.dkim_ok = dom.dmarc_ok = True
    w.message.sending_account_id = acc.id
    w.thread.sending_account_id = acc.id
    w.session.flush()
    return acc


def test_owner_figure_above_50_lifts_a_form_added_inbox(w):
    """The form's 'most per day' (``platform_limit.daily`` = 50) is our own figure, not a provider's: it holds
    an inbox with nothing set, as today, and gives way to the owner's emails per inbox a day (12 Dec 2026)."""
    from paralax.orchestrator.pools import headroom

    acc = _form_added_inbox(w)
    assert acc.platform_limit == {"daily": 50} and acc.current_daily_volume == 50
    for i in range(50):
        w.add_sent(account=acc, lead=w.other_lead, body=f"Note {i}, a different wording.")
    report = w.run()
    assert not report.allowed  # unset: blocked at 50, as today
    assert "health:platform_daily_limit" in report.reasons("health")
    assert headroom(w.session, acc, w.now) == 0
    acc.config = {**acc.config, "limits": {"email_per_inbox_per_day": 80}}
    w.session.flush()
    assert_passes(w.run())  # the 51st send today
    assert headroom(w.session, acc, w.now) == 30
