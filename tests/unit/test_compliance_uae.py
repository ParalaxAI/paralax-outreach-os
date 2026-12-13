from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS

import pytest

from paralax.compliance.uae import UAE_RULES, UAEPack
from paralax.domain.optout import has_arabic_opt_out, has_english_opt_out, strip_opt_out

PACK = UAEPack()
# the same pack with the outbound opt-out line switched on: the owner turned it off on 16 Nov 2026, and
# these tests prove the rule is still enforced when it is on
OPT_OUT_ON = UAEPack({**UAE_RULES, "opt_out": {**UAE_RULES["opt_out"], "required": True}})
MON_NOON = datetime(2026, 11, 9, 8, 0, tzinfo=UTC)  # Monday 12:00 Dubai
BODY = "Hi Feras, Acme Motors took 126 minutes. Want to see more?\nRonit, Paralax\nReply STOP to opt out."


def test_rules_are_flagged_provisional_and_serialisable():
    import json

    assert UAE_RULES["provisional"] is True and UAE_RULES["needs_legal_review"] is True
    assert json.loads(json.dumps(UAE_RULES)) == UAE_RULES


@pytest.mark.parametrize(
    "at,ok",
    [
        (datetime(2026, 11, 9, 5, 0, tzinfo=UTC), True),  # Mon 09:00 Dubai (start inclusive)
        (datetime(2026, 11, 9, 4, 59, tzinfo=UTC), False),  # Mon 08:59
        (datetime(2026, 11, 9, 13, 59, tzinfo=UTC), True),  # Mon 17:59
        (datetime(2026, 11, 9, 14, 0, tzinfo=UTC), False),  # Mon 18:00 (end exclusive)
        (datetime(2026, 11, 13, 8, 0, tzinfo=UTC), True),  # Fri 12:00
        (datetime(2026, 11, 14, 8, 0, tzinfo=UTC), False),  # Sat
        (datetime(2026, 11, 15, 8, 0, tzinfo=UTC), False),  # Sun
        (datetime(2026, 11, 9, 21, 0, tzinfo=UTC), False),  # Mon 21:00 UTC = Tue 01:00 Dubai
    ],
)
def test_allowed_hours(at, ok):
    assert PACK.allowed_now(at) is ok


def test_dubai_has_no_dst():
    # 09:00 Dubai is 05:00 UTC in both January and July
    assert PACK.allowed_now(datetime(2027, 1, 4, 5, 0, tzinfo=UTC))
    assert PACK.allowed_now(datetime(2027, 7, 5, 5, 0, tzinfo=UTC))
    assert not PACK.allowed_now(datetime(2027, 7, 5, 4, 59, tzinfo=UTC))


def test_naive_datetime_is_never_allowed():
    assert PACK.allowed_now(datetime(2026, 11, 9, 8, 0)) is False  # noqa: DTZ001


def test_hours_are_configurable():
    rules = {**UAE_RULES, "allowed_hours": {"weekdays": [5], "start": "10:00", "end": "11:00"}}
    p = UAEPack(rules)
    assert p.allowed_now(datetime(2026, 11, 14, 6, 30, tzinfo=UTC))  # Sat 10:30 Dubai
    assert not PACK.allowed_now(datetime(2026, 11, 14, 6, 30, tzinfo=UTC))


def test_opt_out_lines():
    assert PACK.opt_out_line("en") == "Reply STOP to opt out."
    assert PACK.opt_out_line("ar") == "للإلغاء، أرسل STOP."


@pytest.mark.parametrize(
    "line",
    [
        "Reply STOP to opt out.",
        "reply stop to opt out",
        "Reply STOP to unsubscribe.",
        "STOP to unsubscribe",
        "Reply 'STOP' to opt-out",
        "Text STOP to opt out",
    ],
)
def test_english_opt_out_variants(line):
    assert has_english_opt_out(f"Hello.\n{line}")
    assert strip_opt_out(f"Hello.\n{line}") == "Hello."


@pytest.mark.parametrize("line", ["للإلغاء، أرسل STOP.", "للالغاء ارسل STOP", "للإلغاء أرسل توقف"])
def test_arabic_opt_out_variants(line):
    assert has_arabic_opt_out(line)


