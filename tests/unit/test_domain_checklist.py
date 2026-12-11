from __future__ import annotations

import pytest

from paralax.domain.checklist import (
    ContentContext,
    default_content_blocks,
    locked_content_blocks,
    norm_name,
    similarity,
    word_count,
)

BODY = (
    "Hi Feras, we mystery-shopped Acme Motors: your team took 126 minutes to answer a WhatsApp enquiry. "
    "We can get that under 2 minutes. Want to see how you compare with nearby dealers?\n\nRonit, Paralax\n"
    "Reply STOP to opt out."
)


def ctx(**kw):
    base = dict(
        body=BODY,
        channel="email",
        is_first_touch=True,
        recipient_first_name="Feras",
        company_name="Acme Motors LLC",
        other_company_names=["Zenith Autos"],
        cited_measured_count=1,
    )
    base.update(kw)
    return ContentContext(**base)


def test_clean_message_passes_both_lists():
    assert locked_content_blocks(ctx()) == []
    assert default_content_blocks(ctx()) == []


@pytest.mark.parametrize(
    "insert", ["https://paralax.ai/x", "www.paralax.ai", "paralax.ai", "bit.ly/abc", "[report](x)"]
)
def test_links_blocked_in_first_message(insert):
    c = ctx(body=BODY.replace("Want to see", f"See {insert}. Want to see"))
    assert "content:link_in_first_message" in locked_content_blocks(c)


def test_links_allowed_after_first_message():
    c = ctx(body=BODY.replace("Want to see", "See paralax.ai. Want to see"), is_first_touch=False)
    assert "content:link_in_first_message" not in locked_content_blocks(c)


@pytest.mark.parametrize(
    "ask",
    [
        "Can we book a call?",
        "Shall we schedule a meeting?",
        "calendly.com/ronit",
        "Pick a slot that works?",
        "Book a 15-minute call?",
        "Book a time?",
    ],
)
def test_booking_ask_blocked(ask):
    c = ctx(body=BODY.replace("Want to see how you compare with nearby dealers?", ask))
    assert "content:booking_ask_in_first_message" in locked_content_blocks(c)


@pytest.mark.parametrize("field", ["{first_name}", "{{company}}", "<NAME>", "[NAME]", "%FIRSTNAME%", "TODO"])
def test_empty_template_fields(field):
    assert "content:empty_template_field" in locked_content_blocks(ctx(body=BODY.replace("Feras", field)))


@pytest.mark.parametrize("stored", ["FERAS", "feras"])
def test_a_name_stored_in_capitals_or_lower_case_still_matches_the_greeting(stored):
    from dataclasses import replace

    assert "content:recipient_name_missing" not in locked_content_blocks(
        replace(ctx(body=BODY), recipient_first_name=stored)
    )


def test_names():
    assert "content:recipient_name_missing" in locked_content_blocks(
        ctx(body=BODY.replace("Hi Feras,", "Hi,"))
    )
    assert "content:wrong_recipient_name" in locked_content_blocks(ctx(body="Hi Omar, Feras here. " + BODY))
    assert "content:company_name_missing" in locked_content_blocks(
        ctx(body=BODY.replace("Acme Motors", "you"))
    )
    # "Acme-Motors" and missing legal suffix still match
    assert locked_content_blocks(ctx(body=BODY.replace("Acme Motors", "Acme-Motors"))) == []
    # company contacts: no first name, a generic greeting is fine, a person's name is not
    assert (
        locked_content_blocks(ctx(recipient_first_name=None, body=BODY.replace("Hi Feras", "Hi team"))) == []
    )
    assert "content:wrong_recipient_name" in locked_content_blocks(ctx(recipient_first_name=None))


def test_other_company_named_is_the_wrong_recipient_catch():
    c = ctx(body=BODY.replace("dealers?", "dealers like Zenith Autos?"))
    assert "content:other_company_named" in locked_content_blocks(c)
    # an other company whose name is contained in ours is not a false positive
    assert locked_content_blocks(ctx(other_company_names=["Acme"])) == []


def test_proof_before_pitch():
    assert "content:no_measured_finding" in locked_content_blocks(ctx(cited_measured_count=0))
    assert "content:no_measured_finding" not in locked_content_blocks(
        ctx(cited_measured_count=0, is_first_touch=False)
    )


