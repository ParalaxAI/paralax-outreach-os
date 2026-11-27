"""Email deliverability pieces: spam signals, the SPF/DKIM/DMARC lookup, and the message format."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from paralax.adapters.capabilities.email_sender import OutboundEmail
from paralax.adapters.impl.email_smtp import build_message
from paralax.domain.checklist import ContentContext, default_content_blocks
from paralax.domain.spam_signals import email_spam_signals, explain
from paralax.services import email_auth, unsubscribe

# ---- spam signals ---------------------------------------------------------------------------------


def test_clean_cold_email_has_no_signals() -> None:
    body = "Hi Ali, your team took 4 hours to answer our UAE enquiry. Worth a look at how others do it?"
    assert email_spam_signals("reply time at Acme", body, is_first_touch=True) == []


@pytest.mark.parametrize(
    ("subject", "body", "expected"),
    [
        ("RE: your enquiry", "Hi.", "content:spam:subject_fake_reply"),
        ("Fwd: hello", "Hi.", "content:spam:subject_fake_reply"),
        ("AMAZING offer for you", "Hi.", "content:spam:subject_shouting"),
        ("hello!", "Hi.", "content:spam:subject_exclamation"),
        ("hello \U0001f680", "Hi.", "content:spam:subject_emoji"),
        ("hi", "This is AMAZING value.", "content:spam:shouting"),
        ("hi", "Great! Really great!", "content:spam:exclamation_marks"),
        ("hi", "Wow!! ok", "content:spam:exclamation_marks"),
        ("hi", "Get a free audit today.", "content:spam:phrase:free audit"),
        ("hi", "It is risk-free.", "content:spam:phrase:risk-free"),
        ("hi", "See bit.ly/abc for more.", "content:spam:link_shortener"),
        ("hi", "See https://a.com and https://b.com", "content:spam:too_many_links"),
        ("hi", "Save $$$ now.", "content:spam:money_hype"),
        ("hi", "Hidden\u200bspace.", "content:spam:hidden_characters"),
        ("hi", "Nice \U0001f600", "content:spam:emoji"),
    ],
)
def test_each_signal(subject: str, body: str, expected: str) -> None:
    assert expected in email_spam_signals(subject, body, is_first_touch=True)


def test_normal_words_are_not_flagged() -> None:
    body = (
        "Congratulations on the new Free Zone licence, Ali. Your CEO said the UAE team grew. "
        "Feel like comparing reply times?"
    )
    assert email_spam_signals("new licence", body, is_first_touch=True) == []


def test_names_in_capitals_are_not_shouting() -> None:
    body = "Hi Ali, AL FUTTAIM MOTORS took 4 hours to reply. Worth comparing?"
    assert email_spam_signals("AL FUTTAIM MOTORS", body, is_first_touch=True) != []
    names = ["AL FUTTAIM MOTORS"]
    assert email_spam_signals("AL FUTTAIM MOTORS", body, is_first_touch=True, names=names) == []


def test_follow_up_may_say_re() -> None:
    assert "content:spam:subject_fake_reply" not in email_spam_signals("Re: hi", "Hi.", is_first_touch=False)


def test_replies_get_only_the_hard_signals() -> None:
    body = "GREAT!! Click here bit.ly/x \u200b"
    out = email_spam_signals("Re: hi", body, is_first_touch=False, is_reply=True)
    assert sorted(out) == ["content:spam:hidden_characters", "content:spam:link_shortener"]


def test_every_signal_is_explained() -> None:
    for code in ("content:spam:shouting", "content:spam:phrase:click here", "content:spam:link_shortener"):
        assert explain(code)


def test_checklist_runs_signals_for_email_only_and_ignores_our_opt_out_line() -> None:
    body = "Hi Ali, your team took 4 hours to reply. Worth a look?\n\nReply STOP to opt out."
    email = ContentContext(body=body, channel="email", is_first_touch=True, subject="reply time")
    assert not [r for r in default_content_blocks(email) if r.startswith("content:spam:")]
    loud = ContentContext(body="AMAZING results?", channel="email", is_first_touch=True, subject="x")
    assert "content:spam:shouting" in default_content_blocks(loud)
    chat = ContentContext(body="AMAZING results?", channel="whatsapp", is_first_touch=True)
    assert not [r for r in default_content_blocks(chat) if r.startswith("content:spam:")]
    assert not [
        r
        for r in default_content_blocks(loud, {"content.spam_signals": False})
        if r.startswith("content:spam:")
    ]


# ---- SPF / DKIM / DMARC ---------------------------------------------------------------------------


def _dns(records: dict[str, list[str]]):  # type: ignore[no-untyped-def]
    return lambda name: records.get(name, [])


GOOD = {
    "paralax-mail.com": ["v=spf1 include:_spf.google.com ~all", "google-site-verification=x"],
    "_dmarc.paralax-mail.com": ["v=DMARC1; p=none; rua=mailto:d@paralax-mail.com"],
    "google._domainkey.paralax-mail.com": ["v=DKIM1; k=rsa; p=MIIBIjANBg"],
}


def test_all_three_records_found() -> None:
    r = email_auth.check_domain("Paralax-Mail.com.", lookup=_dns(GOOD))
    assert r.ok and r.dkim_selector == "google" and r.dmarc_policy == "none" and r.problems == []


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"paralax-mail.com": []}, "spf:missing"),
        ({"paralax-mail.com": ["v=spf1 a ~all", "v=spf1 mx ~all"]}, "spf:more_than_one_record"),
        ({"paralax-mail.com": ["v=spf1 +all"]}, "spf:allows_anyone"),
        ({"_dmarc.paralax-mail.com": []}, "dmarc:missing"),
        ({"google._domainkey.paralax-mail.com": ["v=DKIM1; p="]}, "dkim:no_key_found"),
    ],
)
def test_each_record_problem(change: dict[str, list[str]], problem: str) -> None:
    r = email_auth.check_domain("paralax-mail.com", lookup=_dns({**GOOD, **change}))
    assert not r.ok and problem in r.problems


def test_configured_selector_is_the_only_one_tried() -> None:
    r = email_auth.check_domain("paralax-mail.com", selector="s1", lookup=_dns(GOOD))
    assert not r.dkim_ok and r.problems == ["dkim:no_key_for_selector:s1"]
    assert email_auth.problem_words("dkim:no_key_for_selector:s1") == "No DKIM key for selector 's1'"


def test_refresh_sets_flags_and_keeps_them_when_dns_is_down(session, clock) -> None:
    from paralax.db.models import AccountPool, Event, SendingDomain

    pool = AccountPool(channel="email", name="mail", status="active")
    session.add(pool)
    session.flush()
    dom = SendingDomain(domain="paralax-mail.com", pool_id=pool.id)
    session.add(dom)
    session.flush()
    res = email_auth.refresh_domains(session, clock=clock, lookup=_dns(GOOD))
    assert res == {"checked": 1, "failing": [], "dns_unavailable": []}
    assert dom.spf_ok and dom.dkim_ok and dom.dmarc_ok
    assert dom.reputation["dns_auth"]["dkim_selector"] == "google"
    assert session.query(Event).filter_by(type="sending_domain.auth_changed").count() == 1

    def down(name: str) -> list[str]:
        raise email_auth.DnsUnavailable(name)

    res = email_auth.refresh_domains(session, clock=clock, lookup=down)
    assert res["dns_unavailable"] == ["paralax-mail.com"] and dom.spf_ok and dom.dkim_ok and dom.dmarc_ok

    email_auth.refresh_domains(session, clock=clock, lookup=_dns({**GOOD, "_dmarc.paralax-mail.com": []}))
    assert not dom.dmarc_ok and dom.spf_ok


def test_daily_job_makes_no_lookups_in_tests(session, clock) -> None:
    from types import SimpleNamespace

    from paralax.db.models import Job
    from paralax.orchestrator.email_auth import handle_email_auth_check

    ctx = SimpleNamespace(session=session, clock=clock, settings=SimpleNamespace(paralax_env="test"))
    out = handle_email_auth_check(ctx, Job(kind="email.auth_check", payload={}, idempotency_key="x"))
    assert "skipped" in out


# ---- message format -------------------------------------------------------------------------------

NOW = datetime(2026, 11, 23, 9, tzinfo=UTC)


def _email(**kw) -> OutboundEmail:  # type: ignore[no-untyped-def]
    base = dict(
        message_id="m1",
        idempotency_key="k1",
        from_address="ronit@paralax-mail.com",
        from_name="Ronit",
        to_address="ali@acme.ae",
        subject="reply time at Acme",
        body_text="Hi Ali, worth a look?\n\nReply STOP to opt out.",
    )
    return OutboundEmail(**{**base, **kw})


def test_ascii_body_is_7bit_and_has_mailto_unsubscribe_only() -> None:
    msg, _ = build_message(_email(), now=NOW)
    assert msg["Content-Transfer-Encoding"] == "7bit"
    assert msg["List-Unsubscribe"] == "<mailto:ronit@paralax-mail.com?subject=unsubscribe>"
    assert msg["List-Unsubscribe-Post"] is None


def test_non_ascii_body_is_quoted_printable_not_base64() -> None:
    text = "Hi Ali, your team\u2019s reply \u2014 \u0645\u0631\u062d\u0628\u0627"
    msg, _ = build_message(_email(body_text=text), now=NOW)
    assert msg["Content-Transfer-Encoding"] == "quoted-printable"
    assert msg.get_content().startswith("Hi Ali, your team\u2019s reply")


def test_one_click_unsubscribe_headers() -> None:
    msg, _ = build_message(_email(unsubscribe_url="https://paralaxai.tech/u/m1.abc"), now=NOW)
    assert str(msg["List-Unsubscribe"]).replace("\n ", " ") == (
        "<https://paralaxai.tech/u/m1.abc>, <mailto:ronit@paralax-mail.com?subject=unsubscribe>"
    )
    assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"


@pytest.mark.parametrize("url", ["http://paralaxai.tech/u/x", "https://a.b/u/x>, <https://evil", ""])
def test_one_click_needs_a_clean_https_url(url: str) -> None:
    msg, _ = build_message(_email(unsubscribe_url=url), now=NOW)
    assert msg["List-Unsubscribe-Post"] is None


def test_callers_cannot_override_the_unsubscribe_headers() -> None:
    msg, _ = build_message(_email(headers={"List-Unsubscribe-Post": "nope"}), now=NOW)
    assert msg["List-Unsubscribe-Post"] is None


def test_unsubscribe_url_needs_https_public_address() -> None:
    from types import SimpleNamespace

    from pydantic import SecretStr

    s = SimpleNamespace(public_base_url="https://paralaxai.tech/", secret_key=SecretStr("k"))
    url = unsubscribe.unsubscribe_url(s, "m1")
    assert url is not None and url.startswith("https://paralaxai.tech/u/m1.")
    assert unsubscribe.read_token("k", url.rsplit("/", 1)[1]) == "m1"
    assert unsubscribe.read_token("other", url.rsplit("/", 1)[1]) is None
    assert unsubscribe.read_token("k", "m1.0000") is None
    plain = SimpleNamespace(public_base_url="http://x", secret_key=SecretStr("k"))
    assert unsubscribe.unsubscribe_url(plain, "m") is None