def test_opt_out_line_missing():
    assert not has_english_opt_out("Hi, we can stop wasting your leads.")


# ---- inbound STOP detection -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "STOP",
        "stop",
        "  Stop. ",
        "Stop!",
        "unsubscribe",
        "Please unsubscribe me",
        "remove me from your list",
        "Opt out",
        "Do not contact me again",
        "don't contact us",
        "Not interested, please stop.",
        "Stop messaging me",
        "please stop",
        "Leave me alone",
        "Not interested. STOP",
        "توقف",
        "إيقاف",
        "ايقاف",
        "الغاء الاشتراك",
        "إلغاء الاشتراك",
        "لا تراسلني",
        "لا تتواصل معي مرة أخرى",
        "أرجو التوقف... توقفوا عن الرسائل",
        "STOPALL",
    ],
)
def test_detect_opt_out(text):
    assert PACK.detect_opt_out(text)


@pytest.mark.parametrize(
    "text",
    [
        "we never stop working",
        "Our service is non-stop, how can we help?",
        "Can you stop by the showroom?",
        "please stop by tomorrow at 10",
        "Thanks, interested! When can we talk?",
        "I can't stop laughing",
        "NON-STOP SERVICE",
        "خدمتنا لا تتوقف",
        "",
        "   ",
    ],
)
def test_no_false_positive_opt_out(text):
    assert not PACK.detect_opt_out(text)


# ---- outbound checks with a simple context ----------------------------------------------------------


def octx(**kw):
    base = dict(
        message=NS(body=BODY, subject="", channel="email", language="en"),
        contact_point=NS(publicly_listed=True, channel="email"),
        sending_account=NS(display_name="Ronit Pahuja", config={}, platform_limit={}),
        now=MON_NOON,
        is_first_touch=True,
        is_reply=False,
        attachments=[],
        recipients=["x"],
        prior_outbound_to_lead=[],
        last_inbound_at=None,
        linkedin_connected=False,
        linkedin_kind="message",
        linkedin_invites_today=0,
        linkedin_invites_week=0,
        policies={},
        is_group=False,
    )
    base.update(kw)
    return NS(**base)


def wa_msg(body=BODY):
    return NS(body=body, subject="", channel="whatsapp", language="en")


def li_msg(body=BODY):
    return NS(body=body, subject="", channel="linkedin", language="en")


def test_compliant_email_passes():
    assert PACK.check_outbound(octx()) == []


def test_unknown_channel_blocks():
    assert "compliance:channel_not_supported:sms" in PACK.check_outbound(
        octx(message=NS(body=BODY, subject="", channel="sms", language="en"))
    )


@pytest.mark.guardrail
def test_only_connection_notes_skip_naming_the_sender():
    """Owner, 10 Dec 2026: a LinkedIn connection request shows who sends it, so its note need not name the
    sender. A LinkedIn chat message, a WhatsApp and an email still must."""
    body = "Hey Omar, we built a lead management platform for one of Sand Cars' competitors on DubiCars."

    def reasons(channel: str, kind: str) -> list[str]:
        msg = NS(body=body, subject="", channel=channel, language="en")
        return PACK.check_outbound(octx(message=msg, linkedin_kind=kind, linkedin_connected=True))

    assert "compliance:sender_not_identified" not in reasons("linkedin", "connection_note")
    assert "compliance:sender_not_identified" in reasons("linkedin", "message")
    assert "compliance:sender_not_identified" in reasons("whatsapp", "")
    assert "compliance:sender_not_identified" in reasons("email", "")


def test_missing_opt_out_and_sender():
    PACK = OPT_OUT_ON  # the pack with the opt-out line required (the owner has it off by default)
    assert "compliance:missing_opt_out" in PACK.check_outbound(
        octx(message=NS(body="Hi Feras from Paralax?", subject="", channel="email", language="en"))
    )
    r = PACK.check_outbound(
        octx(message=NS(body="Hi Feras?\nReply STOP to opt out.", subject="", channel="email", language="en"))
    )
    assert r == ["compliance:sender_not_identified"]
    ok = PACK.check_outbound(
        octx(
            message=NS(
                body="Hi?\nRonit Pahuja\nReply STOP to opt out.", subject="", channel="email", language="en"
            )
        )
    )
    assert ok == []  # the sender's display name identifies us