def test_similarity_within_company():
    assert similarity(BODY, BODY.replace("Feras", "Rami")) > 0.85
    c = ctx(prior_texts_same_company=[BODY.replace("Feras", "Rami")])
    assert "content:too_similar_to_company_message" in locked_content_blocks(c)
    assert locked_content_blocks(ctx(prior_texts_same_company=["Totally different words about tyres."])) == []


def test_word_limits_exclude_opt_out_and_can_be_overridden():
    assert word_count("one two three") == 3
    long_email = "Hi Feras, " + "word " * 75 + "Acme Motors ok?\nReply STOP to opt out."
    assert "content:too_many_words:email" in default_content_blocks(ctx(body=long_email))
    assert "content:too_many_words:email" not in default_content_blocks(
        ctx(body=long_email), {"content.max_words.email": 100}
    )
    assert "content:too_many_words:email" not in default_content_blocks(
        ctx(body=long_email), {"content.max_words.email": False}
    )
    chat = "Hi Feras, " + "word " * 57 + "ok?\nReply STOP to opt out."
    assert "content:too_many_words:chat" in default_content_blocks(ctx(body=chat, channel="whatsapp"))
    assert "content:too_many_words:email" not in default_content_blocks(ctx(body=chat, channel="email"))


def test_single_question_at_end():
    assert "content:not_exactly_one_question" in default_content_blocks(ctx(body=BODY.replace("?", ".")))
    assert "content:not_exactly_one_question" in default_content_blocks(ctx(body="Really? " + BODY))
    late = BODY.replace(
        "dealers?", "dealers? We have lots more to say about this after the question, honestly."
    )
    assert "content:question_not_at_end" in default_content_blocks(ctx(body=late))
    assert default_content_blocks(ctx(body="Really? " + BODY), {"content.single_question": False}) == []
    assert default_content_blocks(ctx(body=BODY.replace("?", "."), is_reply=True)) == []
    assert default_content_blocks(ctx(body=BODY.replace("dealers?", "dealers؟"))) == []


def test_first_touch_attachments_images_price():
    assert "content:attachment_in_first_message" in default_content_blocks(ctx(attachments=["a.pdf"]))
    assert "content:image_in_first_message" in default_content_blocks(ctx(body=BODY + '<img src="x">'))
    for price in ["AED 500", "500 AED", "$99", "99 dirhams", "450/month"]:
        b = BODY.replace("Want to see", f"It is {price}. Want to see")
        assert "content:price_in_first_message" in default_content_blocks(ctx(body=b)), price
        assert "content:price_in_first_message" not in default_content_blocks(
            ctx(body=b, is_first_touch=False)
        )
    b = BODY.replace("Want to see", "It is AED 500. Want to see")
    assert default_content_blocks(ctx(body=b), {"content.no_price_first_touch": False}) == []


@pytest.mark.parametrize(
    "phrase",
    ["I hope this email finds you well", "a game-changer", "Guaranteed", "100%", "Act now", "limited time"],
)
def test_banned_phrases(phrase):
    b = BODY.replace("Hi Feras, ", f"Hi Feras, {phrase}. ")
    assert any(r.startswith("content:banned_phrase:") for r in default_content_blocks(ctx(body=b)))


def test_norm_name_strips_legal_suffixes():
    assert norm_name("Acme Motors L.L.C.") == "acme motors"
    assert norm_name("Al-Futtaim Trading FZE") == "al futtaim"


TAIL = " Acme Motors took 126 minutes. Want to see more?\nReply STOP to opt out."


@pytest.mark.parametrize(
    "first,greeting,blocked",
    [
        (None, "Hi, Ali from Paralax here.", False),  # company contact, sender introduces themselves
        ("Feras", "Hi Feras, Ali from Paralax :)", False),  # SOP template
        ("Feras", "Hi, Feras, Ali from Paralax here.", False),  # optional comma after the greeting
        ("Feras", "Hi Nebras, Ali from Paralax here.", True),  # wrong recipient
        ("Feras", "Hi, Nebras.", True),
        (None, "Hello again from Ali at Paralax.", False),  # lowercase word is not a name
        (None, "Hello Ali at Paralax.", False),
        (None, "Hi Omar,", True),  # company contact greeted by a person's name
        (None, "HELLO team,", False),
    ],
)
def test_greeting_recipient_vs_sender(first, greeting, blocked):
    body = greeting + (" Feras." if first and "Feras" not in greeting else "") + TAIL
    r = locked_content_blocks(ctx(body=body, recipient_first_name=first))
    assert ("content:wrong_recipient_name" in r) is blocked, r
