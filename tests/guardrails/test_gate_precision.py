"""Fixes found by the Copywriter build: legitimate messages must not be blocked, while the guardrails hold."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from paralax.domain import checklist
from paralax.domain.evidence import extract_numbers, number_matches

pytestmark = pytest.mark.guardrail


def _m(text: str):
    return extract_numbers(text)[0]


def test_unrecognised_word_is_not_a_unit() -> None:
    m = _m("We enquired at 40 UAE dealers last week")
    assert (m.value, m.unit) == (40.0, "")
    assert number_matches(m, 40, "") and number_matches(m, 40, "dealers")
    assert not number_matches(m, 41, "")


def test_digits_in_links_emails_and_phones_are_not_claims() -> None:
    text = (
        "Your report: https://r.paralax.ai/rep/2026/115 . Write to ali.2@paralax.ai or call +971 50 123 4567."
    )
    assert extract_numbers(text) == []


def test_over_under_about_qualifiers() -> None:
    over = _m("your first reply came over 5 hours later")
    assert over.qualifier == ">="
    assert number_matches(over, 5.3, "hours") and number_matches(over, 330, "minutes")
    assert not number_matches(over, 4.5, "hours")  # the evidence must support "over"
    under = _m("we answer in under 2 minutes")
    assert (
        under.qualifier == "<="
        and number_matches(under, 2, "minutes")
        and not number_matches(under, 3, "minutes")
    )
    about = _m("about 2 hours")
    assert number_matches(about, 2.15, "hours") and not number_matches(about, 2.5, "hours")


def test_honorific_greeting_is_the_recipient() -> None:
    ctx = checklist.ContentContext(
        body="Hi Dr. Leila, Ali from Paralax here. We timed your clinic's reply. Want the result?",
        channel="email",
        is_first_touch=True,
        recipient_first_name="Leila",
        company_name="Oasis Clinic",
    )
    assert "content:wrong_recipient_name" not in checklist.locked_content_blocks(ctx)
    ctx.recipient_first_name = "Huda"
    assert "content:wrong_recipient_name" in checklist.locked_content_blocks(ctx)


def test_company_name_followed_by_arabic_comma() -> None:
    assert checklist._contains_name(
        checklist._norm_body("قمنا بزيارة شركة الواحة، وقمنا بقياس"), "شركة الواحة"
    )


@pytest.mark.usefixtures("opt_out_required")
def test_arabic_message_needs_arabic_opt_out_but_not_english(session, clock) -> None:
    from tests.guardrails.builders import build_world

    w = build_world(session, clock, channel="email")
    w.message.language = "ar"
    arabic = "مرحبا فراس، علي من Paralax. استفسرنا لدى Acme Motors LLC كعميل. هل تريد معرفة النتيجة؟"

    def compliance_reasons(body: str) -> set[str]:
        w.set_body(body)
        return {b.reason for b in w.run().blocks if b.gate == "compliance"}

    with_ar = compliance_reasons(arabic + "\n\nللإلغاء، أرسل STOP.")
    assert "compliance:missing_opt_out" not in with_ar and "compliance:missing_arabic_opt_out" not in with_ar
    without = compliance_reasons(arabic)
    assert {"compliance:missing_opt_out", "compliance:missing_arabic_opt_out"} <= without
    english_only = compliance_reasons(arabic + "\n\nReply STOP to opt out.")
    assert "compliance:missing_arabic_opt_out" in english_only  # an Arabic message needs the Arabic line


def test_offer_number_never_backs_a_qualified_prospect_claim() -> None:
    from paralax.domain.evidence import AllowItem, check_evidence

    allow = [AllowItem(value=2, unit="minutes", source_field="offer", text="under 2 minutes")]
    now = datetime(2026, 11, 9, tzinfo=UTC)
    # "within 3 hours" about the prospects must not be 'supported' by our own "under 2 minutes"
    reasons = check_evidence(
        "Most dealers answered within 3 hours. We get that under 2 minutes.",
        [],
        {},
        allow,
        company_id="c1",
        now=now,
    )
    assert any("unsupported_number" in r and r.endswith(":3") for r in reasons)
    ok = check_evidence("We get that under 2 minutes.", [], {}, allow, company_id="c1", now=now)
    assert not any("unsupported_number" in r for r in ok)