def test_opt_out_must_be_text_only_in_first_message():
    PACK = OPT_OUT_ON  # the pack with the opt-out line required (the owner has it off by default)
    body = BODY.replace("Reply STOP to opt out.", "Reply STOP to opt out or visit https://paralax.ai/u")
    assert "compliance:opt_out_not_text_only" in PACK.check_outbound(
        octx(message=NS(body=body, subject="", channel="email", language="en"))
    )


def test_arabic_body_requires_arabic_line():
    PACK = OPT_OUT_ON  # the pack with the opt-out line required (the owner has it off by default)
    body = BODY.replace("Hi Feras,", "مرحبا فراس،")
    r = PACK.check_outbound(octx(message=NS(body=body, subject="", channel="email", language="en")))
    assert r == ["compliance:missing_arabic_opt_out"]
    body2 = body + "\nللإلغاء، أرسل STOP."
    assert PACK.check_outbound(octx(message=NS(body=body2, subject="", channel="email", language="ar"))) == []


def test_whatsapp_checks():
    assert PACK.check_outbound(octx(message=wa_msg())) == []
    assert "compliance:whatsapp_not_public_number" in PACK.check_outbound(
        octx(message=wa_msg(), contact_point=NS(publicly_listed=False))
    )
    assert "compliance:whatsapp_not_public_number" in PACK.check_outbound(
        octx(message=wa_msg(), contact_point=None)
    )
    assert "compliance:whatsapp_first_touch_not_text_only" in PACK.check_outbound(
        octx(message=wa_msg(), attachments=["a.jpg"])
    )
    assert "compliance:whatsapp_broadcast" in PACK.check_outbound(
        octx(message=wa_msg(), recipients=["a", "b"])
    )
    assert "compliance:whatsapp_broadcast" in PACK.check_outbound(octx(message=wa_msg(), is_group=True))
    assert "compliance:whatsapp_personal_line" in PACK.check_outbound(
        octx(message=wa_msg(), sending_account=NS(display_name="Ronit", config={"personal_line": True}))
    )


def test_whatsapp_unanswered_count_resets_after_a_reply():
    # sent more than a rolling week ago, so the per-recipient cap (2 a week) does not interfere here
    sent = [NS(channel="whatsapp", sent_at=MON_NOON - timedelta(days=d)) for d in (10, 8)]
    base = dict(message=wa_msg(), is_first_touch=False, prior_outbound_to_lead=sent)
    assert "compliance:whatsapp_max_unanswered" in PACK.check_outbound(octx(**base))
    # a reply after the second message: one more is fine
    assert PACK.check_outbound(octx(**base, last_inbound_at=MON_NOON - timedelta(days=1))) == []
    assert PACK.check_outbound(octx(**base, policies={"whatsapp.max_unanswered": 3})) == []
    # non-public number is fine once we are past the first WhatsApp touch
    assert (
        PACK.check_outbound(
            octx(
                **base, last_inbound_at=MON_NOON - timedelta(days=1), contact_point=NS(publicly_listed=False)
            )
        )
        == []
    )
    # other-channel messages do not count
    email_sent = [NS(channel="email", sent_at=MON_NOON - timedelta(days=d)) for d in (3, 2)]
    assert PACK.check_outbound(octx(message=wa_msg(), prior_outbound_to_lead=email_sent)) == []


def test_linkedin_checks():
    note = dict(message=li_msg(), linkedin_kind="connection_note")
    assert PACK.check_outbound(octx(**note)) == []
    assert "compliance:linkedin_note_link" in PACK.check_outbound(
        octx(message=li_msg(BODY + " paralax.ai"), linkedin_kind="connection_note")
    )
    for pitch in ["our offer", "a quick demo", "book", "pricing", "AED 500"]:
        assert "compliance:linkedin_note_pitch" in PACK.check_outbound(
            octx(
                message=li_msg(BODY.replace("Want to see more?", f"{pitch}?")),
                linkedin_kind="connection_note",
            )
        )
    assert "compliance:linkedin_note_too_long" in PACK.check_outbound(
        octx(message=li_msg(BODY + " x" * 200), linkedin_kind="connection_note")
    )
    assert "compliance:linkedin_not_connected" in PACK.check_outbound(octx(message=li_msg()))
    assert PACK.check_outbound(octx(message=li_msg(), linkedin_connected=True)) == []
    # InMail is a known kind (owner decision F2); who may get one is the health gate's job
    assert PACK.check_outbound(octx(message=li_msg(), linkedin_kind="inmail")) == []
    assert "compliance:linkedin_unknown_kind:poke" in PACK.check_outbound(
        octx(message=li_msg(), linkedin_kind="poke")
    )


