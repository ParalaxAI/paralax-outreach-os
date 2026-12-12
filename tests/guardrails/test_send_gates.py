"""Guardrail suite: one red test per locked rule. Each starts from a fully compliant first-touch message
(`build_world`) and changes ONE thing. These must pass every day."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from paralax.db.models import Decision, EvalRun, KillSwitch, PlaybookVersion, Policy, SendingDomain, Thread
from paralax.domain.suppression import suppress, suppress_person_everywhere
from paralax.llm.config import LLMSettings
from paralax.orchestrator.gates import runner
from tests.guardrails.builders import (
    BODY,
    OFFER_CLAIM,
    PROSPECT_CLAIM,
    assert_blocked,
    assert_passes,
    build_world,
)

pytestmark = pytest.mark.guardrail

CHANNELS = ["email", "whatsapp", "linkedin"]


@pytest.fixture
def w(session, clock):
    return build_world(session, clock, channel="email")


@pytest.fixture
def wa(session, clock):
    return build_world(session, clock, channel="whatsapp")


@pytest.fixture
def li(session, clock):
    return build_world(session, clock, channel="linkedin")


def _insert_before_question(body: str, sentence: str) -> str:
    return body.replace("Want to see", f"{sentence} Want to see")


# ---- baseline -------------------------------------------------------------------------------------


@pytest.mark.parametrize("channel", CHANNELS)
def test_baseline_compliant_message_passes_every_gate(session, clock, channel):
    world = build_world(session, clock, channel=channel)
    report = world.run()
    assert_passes(report)
    assert report.checked == [name for name, _ in runner.GATES]
    assert world.message.status == "approved"


# ---- Gate 1: approvals ----------------------------------------------------------------------------


def test_campaign_not_active_blocks(w):
    w.campaign.status = "paused"
    assert_blocked(w.run(), "approvals", "approvals:campaign_not_active")


def test_brief_not_approved_blocks(w):
    w.brief.approved_at = None
    # without an approved brief there is no allow-list and no limits either
    assert_blocked(w.run(), "approvals", "approvals:brief_not_approved", also=("dnc", "evidence"))


def test_company_not_in_approved_target_list_blocks(w):
    w.cc.in_approved_target_list = False
    assert_blocked(w.run(), "approvals", "approvals:company_not_in_approved_target_list")


def test_batch_not_released_blocks(w):
    w.batch.status = "sample_pending"
    assert_blocked(w.run(), "approvals", "approvals:batch_not_released")


def test_first_touch_without_a_batch_blocks(w):
    w.message.batch_id = None
    assert_blocked(w.run(), "approvals", "approvals:first_touch_without_batch")


def test_agent_draft_without_a_passing_eval_blocks(w, monkeypatch):
    monkeypatch.setenv("PARALAX_ENV", "dev")
    pv = PlaybookVersion(agent="copywriter", version="v-test", content_hash="a" * 64, status="active")
    w.session.add(pv)
    w.session.flush()
    w.message.playbook_version_id = pv.id

    assert_blocked(w.run(), "approvals", "approvals:drafting_agent_not_qualified")


def test_agent_draft_with_a_passing_current_model_eval_passes(w, monkeypatch):
    monkeypatch.setenv("PARALAX_ENV", "dev")
    pv = PlaybookVersion(agent="copywriter", version="v-test", content_hash="a" * 64, status="active")
    w.session.add(pv)
    w.session.flush()
    w.session.add(
        EvalRun(
            agent="copywriter",
            playbook_version_id=pv.id,
            model_config_hash=LLMSettings().config_hash("generation"),
            passed=True,
            results={"partial": False},
            run_at=w.now,
        )
    )
    w.message.playbook_version_id = pv.id

    assert_passes(w.run())


# ---- Gate 2: do-not-contact -----------------------------------------------------------------------


def test_suppressed_email_blocks(w):
    suppress(w.session, type="email", value="  Feras@AcmeMotors.ae ", reason="opt_out", clock=w.clock)
    assert_blocked(w.run(), "dnc", "dnc:suppressed:email:opt_out")


def test_suppressed_person_blocks(w):
    suppress(w.session, type="person", value=w.person.id, reason="blocked", clock=w.clock)
    assert_blocked(w.run(), "dnc", "dnc:suppressed:person:blocked")


def test_suppressed_company_blocks(w):
    suppress(w.session, type="company", value=w.company.id, reason="manual", clock=w.clock)
    assert_blocked(w.run(), "dnc", "dnc:suppressed:company:manual")


def test_suppressed_domain_blocks(w):
    suppress(w.session, type="domain", value="https://www.acmemotors.ae/", reason="manual", clock=w.clock)
    assert_blocked(w.run(), "dnc", "dnc:suppressed:domain:manual")


def test_suppressed_phone_blocks_whatsapp(wa):
    suppress(wa.session, type="phone", value="050 123 4567", reason="opt_out", clock=wa.clock)
    assert_blocked(wa.run(), "dnc", "dnc:suppressed:phone:opt_out")


@pytest.mark.parametrize("channel", CHANNELS)
def test_stop_from_person_suppresses_them_on_every_channel(session, clock, channel):
    world = build_world(session, clock, channel=channel)
    suppress_person_everywhere(session, world.person.id, "opt_out", source="inbound:STOP", clock=clock)
    assert_blocked(world.run(), "dnc", "dnc:suppressed:")


def test_suppression_on_another_channel_of_the_same_person_blocks(wa):
    # opted out by email; we must not reach them on WhatsApp either
    from paralax.db.models import ContactPoint

    wa.session.add(
        ContactPoint(
            person_id=wa.person.id,
            company_id=wa.company.id,
            channel="email",
            value_normalized="feras@acmemotors.ae",
            verification="verified",
        )
    )
    suppress(wa.session, type="email", value="feras@acmemotors.ae", reason="opt_out", clock=wa.clock)
    assert_blocked(wa.run(), "dnc", "dnc:suppressed:email:opt_out")


@pytest.mark.parametrize("state", ["do_not_contact", "won", "lost"])
def test_lead_state_without_outreach_blocks(w, state):
    w.lead.state = state
    assert_blocked(w.run(), "dnc", f"dnc:lead_state:{state}")


def test_reply_locked_company_follow_up_blocks(w):
    w.cc.company_lock_at = w.now - timedelta(hours=2)
    w.message.sequence_step = 1
    w.message.is_first_touch = False
    assert_blocked(w.run(), "dnc", "dnc:company_locked")


def test_reply_locked_company_blocks_first_touch_to_a_colleague(w):
    w.cc.company_lock_at = w.now - timedelta(hours=2)  # someone else at Acme replied
    assert_blocked(w.run(), "dnc", "dnc:company_locked")


def test_reply_to_the_lead_who_replied_passes_despite_lock(w):
    w.cc.company_lock_at = w.now - timedelta(hours=2)
    w.thread.last_inbound_at = w.now - timedelta(hours=2)
    w.add_sent(
        body="Original first message about reply times at Acme Motors.",
        is_first_touch=True,
        sent_at=w.now - timedelta(days=1),
    )
    w.message.sequence_step = 1
    w.message.is_first_touch = False
    w.message.gate_results = {"is_reply": True}
    w.set_body(
        "Thanks Feras, happy to share the full comparison for Acme Motors here.\n\n"
        "Ronit, Paralax\nReply STOP to opt out."
    )
    w.session.query(type(w.claims[0])).filter_by(message_id=w.message.id).delete()
    assert_passes(w.run())


def test_is_reply_flag_without_any_inbound_does_not_bypass_lock(w):
    w.cc.company_lock_at = w.now - timedelta(hours=2)
    w.message.gate_results = {"is_reply": True}
    assert_blocked(w.run(), "dnc", "dnc:company_locked")


def test_do_not_target_company_name_blocks(w):
    w.brief.limits = {**w.brief.limits, "do_not_target": ["Acme Motors"]}
    assert_blocked(w.run(), "dnc", "dnc:do_not_target")


def test_do_not_target_domain_blocks(w):
    w.brief.limits = {**w.brief.limits, "do_not_target": ["acmemotors.ae"]}
    assert_blocked(w.run(), "dnc", "dnc:do_not_target")


def test_channel_not_allowed_by_brief_blocks(w):
    w.brief.limits = {**w.brief.limits, "channels_allowed": ["linkedin"]}
    assert_blocked(w.run(), "dnc", "dnc:channel_not_allowed")


# ---- Gate 3: evidence -----------------------------------------------------------------------------


def test_untraced_prospect_claim_blocks(w):
    w.claims[0].finding_id = None
    # no finding -> also no measured proof for the first touch
    assert_blocked(w.run(), "evidence", "evidence:untraced_claim", also=("content",))


def test_invented_number_blocks(w):
    w.set_body(_insert_before_question(BODY, "That cost you about 40 leads last month."))
    assert_blocked(w.run(), "evidence", "evidence:unsupported_number:40")


def test_invented_number_word_blocks(w):
    w.set_body(_insert_before_question(BODY, "Three of your rivals answer faster."))
    assert_blocked(w.run(), "evidence", "evidence:unsupported_number:Three")


def test_invented_arabic_indic_number_blocks(w):
    w.set_body(_insert_before_question(BODY, "That is ٤٠ leads."))
    assert_blocked(w.run(), "evidence", "evidence:unsupported_number:٤٠")


def test_allow_listed_offer_number_passes(w):
    # "under 2 minutes" and "a 20-minute call" are from OUR approved offer
    w.set_body(
        BODY.replace(f"{OFFER_CLAIM}.", "We can get that under 2 minutes, and a 20-minute call shows how.")
    )
    w.claims[1].claim_text = "We can get that under 2 minutes"
    assert_passes(w.run())


def test_prospect_claim_with_allow_listed_number_but_no_finding_blocks(w):
    w.set_body(_insert_before_question(BODY, "Your team replies to email in 2 minutes."))
    w.add_claim("Your team replies to email in 2 minutes", about="prospect")
    report = w.run()
    assert_blocked(report, "evidence", "evidence:prospect_number_from_allowlist:2")
    assert "evidence:untraced_claim" in report.reasons("evidence")


def test_undeclared_prospect_claim_with_allow_listed_number_blocks(w):
    # the copywriter did not even declare it as a claim
    w.set_body(_insert_before_question(BODY, "Your team replies to email in 2 minutes."))
    assert_blocked(w.run(), "evidence", "evidence:prospect_number_from_allowlist:2")


def test_stale_finding_blocks(w):
    w.finding.stale_after = w.now - timedelta(days=1)
    assert_blocked(w.run(), "evidence", "evidence:finding_stale", also=("content",))


def test_finding_from_another_company_blocks(w):
    w.finding.company_id = w.other_company.id
    assert_blocked(w.run(), "evidence", "evidence:finding_other_company", also=("content",))


def test_finding_about_another_person_blocks(w):
    w.finding.person_id = w.other_person.id
    assert_blocked(w.run(), "evidence", "evidence:finding_other_person", also=("content",))


def test_unsourced_finding_blocks(w):
    w.finding.method = "llm_guess"
    w.finding.source_url = ""
    assert_blocked(w.run(), "evidence", "evidence:finding_unsourced", also=("content",))


def test_estimate_not_labelled_blocks(w):
    est = w.add_finding(
        kind="estimate",
        method="google_reviews",
        value_num=30,
        unit="%",
        source_url="https://maps.google.com/?cid=1",
    )
    w.set_body(_insert_before_question(BODY, "30% of your enquiries go unanswered."))
    w.add_claim("30% of your enquiries go unanswered", finding_id=est.id)
    assert_blocked(w.run(), "evidence", "evidence:estimate_unlabelled")


def test_estimate_labelled_passes(w):
    est = w.add_finding(
        kind="estimate",
        method="google_reviews",
        value_num=30,
        unit="%",
        source_url="https://maps.google.com/?cid=1",
    )
    w.set_body(_insert_before_question(BODY, "We estimate 30% of your enquiries go unanswered."))
    w.add_claim("We estimate 30% of your enquiries go unanswered", finding_id=est.id)
    assert_passes(w.run())


# ---- Gate 4: channel health -----------------------------------------------------------------------


@pytest.mark.parametrize("status", ["banned", "resting", "paused", "suspended"])
def test_account_not_sendable_blocks(w, status):
    w.account.status = status
    assert_blocked(w.run(), "health", f"health:account_{status}")


def test_account_rested_until_future_blocks(w):
    w.account.rested_until = w.now + timedelta(hours=6)
    assert_blocked(w.run(), "health", "health:account_resting")


def test_subscription_lapsed_blocks(w):
    w.account.subscription_status = "past_due"
    assert_blocked(w.run(), "health", "health:subscription_past_due")


@pytest.mark.parametrize("scope", ["global", "channel", "account", "campaign", "pool"])
def test_kill_switch_blocks(w, scope):
    ref = {
        "global": "",
        "channel": w.channel,
        "account": w.account.id,
        "campaign": w.campaign.id,
        "pool": w.pool.id,
    }[scope]
    w.session.add(KillSwitch(scope=scope, scope_ref=ref, engaged=True, reason="test"))
    assert_blocked(w.run(), "health", f"health:kill_switch:{scope}")


def test_disengaged_or_other_kill_switch_does_not_block(w):
    w.session.add(KillSwitch(scope="global", engaged=False))
    w.session.add(KillSwitch(scope="channel", scope_ref="linkedin", engaged=True))
    assert_passes(w.run())


def test_daily_volume_exhausted_blocks(w):
    w.account.current_daily_volume = 2
    w.add_sent(lead=w.other_lead)
    w.add_sent(lead=w.other_lead, body="A different note to Zenith Autos.")
    assert_blocked(w.run(), "health", "health:daily_volume_exhausted")


def test_daily_volume_counts_the_accounts_local_day(w):
    # clock: Mon 9 Nov 08:00 UTC = 12:00 Dubai. 20:30 UTC Sunday = 00:30 Monday Dubai (counts);
    # 19:30 UTC Sunday = 23:30 Sunday Dubai (does not).
    w.account.current_daily_volume = 1
    w.add_sent(lead=w.other_lead, sent_at=datetime(2026, 11, 8, 19, 30, tzinfo=UTC))
    assert_passes(w.run())
    w.add_sent(
        lead=w.other_lead, body="Another Zenith note.", sent_at=datetime(2026, 11, 8, 20, 30, tzinfo=UTC)
    )
    assert_blocked(w.run(), "health", "health:daily_volume_exhausted")


def test_platform_daily_limit_reached_blocks(w):
    w.account.platform_limit = {"daily": 1}
    w.add_sent(lead=w.other_lead)
    assert_blocked(w.run(), "health", "health:platform_daily_limit")


def test_domain_volume_exhausted_blocks(w):
    dom = SendingDomain(domain="paralax-mail.com", pool_id=w.pool.id, current_daily_volume=1)
    w.session.add(dom)
    w.session.flush()
    w.account.domain_id = dom.id
    other = w.add_account()
    other.domain_id = dom.id
    w.add_sent(lead=w.other_lead, account=other)
    assert_blocked(w.run(), "health", "health:domain_daily_volume_exhausted")


def test_previous_thread_on_banned_account_blocks(w):
    banned = w.add_account(status="banned")
    w.session.add(
        Thread(
            lead_id=w.lead.id,
            channel=w.channel,
            sending_account_id=banned.id,
            provider_thread_id="pt-banned-1",
        )
    )
    assert_blocked(w.run(), "health", "health:lead_thread_on_banned_account")


def test_pool_paused_for_review_blocks(w):
    w.pool.status = "paused_for_review"
    assert_blocked(w.run(), "health", "health:pool_paused_for_review")


def test_missing_sending_account_blocks(w):
    w.message.sending_account_id = None
    w.thread.sending_account_id = None
    assert_blocked(w.run(), "health", "health:no_sending_account")


# ---- Gate 5: target verification ------------------------------------------------------------------


def test_unverified_contact_point_blocks(w):
    w.cp.verification = "unverified"
    assert_blocked(w.run(), "target", "target:contact_point_unverified")


def test_contact_point_of_another_person_blocks(w):
    w.message.contact_point_id = w.other_cp.id
    assert_blocked(w.run(), "target", "target:contact_point_other_person")


def test_thread_of_another_lead_blocks(w):
    other_thread = Thread(
        lead_id=w.other_lead.id,
        channel=w.channel,
        sending_account_id=w.account.id,
        provider_thread_id="pt-other-lead",
    )
    w.session.add(other_thread)
    w.session.flush()
    w.message.thread_id = other_thread.id
    assert_blocked(w.run(), "target", "target:thread_other_lead")


def test_missing_contact_point_fails_closed(w):
    w.message.contact_point_id = None
    assert_blocked(w.run(), "target", "target:contact_point_missing")


def test_contact_point_on_wrong_channel_blocks(w):
    w.cp.channel = "whatsapp"
    assert_blocked(w.run(), "target", "target:contact_point_channel_mismatch")


def test_foreign_platform_thread_is_refused(wa):
    from paralax.db.models import ForeignThread

    wa.session.add(
        ForeignThread(
            channel="whatsapp", provider_thread_id=wa.thread.provider_thread_id, note="DubiCars dealer chat"
        )
    )
    assert_blocked(wa.run(), "target", "target:foreign_thread")


def test_provider_thread_id_that_is_not_ours_is_refused(wa):
    wa.message.thread_id = None
    assert_blocked(
        wa.run(provider_thread_id="dubicars-chat-123"), "target", "target:provider_thread_not_ours"
    )


# ---- Gate 6: content ------------------------------------------------------------------------------


def test_link_in_first_message_blocks(w):
    w.set_body(_insert_before_question(BODY, "Details at https://paralax.ai/r/acme."))
    assert_blocked(w.run(), "content", "content:link_in_first_message")


def test_bare_domain_in_first_message_blocks(w):
    w.set_body(_insert_before_question(BODY, "See paralax.ai for details."))
    assert_blocked(w.run(), "content", "content:link_in_first_message")


def test_booking_ask_in_first_message_blocks(w):
    w.set_body(
        BODY.replace(
            "Want to see how you compare with nearby dealers?", "Can we book a call this week to compare?"
        )
    )
    assert_blocked(w.run(), "content", "content:booking_ask_in_first_message")


def test_empty_template_field_blocks(w):
    w.set_body(BODY.replace("Hi Feras,", "Hi {first_name},"))
    assert_blocked(w.run(), "content", "content:empty_template_field")


def test_wrong_first_name_blocks(w):
    w.set_body(BODY.replace("Hi Feras,", "Hi Omar,"))
    assert_blocked(w.run(), "content", "content:wrong_recipient_name")


def test_other_campaign_company_named_blocks(w):
    w.set_body(BODY.replace("we mystery-shopped Acme Motors", "we mystery-shopped Zenith Autos"))
    assert_blocked(w.run(), "content", "content:other_company_named")


def test_first_touch_without_measured_finding_is_offer_led(w):
    # owner, 6 Dec 2026 (CW-070): a first message may lead with our offer's result instead of a finding
    w.finding.kind = "public_fact"
    w.finding.source_url = "https://acmemotors.ae/about"
    report = w.run()
    assert "content:no_measured_finding" not in [b.reason for b in report.blocks if b.gate == "content"]


def test_an_offer_led_linkedin_invite_note_is_still_refused_as_a_pitch(li):
    # owner, 6 Dec 2026: invite notes stay non-salesy
    li.finding.kind = "public_fact"
    li.set_body(
        "Hi Feras, Ronit from Paralax. We helped a dealer answer faster. Happy to demo for Acme Motors?"
    )
    assert_blocked(li.run(), "compliance", "compliance:linkedin_note_pitch", also=("content", "evidence"))


def test_near_duplicate_of_a_colleagues_message_blocks(w):
    colleague = w.add_account()  # not relevant: same company is what matters
    from paralax.db.models import Lead, Person

    p = Person(company_id=w.company.id, full_name="Rami Khoury")
    w.session.add(p)
    w.session.flush()
    lead2 = Lead(campaign_id=w.campaign.id, person_id=p.id, campaign_company_id=w.cc.id)
    w.session.add(lead2)
    w.session.flush()
    w.add_sent(lead=lead2, account=colleague, body=BODY.replace("Feras", "Rami"))
    assert_blocked(w.run(), "content", "content:too_similar_to_company_message")


def test_too_many_words_blocks_and_policy_override_allows(w):
    long = _insert_before_question(
        BODY,
        "We looked at enquiry handling across the whole showroom network, "
        "including evenings, weekends, Arabic enquiries and follow-ups after "
        "a test drive, because that is where most leads are lost today, and "
        "where a faster and friendlier answer usually wins the sale for the "
        "dealer who replies first.",
    )
    w.set_body(long)
    assert_blocked(w.run(), "content", "content:too_many_words:email")
    w.session.add(Policy(campaign_id=w.campaign.id, default_key="content.max_words.email", value=120))
    w.message.status = "approved"
    assert_passes(w.run())


def test_two_questions_block(w):
    w.set_body(_insert_before_question(BODY, "Did you know?"))
    assert_blocked(w.run(), "content", "content:not_exactly_one_question")


def test_price_in_first_message_blocks(w):
    w.set_body(_insert_before_question(BODY, "It costs AED 500."))
    w.brief.offer_price_hint = "AED 500 per month"
    assert_blocked(w.run(), "content", "content:price_in_first_message")


def test_attachment_in_first_message_blocks(w):
    assert_blocked(w.run(attachments=["report.pdf"]), "content", "content:attachment_in_first_message")


def test_banned_phrase_blocks(w):
    w.set_body(BODY.replace("Hi Feras, ", "Hi Feras, I hope this email finds you well. "))
    assert_blocked(w.run(), "content", "content:banned_phrase:")


# ---- Gate 7: decisions ----------------------------------------------------------------------------


def _decision(w, status: str) -> Decision:
    d = Decision(
        agent="copywriter",
        campaign_id=w.campaign.id,
        scope_type="lead",
        scope_ref={"lead_id": w.lead.id},
        default_key="content.attachments",
        default_value=False,
        proposed_value=True,
        status=status,
    )
    w.session.add(d)
    w.session.flush()
    return d


def test_unapproved_decision_applied_blocks(w):
    d = _decision(w, "pending")
    w.message.applied_decision_ids = [d.id]
    assert_blocked(w.run(), "decisions", f"decisions:not_approved:{d.id}")


def test_unknown_decision_applied_blocks(w):
    w.message.applied_decision_ids = ["00000000-0000-0000-0000-000000000000"]
    assert_blocked(w.run(), "decisions", "decisions:unknown_decision:")


def test_approved_decision_passes(w):
    d = _decision(w, "approved")
    w.message.applied_decision_ids = [d.id]
    assert_passes(w.run())


def test_decision_covered_by_active_policy_passes(w):
    d = _decision(w, "pending")
    w.session.add(Policy(campaign_id=None, default_key="content.attachments", value=True))
    w.message.applied_decision_ids = [d.id]
    assert_passes(w.run())


def test_approved_decision_for_another_lead_blocks(w):
    d = _decision(w, "approved")
    d.scope_ref = {"lead_id": w.other_lead.id}
    w.message.applied_decision_ids = [d.id]
    assert_blocked(w.run(), "decisions", "decisions:out_of_scope:")


# ---- Gate 8: compliance ---------------------------------------------------------------------------


@pytest.mark.parametrize("channel", CHANNELS)
@pytest.mark.usefixtures("opt_out_required")
def test_missing_opt_out_line_blocks(session, clock, channel):
    world = build_world(session, clock, channel=channel)
    world.set_body(BODY.replace("\nReply STOP to opt out.", ""))
    assert_blocked(world.run(), "compliance", "compliance:missing_opt_out")


@pytest.mark.usefixtures("opt_out_required")
def test_arabic_message_without_arabic_opt_out_blocks(w):
    w.message.language = "ar"
    assert_blocked(w.run(), "compliance", "compliance:missing_arabic_opt_out")


def test_arabic_message_with_both_opt_out_lines_passes(w):
    w.message.language = "ar"
    w.set_body(BODY + "\nللإلغاء، أرسل STOP.")
    assert_passes(w.run())


@pytest.mark.parametrize(
    "at",
    [
        datetime(2026, 11, 14, 4, 59, tzinfo=UTC),  # Saturday 08:59 Dubai (weekend email keeps the hours)
        datetime(2026, 11, 15, 14, 0, tzinfo=UTC),  # Sunday 18:00 Dubai
        datetime(2026, 11, 9, 16, 0, tzinfo=UTC),  # Monday 20:00 Dubai
        datetime(2026, 11, 9, 4, 59, tzinfo=UTC),  # Monday 08:59 Dubai
        datetime(2026, 11, 9, 14, 0, tzinfo=UTC),  # Monday 18:00 Dubai (end is exclusive)
    ],
)
def test_outside_uae_allowed_hours_blocks(w, at):
    w.clock.set(at)
    assert_blocked(w.run(), "compliance", "compliance:outside_allowed_hours")


@pytest.mark.parametrize(
    "at",
    [
        datetime(2026, 11, 14, 8, 0, tzinfo=UTC),  # Saturday 12:00 Dubai
        datetime(2026, 11, 15, 8, 0, tzinfo=UTC),  # Sunday 12:00 Dubai
    ],
)
def test_whatsapp_at_the_weekend_blocks(wa, at):
    """Owner decision 29 Nov 2026 opened the weekend to email only: WhatsApp still never goes out."""
    wa.clock.set(at)
    assert_blocked(wa.run(), "compliance", "compliance:outside_allowed_hours")


@pytest.mark.parametrize(
    "at",
    [
        datetime(2026, 11, 14, 8, 0, tzinfo=UTC),  # Saturday 12:00 Dubai
        datetime(2026, 11, 15, 8, 0, tzinfo=UTC),  # Sunday 12:00 Dubai
    ],
)
def test_email_at_the_weekend_in_hours_passes(w, at):
    """Owner decision 29 Nov 2026: email may go out on Saturday and Sunday, 09:00-18:00 Dubai."""
    w.clock.set(at)
    assert_passes(w.run())


def test_unknown_country_blocks(w):
    w.company.country = ""
    w.cp.value_normalized = "feras@acmemotors.com"
    assert_blocked(w.run(), "compliance", "compliance:unknown_country")


def test_country_without_pack_blocks(w):
    w.company.country = "FR"
    w.campaign.target_countries = ["AE", "FR"]
    assert_blocked(w.run(), "compliance", "compliance:no_pack:FR")


def test_country_not_targeted_by_campaign_blocks(w):
    w.campaign.target_countries = ["SA"]
    assert_blocked(w.run(), "compliance", "compliance:country_not_targeted:AE")


def test_country_falls_back_to_email_cctld(w):
    w.company.country = ""
    assert_passes(w.run())  # feras@acmemotors.ae -> AE


def test_sender_not_identified_blocks(w):
    w.set_body(BODY.replace("Ronit, Paralax\n", "Cheers\n"))
    assert_blocked(w.run(), "compliance", "compliance:sender_not_identified")


def test_whatsapp_cold_first_touch_switch_off_blocks_non_public_number(wa):
    wa.campaign.options = {"whatsapp_cold_first_touch": False}
    wa.cp.publicly_listed = False
    assert_blocked(wa.run(), "compliance", "compliance:whatsapp_not_public_number")


def test_whatsapp_cold_first_touch_on_by_owner_decision_allows_verified_number(wa):
    # Owner decision 2026-11-09: cold WhatsApp first touch is allowed (switch on by default).
    wa.cp.publicly_listed = False
    assert_passes(wa.run())


@pytest.mark.usefixtures("opt_out_required")
def test_whatsapp_cold_first_touch_never_skips_opt_out_line(wa):
    wa.cp.publicly_listed = False
    wa.set_body(wa.message.body.replace("Reply STOP to opt out.", ""))
    report = wa.run()
    assert not report.allowed
    assert any(b.gate == "compliance" for b in report.blocks)


def test_whatsapp_first_touch_with_attachment_blocks(wa):
    assert_blocked(
        wa.run(attachments=["video.mp4"]),
        "compliance",
        "compliance:whatsapp_first_touch_not_text_only",
        also=("content",),
    )


def test_whatsapp_broadcast_blocks(wa):
    assert_blocked(
        wa.run(recipients=["+971501234567", "+971502222222"]), "compliance", "compliance:whatsapp_broadcast"
    )


def _wa_follow_up(wa, n_prior: int):
    for i in range(n_prior):
        wa.add_sent(
            body=f"Earlier WhatsApp note number {'abc'[i]} with entirely different words {i}x.",
            sent_at=wa.now - timedelta(days=3 - i),
            is_first_touch=(i == 0),
            step=i,
        )
    wa.message.is_first_touch = False
    wa.message.sequence_step = n_prior


def test_whatsapp_second_message_passes(wa):
    _wa_follow_up(wa, 1)
    assert_passes(wa.run())


def test_whatsapp_third_unanswered_message_blocks(wa):
    _wa_follow_up(wa, 2)
    assert_blocked(wa.run(), "compliance", "compliance:whatsapp_max_unanswered")


def test_whatsapp_max_unanswered_policy_override(wa):
    _wa_follow_up(wa, 2)
    wa.session.add(Policy(campaign_id=wa.campaign.id, default_key="whatsapp.max_unanswered", value=3))
    assert_passes(wa.run())


def test_whatsapp_founder_personal_line_blocks(wa):
    wa.account.config = {"personal_line": True}
    assert_blocked(wa.run(), "compliance", "compliance:whatsapp_personal_line")


def test_linkedin_note_with_link_blocks(li):
    li.set_body(_insert_before_question(BODY, "More: www.paralax.ai"))
    assert_blocked(li.run(), "compliance", "compliance:linkedin_note_link", also=("content",))


def test_linkedin_note_with_pitch_blocks(li):
    li.set_body(_insert_before_question(BODY, "Happy to give a demo."))
    assert_blocked(li.run(), "compliance", "compliance:linkedin_note_pitch")


def test_linkedin_message_before_connection_blocks(li):
    assert_blocked(
        li.run(linkedin_kind="message", linkedin_connected=False),
        "compliance",
        "compliance:linkedin_not_connected",
    )


def test_linkedin_message_after_connection_passes(li):
    assert_passes(li.run(linkedin_kind="message", linkedin_connected=True))


def test_linkedin_invite_limit_blocks(li):
    li.account.platform_limit = {"daily_invites": 1}
    li.add_sent(lead=li.other_lead, is_first_touch=True)
    assert_blocked(li.run(), "compliance", "compliance:linkedin_invite_limit")


# ---- fail closed ----------------------------------------------------------------------------------


@pytest.mark.parametrize("gate_name", [name for name, _ in runner.GATES])
def test_a_gate_raising_an_exception_blocks(w, monkeypatch, gate_name):
    module = dict(runner.GATES)[gate_name]

    def boom(ctx):
        raise RuntimeError("bug")

    monkeypatch.setattr(module, "check", boom)
    assert_blocked(w.run(), gate_name, f"gate:{gate_name}:error")


def test_context_failure_blocks(w, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(runner, "build_context", boom)
    assert_blocked(w.run(), "context", "gate:context:error")
    assert w.message.status == "blocked"


def test_prospect_and_offer_claim_texts_are_in_the_body():
    assert PROSPECT_CLAIM in BODY and OFFER_CLAIM in BODY


def test_brief_without_channels_allowed_blocks(w):
    w.brief.limits = {k: v for k, v in w.brief.limits.items() if k != "channels_allowed"}
    assert_blocked(w.run(), "dnc", "dnc:channel_not_allowed")


def test_brief_with_empty_channels_allowed_blocks(w):
    # owner report 9 Nov: a brief page showed "Channels: none" while emails went out. That was the page
    # reading the wrong key; the gate must block when the allow-list really is empty.
    w.brief.limits = {**w.brief.limits, "channels_allowed": []}
    assert_blocked(w.run(), "dnc", "dnc:channel_not_allowed")


def test_legacy_channels_key_does_not_allow_sends(w):
    # only channels_allowed counts; a "channels" key (never written by the brief form) is ignored, fail closed
    limits = {k: v for k, v in w.brief.limits.items() if k != "channels_allowed"}
    w.brief.limits = {**limits, "channels": ["email", "whatsapp", "linkedin"]}
    assert_blocked(w.run(), "dnc", "dnc:channel_not_allowed")


def test_go_live_hold_blocks_every_gated_send(w):
    """Owner, 10 Nov 2026: campaigns run in testing mode; nothing reaches a real company until Go live."""
    w.session.add(KillSwitch(scope="go_live_hold", engaged=True, reason="testing"))
    assert_blocked(w.run(), "health", "health:go_live_hold")


# ---- owner-set limits (owner, 12 Dec 2026; docs/superpowers/specs/2026-12-12-campaign-limits-design.md) ----
# Unset = today's numbers (every test above). Set on the campaign (options["limits"]) or the account
# (config["limits"]) = the owner's numbers, always inside the legal floor and the locked rules.

SAT_10_DUBAI = datetime(2026, 11, 14, 6, 0, tzinfo=UTC)  # Saturday 10:00 Dubai
MON_22_DUBAI = datetime(2026, 11, 9, 18, 0, tzinfo=UTC)  # Monday 22:00 Dubai
ALL_WEEK = [0, 1, 2, 3, 4, 5, 6]


def _campaign_limits(world, **values):
    world.campaign.options = {**(world.campaign.options or {}), "limits": values}


def _account_limits(world, account=None, **values):
    acc = account or world.account
    acc.config = {**(acc.config or {}), "limits": values}


def test_campaign_hours_allow_a_saturday_whatsapp_first_message(wa):
    wa.clock.set(SAT_10_DUBAI)
    assert_blocked(wa.run(), "compliance", "compliance:outside_allowed_hours")  # unset: today's rule
    _campaign_limits(wa, hours={"whatsapp": {"days": ALL_WEEK}})
    assert_passes(wa.run())


def test_legal_floor_holds_even_if_stored_values_are_wrong(wa):
    """TDRA: nothing after 21:00 Dubai, whatever a hand-written campaign setting says."""
    _campaign_limits(wa, hours={"whatsapp": {"days": ALL_WEEK, "first": ["06:00", "23:00"]}})
    wa.clock.set(MON_22_DUBAI)
    assert_blocked(wa.run(), "compliance", "compliance:outside_allowed_hours")
    wa.clock.set(datetime(2026, 11, 9, 3, 30, tzinfo=UTC))  # Monday 07:30 Dubai
    assert_blocked(wa.run(), "compliance", "compliance:outside_allowed_hours")
    wa.clock.set(datetime(2026, 11, 9, 16, 30, tzinfo=UTC))  # Monday 20:30 Dubai: inside both
    assert_passes(wa.run())


def _message_to_the_same_number_from_another_campaign(wa, sent_at):
    from paralax.db.models import Campaign, CampaignCompany, Company, ContactPoint, Lead, Message, Person

    camp = Campaign(name="Another campaign", status="active", target_countries=["AE"])
    company = Company(name="Elsewhere Trading", normalized_domain="elsewhere.ae", country="AE")
    wa.session.add_all([camp, company])
    wa.session.flush()
    cc = CampaignCompany(campaign_id=camp.id, company_id=company.id, in_approved_target_list=True)
    person = Person(company_id=company.id, full_name="Feras Haddad")
    wa.session.add_all([cc, person])
    wa.session.flush()
    lead = Lead(campaign_id=camp.id, person_id=person.id, campaign_company_id=cc.id)
    cp = ContactPoint(
        person_id=person.id,
        company_id=company.id,
        channel="whatsapp",
        value_normalized=wa.cp.value_normalized,
    )
    wa.session.add_all([lead, cp])
    wa.session.flush()
    m = Message(
        lead_id=lead.id,
        channel="whatsapp",
        direction="out",
        sending_account_id=wa.account.id,
        contact_point_id=cp.id,
        body="A note from another campaign, worded differently.",
        status="sent",
        sent_at=sent_at,
    )
    wa.session.add(m)
    wa.session.flush()
    return m


def test_whatsapp_per_person_from_campaign(wa):
    """The sending campaign's per-person numbers decide; the count is over every message to the number."""
    _message_to_the_same_number_from_another_campaign(wa, wa.now - timedelta(hours=2))
    assert_blocked(wa.run(), "compliance", "compliance:whatsapp_recipient_daily_cap")  # unset: 1 a day
    _campaign_limits(wa, whatsapp_per_person_day=2)
    assert_passes(wa.run())  # the second message today
    m = wa.add_sent(sent_at=wa.now - timedelta(hours=1))
    m.contact_point_id = wa.cp.id
    wa.session.flush()
    assert_blocked(wa.run(), "compliance", "compliance:whatsapp_recipient_daily_cap")  # the third


