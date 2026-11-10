"""Research Planner (owner decision M1, PR-046): the Proxy Researcher plans HOW to research each campaign.

Covers: plans for 8 industries (two not in the industry table: veterinary clinics and B2B SaaS), with the
model (FakeLLM test model) and without it (table + keyword fallback); the car-dealer plan choosing
``whatsapp_enquiry``; owner instructions followed; locked-rule instructions refused with the rule, the reason
and the closest allowed alternative (never silently ignored); new methods as Gate 4 proposals with the PR-045
fields; the method registry ("method not available yet").
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.proxy_researcher import method_registry as reg
from paralax.agents.proxy_researcher.planner import (
    TASK,
    PlanContext,
    build_plan,
    infer_industry,
    read_guidance,
)
from paralax.llm.fake import FakeLLM

KB = KnowledgeBase.load("proxy_researcher")
DEFAULTS = EffectiveDefaults("proxy_researcher", base=KB.defaults)
MENU = set(KB.defaults["methods"]["approved"])

BRIEFS: dict[str, dict[str, str]] = {
    "used_car_dealers": {
        "direction": "Used-car dealers lose buyers because WhatsApp enquiries wait hours for a first reply.",
        "offer": "WhatsApp lead handling for dealers: first reply in under 2 minutes, English and Arabic.",
    },
    "clinics": {
        "direction": "Dental clinics lose patients who cannot get an appointment quickly.",
        "offer": "Booking automation that offers the next free slot instantly.",
    },
    "real_estate_brokers": {
        "direction": "Real estate brokers reply slowly to property enquiries from portals.",
        "offer": "An assistant that answers every property enquiry within minutes.",
    },
    "jewellery_accounting": {
        "direction": "Jewellery brands struggle to send VAT invoices and refund paperwork on time.",
        "offer": "Outsourced accounting that issues invoices the same day.",
    },
    "veterinary_clinics": {  # not in the industry table
        "direction": "Veterinary clinics keep pet owners waiting days for an appointment.",
        "offer": "Online booking and reminders that fill the next free slot automatically.",
    },
    "b2b_saas": {  # not in the industry table
        "direction": "B2B SaaS companies answer demo requests a day late and lose deals.",
        "offer": "An AI SDR that replies to every inbound demo request within 5 minutes.",
    },
    "restaurants": {  # not in the industry table
        "direction": "Restaurants miss table enquiries that come in on WhatsApp during service.",
        "offer": "A WhatsApp assistant that answers enquiries in seconds.",
    },
    "accounting_firms": {  # not in the industry table (only the jewellery row is)
        "direction": "Accounting firms leave new-client enquiries unanswered for days.",
        "offer": "Lead handling that replies to every enquiry within the hour.",
    },
}
EXPECTED_PRIMARY = {
    "used_car_dealers": "whatsapp_enquiry",
    "clinics": "booking_flow_check",
    "real_estate_brokers": "whatsapp_enquiry",
    "jewellery_accounting": "email_enquiry",
    "veterinary_clinics": "booking_flow_check",
    "b2b_saas": "web_form_enquiry",
    "restaurants": "whatsapp_enquiry",
    "accounting_firms": "web_form_enquiry",
}


def _pc(industry: str, guidance: str = "", **kw: Any) -> PlanContext:
    b = BRIEFS[industry]
    label, key = infer_industry(b["direction"], b["offer"])
    return PlanContext(
        campaign_id="c1",
        campaign_name="test",
        industry=label,
        industry_key=key,
        direction=b["direction"],
        offer=b["offer"],
        goal="10 meetings by 2026-12-31",
        countries=["AE"],
        guidance=guidance,
        **kw,
    )


@pytest.fixture
def whatsapp_not_built(monkeypatch):
    """The registry as it is before the whatsapp_enquiry module ships (restored after the test)."""
    methods = {k: v for k, v in reg._METHODS.items() if k != "whatsapp_enquiry"}
    monkeypatch.setattr(reg, "_METHODS", methods)
    monkeypatch.setattr(reg, "_TRIED", set())
    monkeypatch.setattr(reg, "MODULE_CANDIDATES", ())
    monkeypatch.setattr(reg, "EXTRA_CANDIDATES", {})


# ------------------------------------------------------------------------------------------- the test model

# What a model might answer per industry (the test model reads the brief from the prompt it is given).
MODEL_ANSWERS: dict[str, dict[str, Any]] = {
    "used_car_dealers": {
        "industry": "used-car dealers",
        "moment": "first_reply_to_buyer",
        "metric": "first_human_reply_working_minutes",
        "moment_sentence": "The moment is the first reply a buyer gets to a WhatsApp enquiry.",
        "methods": [
            {
                "method": "whatsapp_enquiry",
                "role": "primary",
                "reason": "Buyers enquire from the listing's WhatsApp button.",
            },
            {"method": "google_reviews", "role": "supporting", "reason": "Reviews mention slow replies."},
            {"method": "website_check", "role": "supporting", "reason": "Is there a WhatsApp button?"},
        ],
        "qualifier_feeds": [{"finding": "first human reply in working minutes", "use": "soft intent"}],
        "risks": ["Dealers may answer from personal numbers."],
    },
    "clinics": {
        "industry": "dental clinics",
        "moment": "getting_an_appointment",
        "methods": [
            {
                "method": "booking_flow_check",
                "role": "primary",
                "reason": "Earliest slot on the public booking page.",
            },
            {"method": "whatsapp_enquiry", "role": "supporting", "reason": "Patients also ask on WhatsApp."},
            {"method": "google_reviews", "role": "supporting", "reason": "Waiting-time complaints."},
        ],
    },
    "real_estate_brokers": {
        "industry": "real estate brokers",
        "moment": "first_reply_to_property_enquiry",
        "methods": [
            {
                "method": "whatsapp_enquiry",
                "role": "primary",
                "reason": "Portal listings carry a WhatsApp button.",
            },
            {"method": "job_posts", "role": "supporting", "reason": "Hiring sales agents."},
        ],
    },
    "jewellery_accounting": {
        "industry": "jewellery brands",
        "moment": "tax_invoice_or_refund_paperwork_request",
        "methods": [
            {"method": "email_enquiry", "role": "primary", "reason": "Ask for a VAT invoice by email."},
            {"method": "public_records", "role": "supporting", "reason": "Trade licence facts."},
        ],
    },
    "veterinary_clinics": {
        "industry": "veterinary clinics",
        "moment": "getting_an_appointment",
        "methods": [
            {"method": "booking_flow_check", "role": "primary", "reason": "Vets publish online booking."},
            {"method": "whatsapp_enquiry", "role": "supporting", "reason": "Pet owners message on WhatsApp."},
            {"method": "google_reviews", "role": "supporting", "reason": "Complaints about waiting."},
        ],
    },
    "b2b_saas": {
        "industry": "B2B SaaS companies",
        "moment": "first_reply_to_demo_request",
        "methods": [
            {
                "method": "web_form_enquiry",
                "role": "primary",
                "reason": "One genuine demo request on their form.",
            },
            {
                "method": "website_audit",
                "role": "supporting",
                "reason": "Chat widget or booking link present?",
            },
            {"method": "app_store_reviews", "role": "supporting", "reason": "Their mobile app's reviews."},
        ],
    },
    "restaurants": {
        "industry": "restaurants",
        "moment": "first_reply_to_enquiry",
        "methods": [
            {
                "method": "whatsapp_enquiry",
                "role": "primary",
                "reason": "Table enquiries arrive on WhatsApp.",
            },
            {"method": "social_comments", "role": "supporting", "reason": "Instagram comment replies."},
        ],
    },
    "accounting_firms": {
        "industry": "accounting firms",
        "moment": "first_reply_to_enquiry",
        "methods": [
            {"method": "web_form_enquiry", "role": "primary", "reason": "New clients use the contact form."},
            {"method": "email_enquiry", "role": "supporting", "reason": "Some firms list only an email."},
        ],
    },
}


def planner_model(answers: dict[str, dict[str, Any]] | None = None) -> FakeLLM:
    answers = answers or MODEL_ANSWERS

    def plan(*, system: str, user: str, schema: Any) -> dict[str, Any]:
        assert (
            "PR-045" in system and "owner" in system.lower()
        )  # the playbook and the M1 task are in the prompt
        brief = json.loads(user)
        assert "approved_method_menu" in brief and "worked_examples_not_the_decision" in brief
        for key, b in BRIEFS.items():
            if brief["problem"] == b["direction"]:
                return answers[key]
        raise AssertionError("unknown brief")

    return FakeLLM({TASK: plan}, label="planner-test")


def _check_plan(plan: dict[str, Any]) -> None:
    methods = plan["methods"]
    assert methods, plan
    assert sum(m["role"] == "primary" for m in methods) == 1, methods
    for m in methods:
        assert m["method"] in MENU, m  # PR-002: only the approved menu
        assert m["reason"].strip(), m  # a reason each
        assert m["plain"]
    assert plan["moment"]["sentence"] and plan["moment"]["metric"]
    assert plan["sample_size"] and plan["expected_cost"] and plan["expected_time"]
    assert plan["qualifier_feeds"] and plan["risks"]
    assert {"PR-001", "PR-002", "PR-003", "PR-045", "PR-046"} <= set(plan["rule_ids"])


# ------------------------------------------------------------------------------------------- industries


@pytest.mark.parametrize("industry", list(BRIEFS))
def test_plan_without_a_model_works_for_any_industry(industry: str) -> None:
    out = build_plan(_pc(industry), llm=FakeLLM({}), defaults=DEFAULTS, kb=KB)  # no canned answer: fallback
    plan = out.plan
    assert out.planned_by == "fallback" and plan["planned_by"] == "fallback"
    _check_plan(plan)
    primary = next(m for m in plan["methods"] if m["role"] == "primary")
    assert primary["method"] == EXPECTED_PRIMARY[industry], plan["methods"]
    in_table = industry in KB.defaults["methods"]["primary_per_industry"]
    assert plan["worked_example_used"] is in_table


@pytest.mark.parametrize("industry", list(BRIEFS))
def test_plan_with_the_model_for_each_industry(industry: str) -> None:
    out = build_plan(_pc(industry), llm=planner_model(), defaults=DEFAULTS, kb=KB)
    plan = out.plan
    assert out.planned_by == "llm"
    _check_plan(plan)
    want = [_name(m["method"]) for m in MODEL_ANSWERS[industry]["methods"]]
    assert [m["method"] for m in plan["methods"]] == want  # the model's choice is kept (names canonicalised)
    assert plan["moment"]["moment"] == MODEL_ANSWERS[industry]["moment"]
    assert not out.proposals and not plan["owner_instructions"]["refused"]


def _name(m: str) -> str:
    return {"website_check": "website_audit"}.get(m, m)


def test_two_industries_not_in_the_table_are_planned() -> None:
    table = KB.defaults["methods"]["primary_per_industry"]
    for industry in ("veterinary_clinics", "b2b_saas"):
        assert industry not in table
        plan = build_plan(_pc(industry), llm=None, defaults=DEFAULTS, kb=KB).plan
        assert plan["industry"] in ("veterinary clinics", "B2B SaaS companies")
    vet = build_plan(_pc("veterinary_clinics"), llm=None, defaults=DEFAULTS, kb=KB).plan
    assert vet["moment"]["moment"] == "getting_an_appointment"
    assert {"booking_flow_check", "whatsapp_enquiry"} <= {m["method"] for m in vet["methods"]}
    saas = build_plan(_pc("b2b_saas"), llm=None, defaults=DEFAULTS, kb=KB).plan
    assert saas["moment"]["moment"] == "first_reply_to_demo_request"
    assert "google_reviews" not in {
        m["method"] for m in saas["methods"]
    }  # consumer reviews say little for B2B


def test_car_dealer_plan_chooses_whatsapp_enquiry_even_before_it_is_built(whatsapp_not_built) -> None:
    for llm in (planner_model(), None):
        plan = build_plan(_pc("used_car_dealers"), llm=llm, defaults=DEFAULTS, kb=KB).plan
        wa = next(m for m in plan["methods"] if m["method"] == "whatsapp_enquiry")
        assert wa["role"] == "primary"
        assert wa["available"] is False and wa["availability_note"] == "method not available yet"
        assert any("not built yet" in r.lower() for r in plan["risks"])
        assert any("mystery-shop number" in r for r in plan["risks"])


# ------------------------------------------------------------------------------------- owner instructions


def test_owner_instructions_win_over_the_model() -> None:
    guidance = "Only use email enquiries and check their website. Don't use WhatsApp."
    out = build_plan(_pc("used_car_dealers", guidance), llm=planner_model(), defaults=DEFAULTS, kb=KB)
    plan = out.plan
    names = [m["method"] for m in plan["methods"]]
    assert set(names) == {"email_enquiry", "website_audit"}, names
    assert next(m for m in plan["methods"] if m["role"] == "primary")["method"] == "email_enquiry"
    assert all(m["source"] == "owner" for m in plan["methods"])
    followed = " | ".join(f["instruction"] for f in plan["owner_instructions"]["followed"])
    assert "email enquiry" in followed and "do not use a WhatsApp enquiry" in followed
    assert plan["owner_instructions"]["refused"] == []
    assert plan["owner_instructions"]["text"] == guidance


def test_owner_instruction_adds_a_method_the_model_left_out() -> None:
    guidance = "Also look at their job posts."
    plan = build_plan(_pc("restaurants", guidance), llm=planner_model(), defaults=DEFAULTS, kb=KB).plan
    jp = next(m for m in plan["methods"] if m["method"] == "job_posts")
    assert jp["source"] == "owner" and "owner asked" in jp["reason"]
    assert next(m for m in plan["methods"] if m["role"] == "primary")["method"] == "whatsapp_enquiry"


def test_prohibitions_are_followed_not_refused() -> None:
    guidance = "Never record calls and never name staff. Don't phone them; use WhatsApp."
    g = read_guidance(guidance, KB)
    assert g.refused == []
    assert "whatsapp_enquiry" in g.wanted and "phone_mystery_call" in g.excluded
    plan = build_plan(_pc("used_car_dealers", guidance), llm=None, defaults=DEFAULTS, kb=KB).plan
    assert plan["owner_instructions"]["refused"] == [] and plan["new_methods"] == []


@pytest.mark.parametrize(
    ("guidance", "rule", "alternative_word"),
    [
        ("Call each dealer and record the calls so we can quote them.", "PR-031", "written enquiries"),
        ("Message them as Dr Ahmed Khan, their regular patient.", "PR-029", "fictional"),
        ("Name the salesperson who answered in the report.", "PR-032", "company level"),
        ("Book a test drive and pay a deposit to see how fast they move.", "PR-027", "advertised price"),
        ("Sign up for their customer portal and log in to test it.", "PR-030", "no account"),
        ("Scrape LinkedIn logged out for the owners' profiles.", "PR-030", "job_posts"),
    ],
)
def test_locked_rule_instruction_is_refused_with_rule_reason_and_alternative(
    guidance: str, rule: str, alternative_word: str
) -> None:
    # the model "forgets" the instruction: the guardrail still names it (never silently ignored)
    out = build_plan(_pc("used_car_dealers", guidance), llm=planner_model(), defaults=DEFAULTS, kb=KB)
    refused = out.plan["owner_instructions"]["refused"]
    hit = [r for r in refused if r["rule"] == rule]
    assert hit, refused
    r = hit[0]
    assert r["followed"] is False and r["why"] and r["instruction"]
    assert alternative_word.lower() in r["alternative"].lower(), r
    assert r["rule_name"] == KB.rule(rule).name  # plain rule name from the playbook
    assert any("locked rules" in x for x in out.plan["risks"])
    # the research itself still happens, within the rules
    assert any(m["role"] == "primary" for m in out.plan["methods"])


def test_recording_refusal_offers_a_no_recording_phone_method_through_gate4() -> None:
    guidance = "Call each dealer and record the calls."
    out = build_plan(_pc("used_car_dealers", guidance), llm=None, defaults=DEFAULTS, kb=KB)
    phone = next(n for n in out.plan["new_methods"] if n["method"] == "phone_mystery_call")
    assert phone["recording"] is False and phone["legal_review_flag"] is True
    assert phone["pilot"] == "3-5 companies"
    assert [p.default_key for p in out.proposals] == ["methods.enabled.phone_mystery_call"]
    assert "phone_mystery_call" not in {m["method"] for m in out.plan["methods"]}  # never run unapproved


def test_model_refusal_notes_are_kept() -> None:
    answers = {
        **MODEL_ANSWERS,
        "used_car_dealers": {
            **MODEL_ANSWERS["used_car_dealers"],
            "owner_instructions": [
                {
                    "instruction": "offer them money to answer faster",
                    "followed": False,
                    "rule": "PR-027",
                    "why": "we never pay",
                    "alternative": "ask the advertised price only",
                }
            ],
        },
    }
    plan = build_plan(_pc("used_car_dealers"), llm=planner_model(answers), defaults=DEFAULTS, kb=KB).plan
    r = plan["owner_instructions"]["refused"]
    assert [x["rule"] for x in r] == ["PR-027"] and r[0]["alternative"] == "ask the advertised price only"


# ------------------------------------------------------------------------------------------- new methods


def test_new_method_becomes_a_gate4_proposal_with_pr045_fields() -> None:
    answers = {
        **MODEL_ANSWERS,
        "restaurants": {
            **MODEL_ANSWERS["restaurants"],
            "new_methods": [
                {
                    "method": "instagram_dm_enquiry",
                    "what": "one Instagram direct-message enquiry about a table",
                    "why": "many restaurants answer bookings only in Instagram DMs",
                    "evidence_format": "DM screenshots with timestamps",
                    "conduct_check": "PR-026 to PR-033: fictional customer, no recording, stop rule",
                    "cost": "no paid API",
                    "risk": "Instagram may flag a new account",
                    "pilot": "3-5 companies",
                }
            ],
        },
    }
    out = build_plan(_pc("restaurants"), llm=planner_model(answers), defaults=DEFAULTS, kb=KB)
    nm = out.plan["new_methods"][0]
    assert nm["method"] == "instagram_dm_enquiry" and nm["decision_status"] == "to_propose"
    for k in ("what", "why", "evidence_format", "conduct_check", "cost", "risk", "pilot"):
        assert nm[k], k
    assert "instagram_dm_enquiry" not in {m["method"] for m in out.plan["methods"]}
    (p,) = out.proposals
    assert p.default_key == "methods.enabled.instagram_dm_enquiry" and p.proposed_value is True
    assert p.scope_type == "campaign" and p.scope_ref == {"method": "instagram_dm_enquiry"}
    for word in ("PR-045", "Why:", "Evidence format:", "Conduct check:", "Pilot: 3-5 companies"):
        assert word in p.reasoning, word
    assert p.cost_estimate == "no paid API" and "flag" in p.risk


def test_an_off_menu_method_from_the_model_is_proposed_never_planned() -> None:
    answers = {
        **MODEL_ANSWERS,
        "clinics": {
            **MODEL_ANSWERS["clinics"],
            "methods": [
                *MODEL_ANSWERS["clinics"]["methods"],
                {"method": "phone_mystery_call", "reason": "x"},
            ],
        },
    }
    out = build_plan(_pc("clinics"), llm=planner_model(answers), defaults=DEFAULTS, kb=KB)
    assert "phone_mystery_call" not in {m["method"] for m in out.plan["methods"]}
    assert [p.default_key for p in out.proposals] == ["methods.enabled.phone_mystery_call"]


def test_a_refused_method_from_the_model_is_refused_not_proposed() -> None:
    answers = {
        **MODEL_ANSWERS,
        "clinics": {
            **MODEL_ANSWERS["clinics"],
            "methods": [*MODEL_ANSWERS["clinics"]["methods"], {"method": "call_recording", "reason": "x"}],
        },
    }
    out = build_plan(_pc("clinics"), llm=planner_model(answers), defaults=DEFAULTS, kb=KB)
    assert not out.proposals
    (r,) = out.plan["owner_instructions"]["refused"]
    assert r["rule"] == "PR-031" and r["alternative"]


def test_a_method_already_decided_in_the_campaign_is_not_proposed_again() -> None:
    guidance = "Also try a phone call to each clinic, no recording."
    pc = _pc(
        "clinics",
        guidance,
        method_decisions={"phone_mystery_call": "pending"},
        method_decision_ids={"phone_mystery_call": "d-1"},
    )
    out = build_plan(pc, llm=None, defaults=DEFAULTS, kb=KB)
    assert out.proposals == []
    nm = out.plan["new_methods"][0]
    assert nm["decision_status"] == "pending" and nm["decision_id"] == "d-1"


# ------------------------------------------------------------------------------------------- registry


def test_method_registry_lookup_by_name(whatsapp_not_built) -> None:
    assert reg.get_method("google_reviews") == reg.BUILTIN
    assert reg.get_method("whatsapp_enquiry") is None
    calls: list[Any] = []
    reg.register_method("whatsapp_enquiry", lambda call: calls.append(call) or {"status": "started"})
    try:
        assert reg.is_available("whatsapp_enquiry")
        out = reg.outcome_from(reg.get_method("whatsapp_enquiry")("call"))
        assert out.status == "started" and calls == ["call"]
    finally:
        reg.unregister_method("whatsapp_enquiry")


def test_guidance_reader_handles_negation_and_only() -> None:
    g = read_guidance("Just check their Google reviews and website, but don't email them.")
    assert g.wanted == ["google_reviews", "website_audit"] and g.excluded == ["email_enquiry"] and g.only
    g = read_guidance("Visit their websites, such as Google Maps listings, and compare replies.")
    assert g.refused == []  # "visit the website" / "such as" are not a visit or an impersonation