def test_linkedin_invite_limits():
    # a platform limit below the owner's caps (25 a day since 10 Dec 2026, D1; 80 a week) applies
    lim = NS(display_name="Ronit", config={}, platform_limit={"daily_invites": 10, "weekly_invites": 60})
    note = dict(message=li_msg(), linkedin_kind="connection_note", sending_account=lim)
    assert PACK.check_outbound(octx(**note, linkedin_invites_today=9, linkedin_invites_week=50)) == []
    assert "compliance:linkedin_invite_limit" in PACK.check_outbound(
        octx(**note, linkedin_invites_today=10, linkedin_invites_week=50)
    )
    assert "compliance:linkedin_invite_limit" in PACK.check_outbound(
        octx(**note, linkedin_invites_today=1, linkedin_invites_week=60)
    )
    assert "compliance:linkedin_invite_count_unknown" in PACK.check_outbound(
        octx(**note, linkedin_invites_today=None, linkedin_invites_week=0)
    )
    rem = NS(display_name="Ronit", config={}, platform_limit={"remaining_invites": 0})
    assert "compliance:linkedin_invite_limit" in PACK.check_outbound(
        octx(message=li_msg(), linkedin_kind="connection_note", sending_account=rem)
    )


def test_owner_invite_caps_apply_whatever_the_platform_allows():
    """Owner, 2 Dec 2026 (locked): at most 80 invitations a week and 150 waiting for an answer, and at
    most 25 a day (owner, 10 Dec 2026, D1; was 15), even when Unipile reports LinkedIn's higher limits
    (its keys: invites_per_day / invites_per_week)."""
    lim = NS(display_name="Ronit", config={}, platform_limit={"invites_per_day": 80, "invites_per_week": 200})
    note = dict(message=li_msg(), linkedin_kind="connection_note", sending_account=lim)
    assert PACK.check_outbound(octx(**note, linkedin_invites_today=24, linkedin_invites_week=79)) == []
    assert "compliance:linkedin_invite_limit" in PACK.check_outbound(
        octx(**note, linkedin_invites_today=25, linkedin_invites_week=20)
    )
    assert "compliance:linkedin_invite_limit" in PACK.check_outbound(
        octx(**note, linkedin_invites_today=2, linkedin_invites_week=80)
    )
    no_platform = dict(note, sending_account=NS(display_name="Ronit", config={}, platform_limit={}))
    assert "compliance:linkedin_invite_limit" in PACK.check_outbound(
        octx(**no_platform, linkedin_invites_today=25, linkedin_invites_week=0)
    )
    assert "compliance:linkedin_too_many_pending_invites" in PACK.check_outbound(
        octx(**note, linkedin_invites_today=0, linkedin_invites_week=0, linkedin_pending_invites=150)
    )


def test_one_unanswered_linkedin_message_at_most():
    """Owner, 2 Dec 2026: after a connection, no second LinkedIn message until the person answers."""
    sent = NS(channel="linkedin", linkedin_kind="message", sent_at=MON_NOON - timedelta(days=2))
    note_sent = NS(channel="linkedin", linkedin_kind="connection_note", sent_at=MON_NOON - timedelta(days=9))
    msg = dict(message=li_msg(), linkedin_kind="message", linkedin_connected=True, is_first_touch=False)
    assert "compliance:linkedin_max_unanswered" not in PACK.check_outbound(
        octx(**msg, prior_outbound_to_lead=[note_sent])
    )
    assert "compliance:linkedin_max_unanswered" in PACK.check_outbound(
        octx(**msg, prior_outbound_to_lead=[note_sent, sent])
    )
    answered = dict(msg, last_inbound_at=MON_NOON - timedelta(days=1))
    assert "compliance:linkedin_max_unanswered" not in PACK.check_outbound(
        octx(**answered, prior_outbound_to_lead=[note_sent, sent])
    )