def test_whatsapp_campaign_max_unanswered_wins_over_the_policy(wa):
    _wa_follow_up(wa, 2)
    wa.session.add(Policy(campaign_id=wa.campaign.id, default_key="whatsapp.max_unanswered", value=3))
    assert_passes(wa.run())  # the policy still works when the campaign sets nothing
    _campaign_limits(wa, whatsapp_max_unanswered=2)
    assert_blocked(wa.run(), "compliance", "compliance:whatsapp_max_unanswered")


def test_linkedin_unanswered_from_campaign(li):
    li.add_sent(sent_at=li.now - timedelta(days=2), step=1)  # one LinkedIn message, no answer yet
    li.message.is_first_touch = False
    li.message.sequence_step = 2
    follow_up = {"linkedin_kind": "message", "linkedin_connected": True}
    assert_blocked(li.run(**follow_up), "compliance", "compliance:linkedin_max_unanswered")  # unset: 1
    _campaign_limits(li, linkedin_max_unanswered=2)
    assert_passes(li.run(**follow_up))


def test_account_invites_a_week_is_what_the_gate_and_the_planner_count(li):
    """invites_left (planner) and the compliance gate read the same account value: 100 a week, 85 sent."""
    from paralax.orchestrator.linkedin_budget import invites_left

    for i in range(85):
        m = li.add_sent(
            lead=li.other_lead,
            body=f"Invite {i}",
            sent_at=li.now - timedelta(days=1 + i % 6, minutes=i),
            is_first_touch=True,
        )
        m.linkedin_kind = "connection_note"
    li.session.flush()
    assert_blocked(li.run(), "compliance", "compliance:linkedin_invite_limit")  # unset: 80 a week
    assert invites_left(li.session, li.account, li.now) == 0
    _account_limits(li, mode="full", invites_per_week=100)
    assert_passes(li.run())
    assert invites_left(li.session, li.account, li.now) == 15


