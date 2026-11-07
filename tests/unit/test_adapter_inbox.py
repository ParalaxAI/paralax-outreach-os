"""Inbound email parsing (quotes, bounces, auto-replies) and the "our own threads only" matcher."""

from __future__ import annotations

from datetime import timedelta

import pytest

from paralax.adapters.capabilities.inbox import match_inbound, parse_inbound, strip_quoted
from tests.guardrails.builders import build_world
from tests.unit.inbox_fakes import LEAD, SENT_ID, dsn, ooo, reply

# ---------------------------------------------------------------- parsing


def test_reply_parsed() -> None:
    m = parse_inbound(reply(), uid=1)
    assert m.message_id == "<CAF00reply@mail.gmail.com>" and m.in_reply_to == SENT_ID
    assert m.from_address == LEAD and m.to_address == "ronit@paralax-mail.com"
    assert m.received_at.utcoffset().total_seconds() == 0 and m.received_at.hour == 8  # 12:30 +04:00
    assert m.text_body == "Yes, happy to talk next week."


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Sounds good.\n\n-----Original Message-----\nFrom: x\nhi", "Sounds good."),
        ("Thanks\n\nFrom: Ronit <r@p.com>\nSent: Monday\nTo: f@a.ae\nSubject: x\n\nold", "Thanks"),
        ("Yes\n> old line\n> older\n", "Yes"),
        ("نعم، تواصل معي\n\nفي الاثنين، 9 نوفمبر 2026، كتب Ronit <r@p.com>:\n> hi", "نعم، تواصل معي"),
        ("> only quoted text\n> nothing new", "> only quoted text\n> nothing new"),  # conservative: keep
        ("Line one\n>not a quote block because text follows\nreal text", None),
    ],
)
def test_strip_quoted(text, expected) -> None:
    out = strip_quoted(text)
    assert out == (expected if expected is not None else text.strip())


def test_out_of_office_detection() -> None:
    assert parse_inbound(ooo(), uid=1).auto_submitted
    plain_subject_only = reply(subject="Out of Office: back Monday", in_reply_to=None, references=None)
    assert parse_inbound(plain_subject_only, uid=2).auto_submitted
    assert parse_inbound(reply(extra="Auto-Submitted: no"), uid=3).auto_submitted is False
    assert parse_inbound(reply(extra="Precedence: bulk"), uid=4).auto_submitted


def test_dsn_bounce() -> None:
    m = parse_inbound(dsn(), uid=1)
    assert m.bounce and m.auto_submitted and m.bounce_recipient == LEAD and m.bounce_status == "5.1.1"
    assert m.original_message_id == SENT_ID and SENT_ID in m.references
    assert m.text_body == ""


def test_delayed_dsn_is_not_a_bounce() -> None:
    m = parse_inbound(dsn(action="delayed", status="4.4.7"), uid=1)
    assert not m.bounce and m.auto_submitted and m.bounce_recipient is None


def test_non_standard_bounce_heuristic() -> None:
    raw = (
        "From: postmaster@acmemotors.ae\r\nTo: ronit@paralax-mail.com\r\n"
        "Subject: Undeliverable: Acme Motors\r\n"
        "Date: Mon, 09 Nov 2026 08:05:00 +0000\r\n\r\n"
        "Delivery has failed to these recipients:\r\n\r\nferas@acmemotors.ae: 550 5.1.1 User unknown\r\n\r\n"
        f"Message-ID: {SENT_ID}\r\n"
    ).encode()
    m = parse_inbound(raw, uid=1)
    assert m.bounce and m.bounce_recipient == LEAD and m.original_message_id == SENT_ID


def test_html_only_reply_becomes_text() -> None:
    raw = (
        f"From: {LEAD}\r\nTo: ronit@paralax-mail.com\r\nSubject: Re: hi\r\nMIME-Version: 1.0\r\n"
        'Content-Type: text/html; charset="utf-8"\r\n\r\n'
        "<div>Call me <b>tomorrow</b></div><script>x()</script>"
    ).encode()
    assert parse_inbound(raw, uid=1).text_body == "Call me tomorrow"


# ---------------------------------------------------------------- matching: our own threads only


@pytest.fixture
def world(session, clock):
    w = build_world(session, clock, channel="email")
    w.message.status = "sent"
    w.message.sent_at = clock.now() - timedelta(hours=2)
    w.message.provider_message_id = SENT_ID
    session.flush()
    return w


def test_match_by_in_reply_to(world) -> None:
    got = match_inbound(world.session, parse_inbound(reply(), uid=1))
    assert got == (world.lead.id, world.thread.id)


def test_match_by_references_only(world) -> None:
    raw = reply(in_reply_to="<other@x>", references=f"<a@b> {SENT_ID}", frm="assistant@acmemotors.ae")
    assert match_inbound(world.session, parse_inbound(raw, uid=1)) == (world.lead.id, world.thread.id)


def test_match_by_contact_point_we_wrote_to(world) -> None:
    raw = reply(in_reply_to=None, references=None, subject="Re: your note")
    assert match_inbound(world.session, parse_inbound(raw, uid=1)) == (world.lead.id, world.thread.id)


def test_lead_address_we_never_wrote_to_is_ignored(world) -> None:
    world.message.sent_at = None
    world.message.status = "approved"
    world.message.provider_message_id = ""
    world.session.flush()
    raw = reply(in_reply_to=None, references=None)
    assert match_inbound(world.session, parse_inbound(raw, uid=1)) is None


def test_stranger_is_ignored(world) -> None:
    raw = reply(frm="random@spam.ae", in_reply_to="<unknown@x>", references=None)
    assert match_inbound(world.session, parse_inbound(raw, uid=1)) is None


def test_reply_quoting_an_inbound_id_is_not_matched(world) -> None:
    """Only OUTBOUND provider message ids count."""
    world.message.direction = "in"
    world.session.flush()
    raw = reply(frm="someone@else.ae")
    assert match_inbound(world.session, parse_inbound(raw, uid=1)) is None


def test_bounce_matched_via_original_message_id(world) -> None:
    assert match_inbound(world.session, parse_inbound(dsn(), uid=1)) == (world.lead.id, world.thread.id)


def test_bounce_matched_via_failed_recipient(world) -> None:
    raw = dsn(original_id="<not-ours@x>")
    assert match_inbound(world.session, parse_inbound(raw, uid=1)) == (world.lead.id, world.thread.id)


def test_erased_contact_point_never_matches(world, clock) -> None:
    world.cp.erased_at = clock.now()
    world.session.flush()
    raw = reply(in_reply_to=None, references=None)
    assert match_inbound(world.session, parse_inbound(raw, uid=1)) is None
