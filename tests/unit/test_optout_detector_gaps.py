"""The opt-out detector gaps found by the Conversation Manager test set on 10 Nov 2026 (its CHANGELOG, open
point 3): the missed forms now fire, the negated Arabic "stop" no longer does, and ordinary uses of
stop/remove stay quiet."""

from __future__ import annotations

import pytest

from paralax.domain.optout import detect_inbound_opt_out

pytestmark = pytest.mark.guardrail


@pytest.mark.parametrize(
    "text",
    [
        "Please remove my number from your list",
        "remove my details please",
        "delete my number",
        "take my number off your list",
        "احذف رقمي لو سمحت",
        "امسح رقمي",
        "شيلوا رقمي من عندكم",
        "شيل رقمي",
        "Stop. Who is this?",
        "STOP. who are you",
        "This is spam. Reported.",
        "this is spam",
        "Reported.",
        "I have blocked you",
        "I will report this number to TDRA",
        "Pls stop, ما ابي رسايل",
        "ما ابي رسايل",
        "لا ترسلون لي شي",
        "لا تراسلونا",
        "وقفوا الرسايل",
        "no more messages please",
    ],
)
def test_detects_the_10_nov_gaps(text: str) -> None:
    assert detect_inbound_opt_out(text)


@pytest.mark.parametrize(
    "text",
    [
        "الشغل عندنا ما توقف طول رمضان، ارسل التقرير",
        "الشغل ما توقف",
        "Please stop by our showroom on Sheikh Zayed Road, we can talk there",
        "Can you remove the price column from the report before you send it?",
        "ممكن تشيل اسم الشركة من التقرير؟",
        "I'll stop you right there - we handle every enquiry within 5 minutes.",
        "yes please send. also please remove my colleague ahmed from your emails, he left the company",
        "I reported the issue to our IT team",
        "Who gave you my number?",
        "Is this a bot?",
        "مب مهتم، مشكور",
        "Not interested, thanks",
        "please stop by tomorrow at 10",
        "Thank you for contacting Al Noor Motors! Our team will get back to you shortly.",
    ],
)
def test_no_false_positive(text: str) -> None:
    assert not detect_inbound_opt_out(text)