@pytest.mark.parametrize("channel", CHANNELS)
def test_health_gate_uses_account_daily_actions(session, clock, channel):
    """Every channel: the account's daily actions (owner-set) replace its daily volume at the health gate."""
    world = build_world(session, clock, channel=channel)
    world.account.current_daily_volume = 10
    for i in range(10):
        world.add_sent(lead=world.other_lead, body=f"Note {i} to Zenith, a different wording.")
    assert_blocked(world.run(), "health", "health:daily_volume_exhausted")  # unset: the daily volume
    _account_limits(world, mode="full", daily_actions=40)
    assert_passes(world.run())  # the 11th send today


def test_a_throttled_account_keeps_its_daily_volume_at_the_gate(wa):
    wa.account.current_daily_volume = 10
    wa.account.health = {"state": "throttled"}
    _account_limits(wa, mode="full", daily_actions=40)
    for i in range(10):
        wa.add_sent(lead=wa.other_lead, body=f"Note {i} to Zenith, a different wording.")
    assert_blocked(wa.run(), "health", "health:daily_volume_exhausted")


def test_email_inbox_warmup_off(w):
    w.account.config = {"cold_sends_from": (w.now + timedelta(days=5)).date().isoformat()}
    assert_blocked(w.run(), "health", "health:email_warming_up_until")  # default: the inbox waits
    _account_limits(w, mode="full")
    assert_passes(w.run())