def test_outside_hours_reason():
    # Saturday 12:00 Dubai: WhatsApp stays weekday-only (owner decision 29 Nov 2026 opened weekends to email)
    assert "compliance:outside_allowed_hours" in PACK.check_outbound(
        octx(
            message=wa_msg(),
            contact_point=NS(publicly_listed=True, channel="whatsapp"),
            now=datetime(2026, 11, 14, 8, 0, tzinfo=UTC),
        )
    )
    # Saturday 05:00 Dubai: email at the weekend still keeps 09:00-18:00
    assert "compliance:outside_allowed_hours" in PACK.check_outbound(
        octx(now=datetime(2026, 11, 14, 1, 0, tzinfo=UTC))
    )


def test_email_may_go_out_at_the_weekend_other_channels_may_not() -> None:
    """Owner decision 29 Nov 2026: email also goes out Saturday and Sunday 09:00-18:00 Dubai; WhatsApp and
    LinkedIn keep the weekend ban."""
    sat_noon = datetime(2026, 11, 14, 8, 0, tzinfo=UTC)
    sun_noon = datetime(2026, 11, 15, 8, 0, tzinfo=UTC)
    for t in (sat_noon, sun_noon):
        assert PACK.allowed_now(t, channel="email")
        assert PACK.allowed_now(t, channel="email", is_reply=True)
        assert not PACK.allowed_now(t, channel="whatsapp")
        assert not PACK.allowed_now(t, channel="linkedin")
        assert not PACK.allowed_now(t)  # no channel named: the weekday rule
        assert "compliance:outside_allowed_hours" not in PACK.check_outbound(octx(now=t))


def test_reply_window_weekdays_until_21_first_messages_unchanged() -> None:
    """Owner decision G8 as narrowed on 10 Nov: replies to people who wrote first may go out Mon-Fri
    (Friday included) 09:00-21:00 Dubai, never Saturday or Sunday; first messages and follow-ups keep the
    provisional Mon-Fri 09:00-18:00."""
    from datetime import UTC, datetime

    pack = UAEPack()

    def dubai(day: int, hour: int, minute: int = 0) -> datetime:
        return datetime(2026, 11, day, hour - 4, minute, tzinfo=UTC)

    assert not pack.allowed_now(dubai(21, 10), is_reply=True)  # Saturday 10:00: no message of any kind
    assert not pack.allowed_now(dubai(22, 15), is_reply=True)  # Sunday 15:00: no
    assert not pack.allowed_now(dubai(21, 10))  # ...and no first message on Saturday
    assert pack.allowed_now(dubai(20, 20, 30), is_reply=True)  # Friday 20:30 reply: yes
    assert pack.allowed_now(dubai(23, 9, 0), is_reply=True)  # Monday 09:00: weekend replies go out
    assert pack.allowed_now(dubai(18, 20, 30), is_reply=True)  # Wednesday 20:30 reply
    assert not pack.allowed_now(dubai(18, 20, 30))  # first message after 18:00: no
    assert not pack.allowed_now(dubai(18, 21, 0), is_reply=True)  # 21:00 closes replies too
    assert not pack.allowed_now(dubai(22, 8, 59), is_reply=True)  # before 09:00: no


# ---- owner-set limits on the context (owner, 12 Dec 2026) -----------------------------------------------


def _hours(**kw):
    from datetime import time

    from paralax.services.campaign_limits import Hours

    base = dict(
        days=frozenset(range(7)),
        first=(time(9, 0), time(18, 0)),
        friday_end=time(11, 30),
        reply=(time(9, 0), time(21, 0)),
        holidays=frozenset(),
    )
    base.update(kw)
    return Hours(**base)


def _with_hours(hours, channel="whatsapp"):
    from dataclasses import replace

    from paralax.services.campaign_limits import campaign_limits

    lim = campaign_limits(None)
    return replace(lim, hours={**lim.hours, channel: hours})


