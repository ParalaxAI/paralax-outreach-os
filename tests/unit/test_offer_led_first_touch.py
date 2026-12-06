"""Owner decision 6 Dec 2026: offer-led first messages, behind a per-campaign switch that is on by default.

A first message may lead with a result from OUR offer instead of a measured finding about the company, and
may end without a question. Its numbers must still come from the approved offer, and it never claims
anything about the company itself.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace as NS

from paralax.agents.copywriter.information import build_brief
from paralax.domain.checklist import ContentContext, default_content_blocks, locked_content_blocks
from paralax.domain.evidence import allowlist_from_brief, check_evidence
from paralax.llm import FakeLLM
from paralax.services.campaign_options import offer_led_first_touch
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


def test_the_switch_is_on_by_default_and_can_be_turned_off() -> None:
    assert offer_led_first_touch(NS(options={})) is True
    assert offer_led_first_touch(NS(options=None)) is True
    assert offer_led_first_touch(None) is True
    assert offer_led_first_touch(NS(options={"offer_led_first_touch": False})) is False


def test_the_owners_sample_passes_the_content_rules_when_offer_led() -> None:
    for channel in ("whatsapp", "linkedin"):
        ctx = _ctx(channel, offer_led=True)
        assert locked_content_blocks(ctx) == [], channel
        assert default_content_blocks(ctx) == [], channel


def test_without_the_switch_the_old_rules_still_block_it() -> None:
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


def _no_finding_input(*, ok: bool) -> dict:
    inp = case_input("cw-015")
    inp["offer"] = {
        "text": OFFER,
        "allowlist": [{"value": 5, "unit": "hours"}, {"value": 15, "unit": "minutes"}],
    }
    inp["offer_led_ok"] = ok
    return inp


def test_the_copywriter_writes_offer_led_instead_of_escalating() -> None:
    brief = build_brief(_no_finding_input(ok=True), defaults=defaults(), now=NOW)
    assert brief.offer_led and brief.escalation is None and "CW-070" in brief.rule_ids
    off = build_brief(_no_finding_input(ok=False), defaults=defaults(), now=NOW)
    assert not off.offer_led and off.escalation == "no_measured_finding"


def test_without_an_offer_result_it_still_escalates() -> None:
    inp = _no_finding_input(ok=True)
    inp["offer"] = {"text": "AI agent that answers WhatsApp enquiries automatically.", "allowlist": []}
    brief = build_brief(inp, defaults=defaults(), now=NOW)
    assert not brief.offer_led and brief.escalation == "no_measured_finding"


def test_an_offer_led_draft_goes_through_the_copywriters_own_checks() -> None:
    inp = _no_finding_input(ok=True)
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