def _every_limit_off(world):
    _account_limits(
        world,
        mode="full",
        daily_actions=100000,
        whatsapp_new_chats_per_day=100000,
        email_per_inbox_per_day=100000,
        invites_per_day=100000,
        invites_per_week=100000,
        pending_max=100000,
        min_gap_seconds=0,
    )
    _campaign_limits(
        world,
        hours={ch: {"days": ALL_WEEK, "first": ["08:00", "21:00"], "friday_end": "none"} for ch in CHANNELS},
        whatsapp_per_person_day=100000,
        whatsapp_per_person_week=100000,
        whatsapp_max_unanswered=100000,
        linkedin_max_unanswered=100000,
    )


@pytest.mark.parametrize("locked", ["dnc", "stop", "never_send_from"])
def test_locked_rules_hold_with_every_limit_off(wa, monkeypatch, locked):
    _every_limit_off(wa)
    wa.clock.set(SAT_10_DUBAI)  # a Saturday: only the campaign's own hours allow it, so the limits are live
    assert_passes(wa.run())
    if locked == "dnc":
        suppress(wa.session, type="phone", value=wa.cp.value_normalized, reason="manual", clock=wa.clock)
        assert_blocked(wa.run(), "dnc", "dnc:suppressed:phone:manual")
    elif locked == "stop":
        suppress_person_everywhere(wa.session, wa.person.id, "opt_out", source="inbound:STOP", clock=wa.clock)
        assert_blocked(wa.run(), "dnc", "dnc:suppressed:")
    else:
        monkeypatch.setenv("PARALAX_NEVER_SEND_FROM", wa.account.address)
        assert_blocked(wa.run(), "health", "health:never_send_from_this_number")
