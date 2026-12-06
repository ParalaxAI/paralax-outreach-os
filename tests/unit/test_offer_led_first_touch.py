"""Owner decision 6 Dec 2026 (CW-070): offer-led first messages, always allowed (no switch).

About 65% of first messages lead with a fact about the company; the rest, and any with no measured finding,
lead with the result sentence in OUR offer and may end without a question. Its numbers must still come
from the approved offer. LinkedIn invite notes stay non-salesy.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace as NS

from paralax.agents.copywriter.information import build_brief, leads_with_offer, offer_result_sentence
from paralax.domain.checklist import ContentContext, default_content_blocks, locked_content_blocks
from paralax.domain.evidence import allowlist_from_brief, check_evidence
from paralax.llm import FakeLLM
from tests.agents.copywriter.helpers import NOW, case_input, defaults, run

SAMPLE = (
    "Hi Malachi, Harman from Paralax AI. We helped a real estate team cut WhatsApp reply time from 5 "
    "hours to 15 minutes, with replies sent automatically. Thought it could fit "
    "Fairdeal International Real Estate. Happy to demo."
)
COMPANY = "Fairdeal International Real Estate"
CLAIM = "We helped a real estate team cut WhatsApp reply time from 5 hours to 15 minutes"
OFFER = (
    "AI agent that answers WhatsApp enquiries automatically. We helped a real estate team cut WhatsApp reply "
    "time from 5 hours to 15 minutes."
)


def _ctx(channel: str, *, offer_led: bool) -> ContentContext:
    return ContentContext(
        body=SAMPLE,
        channel=channel,
        is_first_touch=True,
        recipient_first_name="Malachi",
        company_name=COMPANY,
        cited_measured_count=0,
        offer_led=offer_led,
    )


def test_the_owners_sample_passes_the_content_rules_when_offer_led() -> None:
    for channel in ("whatsapp", "linkedin"):
        ctx = _ctx(channel, offer_led=True)
        assert locked_content_blocks(ctx) == [], channel
        assert default_content_blocks(ctx) == [], channel


def test_a_message_that_is_not_offer_led_keeps_the_old_rules() -> None:
    ctx = _ctx("whatsapp", offer_led=False)
    assert "content:no_measured_finding" in locked_content_blocks(ctx)
    assert "content:not_exactly_one_question" in default_content_blocks(ctx)


def test_offer_led_still_blocks_links_booking_asks_and_two_questions() -> None:
    for body, reason in (
        (SAMPLE + " https://paralax.ai/demo", "content:link_in_first_message"),
        (SAMPLE.replace("Happy to demo.", "Book a demo with me."), "content:booking_ask_in_first_message"),
    ):
        ctx = ContentContext(
            body=body,
            channel="whatsapp",
            is_first_touch=True,
            recipient_first_name="Malachi",
            company_name=COMPANY,
            offer_led=True,
        )
        assert reason in locked_content_blocks(ctx)
    two = ContentContext(
        body=SAMPLE.replace("Happy to demo.", "Does that fit? Want a demo?"),
        channel="whatsapp",
        is_first_touch=True,
        recipient_first_name="Malachi",
        company_name=COMPANY,
        offer_led=True,
    )
    assert "content:not_exactly_one_question" in default_content_blocks(two)


def test_its_numbers_must_be_in_the_offer() -> None:
    now = datetime(2026, 12, 7, 6, 0, tzinfo=UTC)
    allow = allowlist_from_brief(
        NS(offer=OFFER, offer_price_hint="", direction="", goal_metric="", goal_number=None)
    )
    claim = NS(
        about="offer",
        claim_text=CLAIM,
        finding_id=None,
    )
    ok = check_evidence(SAMPLE, [claim], {}, allow, company_id="c1", now=now, prospect_names=[COMPANY])
    assert ok == []
    no_offer = check_evidence(SAMPLE, [claim], {}, [], company_id="c1", now=now, prospect_names=[COMPANY])
    assert any(r.startswith("evidence:unsupported_number") for r in no_offer)


def _no_finding_input() -> dict:
    inp = case_input("cw-015")
    inp["offer"] = {
        "text": OFFER,
        "allowlist": [{"value": 5, "unit": "hours"}, {"value": 15, "unit": "minutes"}],
    }
    return inp


def test_the_copywriter_writes_offer_led_instead_of_escalating() -> None:
    brief = build_brief(_no_finding_input(), defaults=defaults(), now=NOW)
    assert brief.offer_led and brief.escalation is None and "CW-070" in brief.rule_ids
    assert brief.offer_result == CLAIM + "."


def test_never_offer_led_in_a_linkedin_invite_note() -> None:
    inp = _no_finding_input()
    inp["channel"] = "linkedin_note"
    brief = build_brief(inp, defaults=defaults(), now=NOW)
    assert not brief.offer_led and brief.escalation == "no_measured_finding"


def test_the_result_sentence_needs_a_result_and_a_number() -> None:
    assert offer_result_sentence(OFFER) == CLAIM + "."
    assert offer_result_sentence("AI front desk, first reply in under 2 minutes") == ""
    assert offer_result_sentence("We helped a clinic answer faster.") == ""


def test_about_a_third_lead_with_the_offer_and_the_pick_is_stable() -> None:
    ids = [f"lead-{i}" for i in range(3000)]
    share = sum(leads_with_offer(i, 0.65) for i in ids) / len(ids)
    assert 0.30 < share < 0.40
    assert [leads_with_offer(i, 0.65) for i in ids[:50]] == [leads_with_offer(i, 0.65) for i in ids[:50]]
    assert not any(leads_with_offer(i, 1.0) for i in ids) and all(leads_with_offer(i, 0.0) for i in ids)


def test_a_lead_with_a_finding_can_still_be_offer_led() -> None:
    inp = case_input("cw-001")
    inp["offer"] = {
        "text": OFFER,
        "allowlist": [{"value": 5, "unit": "hours"}, {"value": 15, "unit": "minutes"}],
    }
    picks = []
    for i in range(40):
        inp["lead_id"] = f"lead-{i}"
        b = build_brief(inp, defaults=defaults(), now=NOW)
        assert b.escalation is None
        picks.append(b.offer_led)
    assert any(picks) and not all(picks)
    inp.pop("lead_id")  # eval cases carry no lead: always the company-fact message
    assert not build_brief(inp, defaults=defaults(), now=NOW).offer_led


def test_without_an_offer_result_it_still_escalates() -> None:
    inp = _no_finding_input()
    inp["offer"] = {"text": "AI agent that answers WhatsApp enquiries automatically.", "allowlist": []}
    brief = build_brief(inp, defaults=defaults(), now=NOW)
    assert not brief.offer_led and brief.escalation == "no_measured_finding"


def test_an_offer_led_draft_goes_through_the_copywriters_own_checks() -> None:
    inp = _no_finding_input()
    inp["channel"] = "whatsapp"
    first = str((inp.get("person") or {}).get("first_name") or "there")
    company = str((inp.get("company") or {}).get("name") or "")
    sender = str((inp.get("sender") or {}).get("name") or "Ali")
    body = (
        f"Hi {first}, {sender} from Paralax. We helped a real estate team cut WhatsApp reply time from "
        f"5 hours to 15 minutes, with replies sent automatically. Thought it could fit {company}. "
        "Happy to demo."
    )
    draft = {
        "subject": "",
        "body": body,
        "language": "en",
        "claims": [
            {
                "claim_text": CLAIM,
                "about": "offer",
                "fact_id": None,
                "allowlist_value": 5,
                "allowlist_unit": "hours",
            }
        ],
        "rule_ids": ["CW-070"],
        "hook_used": None,
        "angle": "offer_led",
        "framing": "gain",
        "structure": "sop",
        "why": "no finding yet, so the offer's result leads",
    }
    out = run(FakeLLM({"copywriter.write": draft, "copywriter.rewrite": draft}), inp).output
    assert out["decision"] == "write", out.get("self_check") or out
    assert "STOP" not in out["message"]["body"] and "5 hours" in out["message"]["body"]