def test_no_limits_on_the_context_keeps_the_packs_own_rules():
    assert not hasattr(octx(), "campaign_limits")
    sat_noon = datetime(2026, 11, 14, 8, 0, tzinfo=UTC)
    assert "compliance:outside_allowed_hours" in PACK.check_outbound(octx(message=wa_msg(), now=sat_noon))


def test_campaign_hours_on_the_context_decide():
    sat_noon = datetime(2026, 11, 14, 8, 0, tzinfo=UTC)
    lim = _with_hours(_hours())
    assert "compliance:outside_allowed_hours" not in PACK.check_outbound(
        octx(message=wa_msg(), now=sat_noon, campaign_limits=lim)
    )
    weekdays = _with_hours(_hours(days=frozenset(range(5))))
    assert "compliance:outside_allowed_hours" in PACK.check_outbound(
        octx(message=wa_msg(), now=sat_noon, campaign_limits=weekdays)
    )


def test_the_pack_clamps_hours_to_the_legal_floor_itself():
    """Even Hours built by hand outside 08:00-21:00 (never through the resolver) can't open the night."""
    from datetime import time

    wide = _with_hours(_hours(first=(time(6, 0), time(23, 0)), reply=(time(6, 0), time(23, 0))))
    mon_22 = datetime(2026, 11, 9, 18, 0, tzinfo=UTC)  # Monday 22:00 Dubai
    mon_0730 = datetime(2026, 11, 9, 3, 30, tzinfo=UTC)  # Monday 07:30 Dubai
    for at in (mon_22, mon_0730):
        for is_reply in (False, True):
            assert "compliance:outside_allowed_hours" in PACK.check_outbound(
                octx(message=wa_msg(), now=at, is_reply=is_reply, campaign_limits=wide)
            )
    assert "compliance:outside_allowed_hours" not in PACK.check_outbound(
        octx(message=wa_msg(), now=datetime(2026, 11, 9, 16, 30, tzinfo=UTC), campaign_limits=wide)  # 20:30
    )


def test_campaign_friday_cut_and_holidays():
    from datetime import time

    fri_2pm = datetime(2026, 11, 13, 10, 0, tzinfo=UTC)
    cut = _with_hours(_hours())
    assert "compliance:outside_allowed_hours" in PACK.check_outbound(
        octx(message=wa_msg(), now=fri_2pm, campaign_limits=cut)
    )
    no_cut = _with_hours(_hours(friday_end=None))
    assert "compliance:outside_allowed_hours" not in PACK.check_outbound(
        octx(message=wa_msg(), now=fri_2pm, campaign_limits=no_cut)
    )
    holiday = _with_hours(_hours(holidays=frozenset({(11, 9)}), friday_end=time(11, 30)))
    assert "compliance:outside_allowed_hours" in PACK.check_outbound(
        octx(message=wa_msg(), now=MON_NOON, campaign_limits=holiday)
    )


def test_account_invite_caps_on_the_context():
    from paralax.services.campaign_limits import account_limits

    acc = NS(
        channel="linkedin",
        config={"limits": {"invites_per_day": 40, "invites_per_week": 100, "pending_max": 200}},
        health={},
        rested_until=None,
        current_daily_volume=50,
        prewarmed=False,
        approved_raise_decision_id=None,
        display_name="Ronit",
        platform_limit={},
    )
    lim = account_limits(acc, MON_NOON)
    note = dict(message=li_msg(), linkedin_kind="connection_note", sending_account=acc, account_limits=lim)
    assert PACK.check_outbound(octx(**note, linkedin_invites_today=30, linkedin_invites_week=85)) == []
    assert "compliance:linkedin_invite_limit" in PACK.check_outbound(
        octx(**note, linkedin_invites_today=40, linkedin_invites_week=85)
    )
    assert "compliance:linkedin_too_many_pending_invites" not in PACK.check_outbound(
        octx(**note, linkedin_invites_today=0, linkedin_invites_week=0, linkedin_pending_invites=150)
    )
    # LinkedIn's own figure still wins when lower (locked)
    acc.platform_limit = {"weekly_invites": 90}
    assert "compliance:linkedin_invite_limit" in PACK.check_outbound(
        octx(**note, linkedin_invites_today=0, linkedin_invites_week=90)
    )
