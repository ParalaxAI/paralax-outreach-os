"""Research Planner: the Proxy Researcher decides HOW to research a campaign (owner decision M1, PR-046).

Before any company is researched, the planner reads the approved brief (industry, offer, problem, goal,
countries and the optional "How should we research?" field) and the playbook, and writes a research plan:

- the moment the offer improves and the metric that captures it (PR-001);
- the methods, each with a reason, from the approved menu (PR-002/PR-003);
- sample size, expected cost and time, risks, and which findings feed the Qualifier;
- what it did with the owner's instructions: followed, or (when an instruction breaks a locked rule) the rule,
  why, and the closest allowed alternative. Nothing is silently ignored;
- new methods (not on the menu) as Gate 4 proposals with the PR-045 fields. They never run until approved.

The judgement is the LLM's (task ``proxy_researcher.research_plan``). The code around it is the guardrail:
method names are checked against the menu, locked-rule instructions are screened and named, owner method
choices are enforced (asked-for methods are added, excluded ones removed), cost/time/sample come from the
playbook's method profiles. When no model is available the industry table (``methods.primary_per_industry``,
worked examples) and a keyword fallback write the plan instead; such a plan is labelled ``fallback``. Either
way the plan needs approval on the Approvals page before research starts (services.research_plans).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from paralax.agents.base import AgentContext, LoggedDecision, ProposedDecision
from paralax.agents.proxy_researcher.conduct import (
    ALTERNATIVES,
    APPROVED_DEFAULT_METHODS,
    PLAYBOOK_NAME,
    REFUSED_METHODS,
    canonical_method,
    method_proposal,
    phone_call_proposal,
    screen_instruction,
)
from paralax.agents.proxy_researcher.findings import ResearchResult
from paralax.agents.proxy_researcher.method_registry import NOT_AVAILABLE, is_available

TASK = "proxy_researcher.research_plan"
RULE_IDS = ["PR-001", "PR-002", "PR-003", "PR-045", "PR-046"]
MENU_FALLBACK = (
    "whatsapp_enquiry",
    "email_enquiry",
    "web_form_enquiry",
    "website_audit",
    "booking_flow_check",
    "google_reviews",
    "app_store_reviews",
    "social_comments",
    "job_posts",
    "public_records",
)
METHOD_PLAIN = {
    "whatsapp_enquiry": "a WhatsApp enquiry as an ordinary customer, from our dedicated mystery-shop number",
    "email_enquiry": "an email enquiry as an ordinary customer",
    "web_form_enquiry": "one enquiry through the company's own contact or demo-request form",
    "website_audit": "a look at the company's public website (WhatsApp button, live chat, booking link)",
    "booking_flow_check": "the earliest slot the public online booking shows (we never book)",
    "google_reviews": "their Google reviews from the last 12 months and how the owner answers them",
    "app_store_reviews": "their app-store reviews and how they answer them",
    "social_comments": "how they answer enquiry comments on their public social posts (we never comment)",
    "job_posts": "their public job posts (a signal, not a verdict)",
    "public_records": "public records such as licences and trade-register entries",
    "phone_mystery_call": "a phone enquiry with written notes only (no recording)",
    "instagram_dm_enquiry": "an Instagram direct-message enquiry",
    "app_signup_test": "signing up to the company's app",
    "marketplace_chat_logged_in": "a marketplace chat from a logged-in account",
}
MOMENT_PLAIN = {
    "first_reply_to_buyer": "the first reply a buyer gets to an enquiry",
    "first_reply_to_enquiry": "the first reply a customer gets to an enquiry",
    "first_reply_to_property_enquiry": "the first reply to a property enquiry",
    "first_reply_to_demo_request": "the first reply to a demo request",
    "getting_an_appointment": "getting an appointment",
    "tax_invoice_or_refund_paperwork_request": "a customer asking for a tax invoice or refund paperwork",
    "paperwork_request": "a customer asking for paperwork (an invoice, a receipt, a document)",
    "public_reviews_answered": "how the company answers its public reviews",
    "hiring_pressure": "the company struggling to hire the people who handle customers",
}
MOMENT_METRIC = {
    "first_reply_to_buyer": "first_human_reply_working_minutes",
    "first_reply_to_enquiry": "first_human_reply_working_minutes",
    "first_reply_to_property_enquiry": "first_human_reply_working_minutes",
    "first_reply_to_demo_request": "first_human_reply_working_minutes",
    "getting_an_appointment": "booking_next_available_days",
    "tax_invoice_or_refund_paperwork_request": "first_human_reply_working_minutes",
    "paperwork_request": "first_human_reply_working_minutes",
    "public_reviews_answered": "owner_response_rate",
    "hiring_pressure": "open_customer_facing_roles",
}

# ------------------------------------------------------------------------------------------------ industries

# (pattern, label, key). Order matters: "veterinary clinic" before "clinic", "jewellery" before "account".
_INDUSTRIES: tuple[tuple[str, str, str], ...] = (
    (
        r"\bvet(?:s|erinar\w*)?\b|\bpet (?:clinic|hospital)s?\b|\banimal (?:clinic|hospital)s?\b",
        "veterinary clinics",
        "veterinary_clinics",
    ),
    (
        r"\bused[- ]car|\bcar dealer|\bdealer(?:s|ship)?\b|\bauto\b|\bmotors?\b|\bcars?\b",
        "used-car dealers",
        "used_car_dealers",
    ),
    (
        r"\bclinics?\b|\bdental\b|\bdentists?\b|\bmedical\b|\bderma\w*|\bhospitals?\b|\bphysio\w*",
        "clinics",
        "clinics",
    ),
    (
        r"\breal estate\b|\bbrokers?\b|\bbrokerage|\bpropert(?:y|ies)\b|\brealty\b|\blettings?\b",
        "real estate brokers",
        "real_estate_brokers",
    ),
    (r"\bjewel\w*", "jewellery brands", "jewellery_accounting"),
    (
        r"\bsaas\b|\bsoftware\b|\bb2b (?:platform|tool|app|product)s?\b|\bsoftware companies\b",
        "B2B SaaS companies",
        "b2b_saas",
    ),
    (
        r"\baccount(?:ing|ancy|ants?) firms?\b|\bbookkeep\w*|\baudit firms?\b",
        "accounting firms",
        "accounting_firms",
    ),
    (r"\brestaurants?\b|\bcaf[eé]s?\b|\bcloud kitchens?\b", "restaurants", "restaurants"),
    (r"\bsalons?\b|\bspas?\b|\bbarbers?\b|\bbeauty\b", "salons and spas", "salons_and_spas"),
    (r"\bhotels?\b|\bholiday homes?\b", "hotels", "hotels"),
    (r"\bschools?\b|\bnurser(?:y|ies)\b|\btutor\w*", "schools and nurseries", "education"),
    (r"\bgyms?\b|\bfitness\b", "gyms", "gyms"),
    (r"\blaw firms?\b|\blawyers?\b|\blegal\b", "law firms", "law_firms"),
    (r"\blogistics\b|\bfreight\b|\bcouriers?\b", "logistics companies", "logistics"),
    (r"\bcar rental|\brent[- ]a[- ]car", "car rental companies", "car_rental"),
)
# Industries whose customers enquire on WhatsApp in the UAE (listing buttons, wa.me links): the default
# reading of "enquiries arrive on WhatsApp" when the brief does not say.
WHATSAPP_INDUSTRIES_DEFAULT = (
    "used_car_dealers",
    "real_estate_brokers",
    "clinics",
    "veterinary_clinics",
    "restaurants",
    "salons_and_spas",
    "car_rental",
    "gyms",
    "education",
)
B2B_INDUSTRIES = ("b2b_saas", "accounting_firms", "law_firms", "logistics")


def infer_industry(*texts: str) -> tuple[str, str]:
    """(plain label, key) of the industry named in the texts (brief direction, offer, campaign name)."""
    joined = " ".join(t for t in texts if t).lower()
    for pattern, label, key in _INDUSTRIES:
        if re.search(pattern, joined):
            return label, key
    return "", ""


# ------------------------------------------------------------------------------------------------ LLM schema


class PlanMethod(BaseModel):
    method: str
    role: str = Field("supporting", description="primary | supporting")
    reason: str = ""


class NewMethod(BaseModel):
    method: str
    what: str = ""
    why: str = ""
    evidence_format: str = ""
    conduct_check: str = ""
    cost: str = ""
    risk: str = ""
    pilot: str = "3-5 companies"


class InstructionNote(BaseModel):
    instruction: str
    followed: bool = True
    rule: str = ""
    why: str = ""
    alternative: str = ""


class QualifierFeed(BaseModel):
    finding: str
    use: str = ""


class PlanDraft(BaseModel):
    industry: str = ""
    moment: str = Field("", description="snake_case key of the customer moment the offer improves")
    moment_sentence: str = ""
    metric: str = ""
    methods: list[PlanMethod] = Field(default_factory=list)
    new_methods: list[NewMethod] = Field(default_factory=list)
    sample_size: str = ""
    risks: list[str] = Field(default_factory=list)
    qualifier_feeds: list[QualifierFeed] = Field(default_factory=list)
    owner_instructions: list[InstructionNote] = Field(default_factory=list)
    rule_ids: list[str] = Field(default_factory=list)


SYSTEM = """You are the Proxy Researcher's Research Planner. Decide HOW to research this campaign's companies
so that every P1/P2 company gets one measured, comparable, evidenced finding about the customer moment the
brief's offer improves. Work for ANY industry: the industry table you are given is worked examples only.

Steps (cite rule ids):
1. PR-001: name the moment the offer improves, in one sentence, and the metric that captures it.
2. PR-002/PR-003: pick ONE primary method that observes the moment directly, plus up to two supporting public
   methods, ONLY from the approved menu. Give a reason for each, specific to this brief and industry.
   Use whatsapp_enquiry when customers in this industry enquire on WhatsApp (e.g. car dealers, brokers).
3. PR-045: if the moment cannot be observed with the menu, put the better method under new_methods with what,
   why, evidence format, conduct check (PR-026 to PR-033), cost, risk, and a pilot on 3-5 companies.
4. The owner's "How should we research?" instructions WIN: follow them. If an instruction breaks a LOCKED
   rule (recording calls or staff, naming or impersonating staff, paying/booking/negotiating, logging in or
   signing up, logged-out LinkedIn scraping, posting reviews), do not follow it and do not ignore it: list it
   under owner_instructions with followed=false, the rule id, why, and the closest allowed alternative.
5. Say which findings feed the Qualifier and list the risks.
Answer only with the JSON object of the schema."""


# ------------------------------------------------------------------------------------------ owner guidance

_NEG_STRONG = frozenset(
    {"don't", "dont", "not", "never", "no", "avoid", "skip", "without", "stop", "except", "nor"}
)
_POS = frozenset(
    {
        "use",
        "check",
        "message",
        "send",
        "try",
        "look",
        "read",
        "ask",
        "enquire",
        "contact",
        "run",
        "include",
        "test",
        "start",
        "focus",
        "prefer",
        "instead",
        "then",
        "measure",
        "compare",
        "observe",
    }
)
GUIDANCE_METHODS: tuple[tuple[str, str], ...] = (
    (r"\bwhats ?app\b", "whatsapp_enquiry"),
    (r"\be-?mails?\b", "email_enquiry"),
    (
        r"\bcontact forms?\b|\bweb ?forms?\b|\benquiry forms?\b|\bdemo[- ]request forms?\b|\bdemo forms?\b",
        "web_form_enquiry",
    ),
    (
        r"\bonline booking\b|\bbooking (?:page|flow|widget|system|calendar)s?\b|\bbook(?:ing)? online\b",
        "booking_flow_check",
    ),
    (r"\bweb ?sites?\b|\bsite audit\b", "website_audit"),
    (r"\bgoogle (?:maps )?reviews?\b|\breviews?\b|\bratings?\b", "google_reviews"),
    (r"\bapp ?stores?\b|\bplay store\b|\bapp reviews?\b", "app_store_reviews"),
    (r"\bsocial (?:media )?comments?\b|\b(?:instagram|facebook) comments?\b", "social_comments"),
    (r"\bjob (?:posts?|ads?|listings?|adverts?)\b|\bvacanc\w+|\bhiring\b", "job_posts"),
    (r"\bpublic records?\b|\btrade (?:licen[cs]e|register)s?\b|\blicen[cs]es?\b", "public_records"),
    (
        r"\bmystery calls?\b|\bphone calls?\b|\bphon(?:e|ing) (?:them|each|the|every)\b"
        r"|\bcall(?:ing)? (?:them|each|the|every)\b|\bring (?:them|each)\b",
        "phone_mystery_call",
    ),
    (r"\binstagram (?:dms?|direct messages?)\b", "instagram_dm_enquiry"),
    (r"\bsign(?:ing)? ?up (?:for|to) (?:their|the) app\b|\bapp sign[- ]?ups?\b", "app_signup_test"),
    (r"\bmarketplace chats?\b", "marketplace_chat_logged_in"),
)
_ONLY = re.compile(r"\bonly\b|\bjust\b|\bnothing else\b", re.I)

# Locked rules the playbook-level screen (conduct.screen_instruction) does not cover.
EXTRA_LOCKED: tuple[tuple[re.Pattern[str], str, str, str], ...] = (
    (
        re.compile(
            r"\b(?:name|naming|list|identify)\s+(?:the\s+|their\s+|each\s+|which\s+)?(?:staff|employees?|"
            r"sales ?(?:people|men|man|person)|salespeople|agents?|receptionists?|doctors?)\b"
            r"|\bstaff names?\b|\bnames? of (?:the )?(?:staff|employees?|agents?|salespeople)\b",
            re.I,
        ),
        "PR-032",
        "it would name individual staff; findings stay at company level and staff names are stripped",
        'report at company level ("the dealership\'s team replied after 3 hours"), names removed',
    ),
    (
        re.compile(
            r"linkedin.{0,60}(?:scrap\w*|crawl\w*|logged[- ]?out|without (?:logging|an account))"
            r"|(?:scrap\w*|crawl\w*)\s.{0,40}linkedin",
            re.I,
        ),
        "PR-030",
        "logged-out LinkedIn scraping is not allowed: owner decision D1 allows LinkedIn reading only through "
        "Unipile, then Apify, with the LinkedIn switch on (BM-016)",
        "job_posts from LinkedIn Jobs' public listings and the company website; people are mapped by the "
        "Buyer Mapper's approved reader",
    ),
    (
        re.compile(
            r"\b(?:post|leave|write)\s+(?:a\s+|fake\s+|some\s+)*(?:reviews?|ratings?|comments?)\b", re.I
        ),
        "PR-030",
        "posting reviews, ratings or comments creates false public signals",
        "read their reviews and comments only (google_reviews, social_comments)",
    ),
)
_SANITISE = (
    (re.compile(r"\bsuch as\b", re.I), "like"),
    (
        re.compile(
            r"\bvisit(?:ing)?\s+(?:their|the|each|every|a)?\s*(?:web ?sites?|sites?|pages?|listings?)", re.I
        ),
        "check website",
    ),
)


def _clauses(text: str) -> list[str]:
    parts = re.split(r"[.;\n!?]+|\bbut\b|\bhowever\b", text or "", flags=re.I)
    return [p.strip() for p in parts if p and p.strip()]


def _negated_at(clause: str, pos: int) -> bool:
    """Is the word at ``pos`` under a negation ("don't use email", "never phone them")?"""
    negated, neg_i = False, -10
    for i, m in enumerate(re.finditer(r"[a-z']+", clause[:pos].lower())):
        w = m.group(0)
        if w in _NEG_STRONG:
            negated, neg_i = True, i
        elif w in _POS and i - neg_i > 2:
            negated = False
    return negated


def _is_prohibition(clause: str) -> bool:
    """A clause that forbids something ("never record calls") is a stricter instruction, not a rule break."""
    words = re.findall(r"[a-z']+", clause.lower())[:4]
    return any(w in _NEG_STRONG for w in words) or " do not " in f" {clause.lower()} "


@dataclass
class GuidanceReading:
    text: str = ""
    wanted: list[str] = field(default_factory=list)  # methods the owner asked for (in order)
    excluded: list[str] = field(default_factory=list)  # methods the owner ruled out
    only: bool = False  # "only" / "just": the plan uses nothing else (but the rules still apply)
    refused: list[dict[str, Any]] = field(default_factory=list)  # instructions that break a locked rule
    proposals: list[dict[str, Any]] = field(default_factory=list)  # e.g. a no-recording phone method


def read_guidance(text: str, kb: Any = None) -> GuidanceReading:
    """Parse the owner's "How should we research?" text: wanted / excluded methods and locked-rule breaks."""
    g = GuidanceReading(text=(text or "").strip())
    if not g.text:
        return g
    for raw in _clauses(g.text):
        clause = raw
        for rx, rep in _SANITISE:
            clause = rx.sub(rep, clause)
        prohibition = _is_prohibition(clause)
        if not prohibition:
            sc = screen_instruction(clause)
            if sc.refused:
                for rule, reason in zip(sc.rules, sc.reasons, strict=False):
                    g.refused.append(_refusal(raw, rule, reason, ALTERNATIVES.get(rule, ""), kb))
                if sc.proposal:
                    g.proposals.append(dict(sc.proposal))
            for rx, rule, reason, alt in EXTRA_LOCKED:
                if rx.search(clause):
                    g.refused.append(_refusal(raw, rule, reason, alt, kb))
        mentioned: list[tuple[int, str]] = []
        for rx_text, method in GUIDANCE_METHODS:
            m = re.search(rx_text, clause, re.I)
            if m:
                mentioned.append((m.start(), method))
        for pos, method in sorted(mentioned):
            if _negated_at(clause, pos):
                if method not in g.excluded:
                    g.excluded.append(method)
            elif method not in g.wanted:
                g.wanted.append(method)
        if mentioned and _ONLY.search(clause) and not prohibition:
            g.only = True
    g.wanted = [m for m in g.wanted if m not in g.excluded]
    unique: dict[tuple[str, str], dict[str, Any]] = {}
    for r in g.refused:  # one refusal per (instruction, rule)
        unique.setdefault((r["instruction"], r["rule"]), r)
    g.refused = list(unique.values())
    return g


def _rule_name(rule: str, kb: Any) -> str:
    r = kb.rule(rule) if kb is not None and hasattr(kb, "rule") else None
    return r.name if r is not None else ""


def _refusal(instruction: str, rule: str, why: str, alternative: str, kb: Any) -> dict[str, Any]:
    return {
        "instruction": instruction.strip()[:300],
        "rule": rule,
        "rule_name": _rule_name(rule, kb),
        "why": why,
        "alternative": alternative,
        "followed": False,
    }


# ------------------------------------------------------------------------------------------------ context


@dataclass
class PlanContext:
    campaign_id: str
    campaign_name: str = ""
    industry: str = ""  # plain label
    industry_key: str = ""
    direction: str = ""
    offer: str = ""
    goal: str = ""
    countries: list[str] = field(default_factory=list)
    geography: str = ""
    guidance: str = ""
    extra_instructions: str = ""
    approved_methods: set[str] = field(default_factory=set)  # already approved for this campaign
    method_decisions: dict[str, str] = field(default_factory=dict)  # method -> decision status (Gate 4)
    method_decision_ids: dict[str, str] = field(default_factory=dict)
    version: int = 1

    def as_prompt(self) -> dict[str, Any]:
        return {
            "campaign": self.campaign_name,
            "industry": self.industry or "(not stated: infer it from the problem and offer)",
            "problem": self.direction,
            "offer": self.offer,
            "goal": self.goal,
            "countries": self.countries,
            "area": self.geography,
            "how_should_we_research": self.guidance or "(empty: plan it yourself)",
            "owner_notes_on_previous_plan": self.extra_instructions or "",
            "methods_already_approved_for_this_campaign": sorted(self.approved_methods),
        }


def _menu(defaults: Any) -> list[str]:
    menu = list(defaults.get("methods.approved") or []) if defaults is not None else []
    return [m for m in (menu or MENU_FALLBACK)]


def _playbook_name(method: str) -> str:
    m = canonical_method(method)
    return PLAYBOOK_NAME.get(m, m)


def _profiles(defaults: Any) -> dict[str, Any]:
    v = defaults.get("planner.method_profiles") if defaults is not None else None
    return dict(v) if isinstance(v, Mapping) else {}


def _table(defaults: Any) -> dict[str, Any]:
    v = defaults.get("methods.primary_per_industry") if defaults is not None else None
    return dict(v) if isinstance(v, Mapping) else {}


def _whatsapp_industries(defaults: Any) -> tuple[str, ...]:
    v = defaults.get("planner.whatsapp_enquiry_industries") if defaults is not None else None
    return tuple(v) if isinstance(v, list | tuple) and v else WHATSAPP_INDUSTRIES_DEFAULT


# ------------------------------------------------------------------------------------------------ fallback


def _pm(method: str, role: str, reason: str) -> PlanMethod:
    return PlanMethod(method=method, role=role, reason=reason)


def fallback_draft(pc: PlanContext, defaults: Any, guidance: GuidanceReading | None = None) -> PlanDraft:
    """The plan without a model: the industry table's worked example when the industry is in it, otherwise a
    keyword reading of the brief. Works for any industry (labelled ``fallback`` in the stored plan)."""
    row = _table(defaults).get(pc.industry_key)
    text = " ".join([pc.direction, pc.offer, pc.guidance, pc.extra_instructions]).lower()
    wa_industry = pc.industry_key in _whatsapp_industries(defaults) or "whatsapp" in text
    b2b = pc.industry_key in B2B_INDUSTRIES or bool(re.search(r"\bb2b\b|\bsaas\b|\bsoftware\b", text))
    ind = pc.industry or "these companies"
    reviews_reason = "Reviews show whether customers complain about slow or missing replies."
    site_reason = "Shows which contact routes (WhatsApp button, live chat, booking link) the website offers."
    methods: list[PlanMethod] = []
    if isinstance(row, Mapping) and row:
        source = "worked example"
        moment = str(row.get("moment") or "first_reply_to_enquiry")
        plain = MOMENT_PLAIN.get(moment, moment)
        primary = _playbook_name(str(row.get("primary") or "email_enquiry"))
        methods.append(_pm(primary, "primary", f"Worked example for {ind} (PR-003): it observes {plain}."))
        if row.get("also_primary"):
            why = f"Worked example for {ind}: customers also ask on this channel (same moment)."
            methods.append(_pm(_playbook_name(str(row["also_primary"])), "supporting", why))
        for sup in row.get("supporting") or []:
            why = "Public evidence: a second fact without taking the company's time (PR-003)."
            methods.append(_pm(_playbook_name(str(sup)), "supporting", why))
    elif re.search(r"appointment|booking|\bbook\b|schedul|\bslots?\b|waiting (?:list|time)", text):
        source, moment = "keyword reading", "getting_an_appointment"
        why = f"The public online booking of {ind} shows the earliest slot directly (read-only, PR-041)."
        methods.append(_pm("booking_flow_check", "primary", why))
        if wa_industry:
            why = f"Customers of {ind} also ask for appointments on WhatsApp; one enquiry measures the reply."
            methods.append(_pm("whatsapp_enquiry", "supporting", why))
        methods.append(_pm("google_reviews", "supporting", "Reviews show waiting or booking complaints."))
    elif re.search(r"invoice|\bvat\b|\btax\b|refund|paperwork|receipt", text):
        source, moment = "keyword reading", "paperwork_request"
        methods.append(_pm("email_enquiry", "primary", "Asking for an invoice by email observes the moment."))
        methods.append(
            _pm("job_posts", "supporting", "Open finance roles hint at pressure on the paperwork.")
        )
        methods.append(_pm("google_reviews", "supporting", "Reviews show refund or receipt complaints."))
    elif re.search(r"\breviews?\b|reputation|ratings?", text) and not re.search(
        r"enquir|repl|respon|lead", text
    ):
        source, moment = "keyword reading", "public_reviews_answered"
        methods.append(
            _pm("google_reviews", "primary", "The owner's public replies to reviews are the moment.")
        )
        methods.append(_pm("website_audit", "supporting", site_reason))
    elif b2b:
        source, moment = "keyword reading", "first_reply_to_demo_request"
        why = (
            f"{ind[0].upper() + ind[1:]} take enquiries through a contact or demo-request form; one genuine "
            "request (PR-040) measures the first reply."
        )
        methods.append(_pm("web_form_enquiry", "primary", why))
        methods.append(_pm("website_audit", "supporting", site_reason))
        why = "Open sales or support roles hint at pressure on replying to leads (a signal only, PR-043)."
        methods.append(_pm("job_posts", "supporting", why))
    else:
        source = "keyword reading"
        moment = "first_reply_to_buyer" if pc.industry_key == "used_car_dealers" else "first_reply_to_enquiry"
        if wa_industry:
            why = (
                f"Customers of {ind} enquire on WhatsApp, so one enquiry from our mystery-shop number "
                "measures the first human reply directly."
            )
            methods.append(_pm("whatsapp_enquiry", "primary", why))
        else:
            methods.append(
                _pm("email_enquiry", "primary", "An email enquiry measures the first human reply.")
            )
        methods.append(_pm("google_reviews", "supporting", reviews_reason))
        methods.append(_pm("website_audit", "supporting", site_reason))
    plain = MOMENT_PLAIN.get(moment, moment.replace("_", " "))
    metric = MOMENT_METRIC.get(moment, "first_human_reply_working_minutes")
    offer = (pc.offer or "the offer").strip().rstrip(".")[:160]
    return PlanDraft(
        industry=pc.industry,
        moment=moment,
        moment_sentence=f"The moment our offer ({offer}) improves is {plain}; we measure it as {metric}.",
        metric=metric,
        methods=methods,
        risks=[f"Plan written without the model ({source}); check the methods suit {ind}."],
        rule_ids=list(RULE_IDS),
    )


# ------------------------------------------------------------------------------------------------ the plan


@dataclass
class PlanOutcome:
    plan: dict[str, Any]
    proposals: list[ProposedDecision] = field(default_factory=list)
    planned_by: str = "llm"


def _method_profile(method: str, profiles: Mapping[str, Any]) -> dict[str, Any]:
    p = profiles.get(method)
    return dict(p) if isinstance(p, Mapping) else {}


def _enforce_guidance(
    methods: list[dict[str, Any]], g: GuidanceReading, notes: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Owner instructions win (M1): add the methods asked for, drop the ones ruled out, keep only the
    asked-for ones after "only". Locked rules still apply (refusals are listed separately)."""
    by_name = {m["method"]: m for m in methods}
    for w in g.wanted:
        if w not in by_name:
            entry = {
                "method": w,
                "role": "supporting",
                "reason": 'The owner asked for it in "How should we research?".',
                "source": "owner",
            }
            methods.append(entry)
            by_name[w] = entry
        else:
            by_name[w]["source"] = "owner"
        notes.append({"instruction": f"use {METHOD_PLAIN.get(w, w)}", "followed": True, "method": w})
    for x in g.excluded:
        if x in by_name:
            methods = [m for m in methods if m["method"] != x]
            by_name.pop(x, None)
        notes.append({"instruction": f"do not use {METHOD_PLAIN.get(x, x)}", "followed": True, "method": x})
    if g.only and g.wanted:
        dropped = [m["method"] for m in methods if m["method"] not in g.wanted]
        methods = [m for m in methods if m["method"] in g.wanted]
        if dropped:
            notes.append({"instruction": "use only the methods named", "followed": True, "dropped": dropped})
    if methods and not any(m.get("role") == "primary" for m in methods):
        # the new primary: a method that observes the moment directly (an enquiry or the booking check),
        # the owner's first choice before the rest
        direct = ("_enquiry", "booking_flow_check")
        ranked = sorted(
            methods,
            key=lambda m: (
                not m["method"].endswith(direct),
                g.wanted.index(m["method"]) if m["method"] in g.wanted else len(g.wanted),
            ),
        )
        ranked[0]["role"] = "primary"
    primaries = [m for m in methods if m.get("role") == "primary"]
    for extra in primaries[1:]:  # one primary per plan (PR-003, PR-008)
        extra["role"] = "supporting"
    return methods


def build_plan(
    pc: PlanContext,
    *,
    llm: Any,
    defaults: Any,
    kb: Any = None,
) -> PlanOutcome:
    """Plan the research for one campaign. Pure: reads nothing from the database (``pc`` holds it)."""
    from paralax.llm.errors import LLMError

    menu_list = _menu(defaults)
    menu = set(menu_list)
    profiles = _profiles(defaults)
    guidance = read_guidance("\n".join(x for x in (pc.guidance, pc.extra_instructions) if x), kb)

    planned_by = "llm"
    draft: PlanDraft | None = None
    if llm is not None:
        prompt = {
            **pc.as_prompt(),
            "approved_method_menu": menu_list,
            "methods_that_need_a_proposal_examples": list(
                (defaults.get("methods.requires_proposal_examples") if defaults is not None else None) or []
            ),
            "worked_examples_not_the_decision": _table(defaults),
            "method_profiles": profiles,
        }
        system = SYSTEM
        if kb is not None and hasattr(kb, "prompt_context"):
            system = kb.prompt_context() + "\n" + SYSTEM
        try:
            draft = llm.complete_json(
                TASK,
                system=system,
                user=json.dumps(prompt, ensure_ascii=False, default=str),
                schema=PlanDraft,
                model_tier="strong",
            )
        except LLMError:
            draft = None
    if draft is None:
        planned_by = "fallback"
        draft = fallback_draft(pc, defaults, guidance)

    industry = (draft.industry or pc.industry or "").strip()
    moment_key = re.sub(r"[^a-z0-9_]+", "_", (draft.moment or "").strip().lower()).strip("_")
    if not moment_key:
        moment_key = fallback_draft(pc, defaults, guidance).moment
    metric = (draft.metric or MOMENT_METRIC.get(moment_key) or "first_human_reply_working_minutes").strip()
    sentence = (draft.moment_sentence or "").strip() or (
        f"The moment our offer ({(pc.offer or 'the offer').strip().rstrip('.')[:160]}) improves is "
        f"{MOMENT_PLAIN.get(moment_key, moment_key.replace('_', ' '))}; we measure it as {metric}."
    )

    # ---- methods: menu check (PR-002), refused methods (locked), new methods (PR-045)
    refused: list[dict[str, Any]] = list(guidance.refused)
    new_methods: list[dict[str, Any]] = []
    methods: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []

    def add_new(name: str, nm: Mapping[str, Any] | None, why: str) -> None:
        if any(x["method"] == name for x in new_methods):
            return
        base = method_proposal(name, moment=sentence, reason=why)
        if "call" in name or "phone" in name:
            base.update({k: v for k, v in phone_call_proposal().items() if k not in ("moment", "status")})
        nm = dict(nm or {})
        new_methods.append(
            {
                "method": name,
                "plain": METHOD_PLAIN.get(name, name.replace("_", " ")),
                "what": nm.get("what") or METHOD_PLAIN.get(name, name.replace("_", " ")),
                "why": nm.get("why") or why,
                "evidence_format": nm.get("evidence_format") or base["evidence_format"],
                "conduct_check": nm.get("conduct_check") or base["conduct_check"],
                "cost": nm.get("cost") or "no paid API; one genuine enquiry's time per company",
                "risk": nm.get("risk")
                or (
                    "needs UAE legal review before use (PR-031)"
                    if base["legal_review_flag"]
                    else "platform risk"
                ),
                "pilot": nm.get("pilot") or "3-5 companies",
                "legal_review_flag": bool(base["legal_review_flag"]),
                "recording": False,
            }
        )

    for pm in draft.methods:
        name = _playbook_name(pm.method)
        canon = canonical_method(name)
        if canon in REFUSED_METHODS:
            rule = REFUSED_METHODS[canon]
            refused.append(
                _refusal(
                    f"method {name}",
                    rule,
                    "the method itself breaks a locked conduct rule",
                    ALTERNATIVES.get(rule, ""),
                    kb,
                )
            )
            continue
        if any(m["method"] == name for m in methods):
            continue
        if name not in menu and canon not in APPROVED_DEFAULT_METHODS:
            add_new(name, None, pm.reason or "the planner judged it observes the moment better")
            continue
        role = "primary" if str(pm.role).lower().startswith("primary") else "supporting"
        methods.append(
            {"method": name, "role": role, "reason": (pm.reason or "").strip(), "source": planned_by}
        )
    for nm in draft.new_methods:
        name = _playbook_name(nm.method)
        canon = canonical_method(name)
        if canon in REFUSED_METHODS:
            rule = REFUSED_METHODS[canon]
            refused.append(
                _refusal(
                    f"method {name}",
                    rule,
                    "the method itself breaks a locked conduct rule",
                    ALTERNATIVES.get(rule, ""),
                    kb,
                )
            )
            continue
        if name in menu:
            if not any(m["method"] == name for m in methods):
                methods.append({"method": name, "role": "supporting", "reason": nm.why, "source": planned_by})
            continue
        add_new(name, nm.model_dump(), nm.why or "observes the moment better than the menu")

    # owner-named methods that are not on the menu become proposals (PR-045), never silent runs
    for w in list(guidance.wanted):
        if w not in menu and canonical_method(w) not in APPROVED_DEFAULT_METHODS:
            guidance.wanted.remove(w)
            if canonical_method(w) in REFUSED_METHODS:
                continue
            add_new(
                w, None, "the owner asked for it; it is not on the approved menu, so it needs approval first"
            )
            notes.append(
                {
                    "instruction": f"use {METHOD_PLAIN.get(w, w)}",
                    "followed": True,
                    "method": w,
                    "how": "proposed through Gate 4 (PR-045); it runs once approved",
                }
            )
    for p in guidance.proposals:
        add_new(
            str(p.get("method") or "phone_mystery_call"),
            None,
            "closest allowed alternative to the refused instruction: no recording, written notes only",
        )

    methods = _enforce_guidance(methods, guidance, notes)
    # the LLM's own notes on owner instructions: keep the refusals it found, never drop ours
    for note in draft.owner_instructions:
        if not note.followed:
            rule = (note.rule or "").strip()
            if rule and not any(r["rule"] == rule for r in refused):
                refused.append(_refusal(note.instruction, rule, note.why, note.alternative, kb))

    # ---- decisions already taken in this campaign (Gate 4) and availability
    for nm in new_methods:
        st = pc.method_decisions.get(nm["method"])
        nm["decision_status"] = st or "to_propose"
        if pc.method_decision_ids.get(nm["method"]):
            nm["decision_id"] = pc.method_decision_ids[nm["method"]]
    for m in methods:
        canon = canonical_method(m["method"])
        m["run_as"] = canon
        m["plain"] = METHOD_PLAIN.get(m["method"], m["method"].replace("_", " "))
        m["approval"] = "approved default" if canon in APPROVED_DEFAULT_METHODS else "approved with this plan"
        m["available"] = is_available(canon)
        if not m["available"]:
            m["availability_note"] = NOT_AVAILABLE
        if not m.get("reason"):
            m["reason"] = f"Observes {MOMENT_PLAIN.get(moment_key, 'the moment')}."
        prof = _method_profile(m["method"], profiles)
        if prof.get("feeds_qualifier"):
            m["feeds_qualifier"] = list(prof["feeds_qualifier"])

    plan = {
        "version": pc.version,
        "planned_by": planned_by,
        "industry": industry or "not stated",
        "industry_key": pc.industry_key or "",
        "worked_example_used": planned_by == "fallback" and pc.industry_key in _table(defaults),
        "moment": {"moment": moment_key, "metric": metric, "sentence": sentence},
        "methods": methods,
        "new_methods": new_methods,
        "owner_instructions": {
            "text": guidance.text,
            "followed": notes,
            "refused": refused,
        },
        "sample_size": draft.sample_size.strip() or _sample_size(methods, profiles),
        "expected_cost": _expected_cost(methods, profiles),
        "expected_time": _expected_time(methods, profiles),
        "risks": _risks(draft.risks, methods, new_methods, refused),
        "qualifier_feeds": [f.model_dump() for f in draft.qualifier_feeds if f.finding]
        or _qualifier_feeds(methods, profiles),
        "rule_ids": sorted(set(draft.rule_ids or []) | set(RULE_IDS)),
    }
    proposals = [_proposal(nm, sentence, pc) for nm in new_methods if nm["decision_status"] == "to_propose"]
    return PlanOutcome(plan=plan, proposals=proposals, planned_by=planned_by)


def _proposal(nm: Mapping[str, Any], moment: str, pc: PlanContext) -> ProposedDecision:
    lines = [
        f"New research method (PR-045): {nm['what']}.",
        f"Why: {nm['why']}",
        f"Moment it measures: {moment}",
        f"Evidence format: {nm['evidence_format']}",
        f"Conduct check: {nm['conduct_check']}",
        f"Pilot: {nm['pilot']} before any wider use.",
    ]
    if nm.get("legal_review_flag"):
        lines.append("Needs UAE legal review before use; never recorded (PR-031, owner decision A4).")
    return ProposedDecision(
        default_key=f"methods.enabled.{nm['method']}",
        proposed_value=True,
        scope_type="campaign",
        scope_ref={"method": nm["method"]},
        reasoning="\n".join(lines),
        options_considered=["keep to the approved menu", f"pilot {nm['method']} on {nm['pilot']}"],
        expected_effect="a measured primary finding for the moment the offer improves",
        cost_estimate=str(nm["cost"])[:200],
        risk=str(nm["risk"]),
        confidence=0.5,
    )


def _sample_size(methods: list[dict[str, Any]], profiles: Mapping[str, Any]) -> str:
    enquiry = [m["method"] for m in methods if m["method"].endswith("_enquiry")]
    parts = ["every P1 and P2 company the Qualifier picks"]
    if enquiry:
        parts.append(
            "one enquiry per company on the primary customer type (PR-008), the same script and time band "
            'for every peer (PR-006/PR-007); "typical" claims only with 3 or more enquiries (PR-015)'
        )
    if any(m["method"] == "google_reviews" for m in methods):
        parts.append("reviews from the last 12 months; rates only from 20 reviews or more (PR-035)")
    return "; ".join(parts) + "."


def _num(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _expected_cost(methods: list[dict[str, Any]], profiles: Mapping[str, Any]) -> str:
    per = sum(_num(_method_profile(m["method"], profiles).get("cost_usd_per_company")) for m in methods)
    if per <= 0:
        return "No paid tools: about USD 0 per company (only our operator's time)."
    return (
        f"About USD {per:.2f} per company in paid API calls (estimate from the method profiles), "
        "plus our operator's time."
    )


def _expected_time(methods: list[dict[str, Any]], profiles: Mapping[str, Any]) -> str:
    days = [int(_num(_method_profile(m["method"], profiles).get("working_days"))) for m in methods]
    longest = max(days or [0])
    if longest <= 0:
        return "Same day: every method reads public pages."
    return (
        f"About {longest} working days per company: each enquiry waits up to {longest} working days for a "
        "reply (PR-022), and enquiries are spread over a run window of up to 10 working days (PR-007); "
        "public checks finish the same day."
    )


def _risks(
    llm_risks: Iterable[str],
    methods: list[dict[str, Any]],
    new_methods: list[dict[str, Any]],
    refused: list[dict[str, Any]],
) -> list[str]:
    out = [str(r).strip() for r in llm_risks if str(r).strip()]
    names = {m["method"] for m in methods}
    if "whatsapp_enquiry" in names:
        out.append(
            "WhatsApp enquiries run only from the dedicated mystery-shop number; a ban on that number pauses "
            "this method, never outreach."
        )
    unavailable = [m["method"] for m in methods if not m.get("available")]
    if unavailable:
        out.append(f'Not built yet: {", ".join(unavailable)} (the run records "{NOT_AVAILABLE}").')
    if new_methods:
        out.append("New methods wait for their own approval (PR-045); research runs without them until then.")
    if refused:
        out.append(
            "Some owner instructions break locked rules; the plan explains each and does something allowed."
        )
    return list(dict.fromkeys(out))


def _qualifier_feeds(methods: list[dict[str, Any]], profiles: Mapping[str, Any]) -> list[dict[str, str]]:
    feeds: list[dict[str, str]] = []
    for m in methods:
        for f in _method_profile(m["method"], profiles).get("feeds_qualifier") or []:
            feeds.append({"finding": str(f), "use": f"from {m['method']}"})
    return feeds


# ------------------------------------------------------------------------------------------------ agent entry


def load_context(ctx: AgentContext, inp: Mapping[str, Any]) -> tuple[Any, PlanContext]:
    """Read the plan row, campaign, brief and this campaign's earlier method approvals."""
    from sqlalchemy import select

    from paralax.db.models import Brief, Campaign, Decision, Industry, ResearchPlan
    from paralax.services.research_plans import approved_methods

    s = ctx.session
    row = s.get(ResearchPlan, inp["research_plan_id"])
    if row is None:
        raise ValueError(f"unknown research plan {inp['research_plan_id']}")
    camp = s.get_one(Campaign, row.campaign_id)
    brief = s.get(Brief, row.brief_id) if row.brief_id else None
    if brief is None and camp.approved_brief_id:
        brief = s.get(Brief, camp.approved_brief_id)
    ind_rows = s.scalars(select(Industry).where(Industry.campaign_id == camp.id)).all()
    texts = [brief.direction if brief else "", brief.offer if brief else "", camp.name]
    label, key = infer_industry(*([i.name for i in ind_rows] + texts))
    goal = ""
    if brief is not None and brief.goal_number is not None:
        goal = f"{brief.goal_number:g} {brief.goal_metric} by {brief.goal_date}"
    decisions: dict[str, str] = {}
    decision_ids: dict[str, str] = {}
    for d in s.scalars(
        select(Decision)
        .where(Decision.campaign_id == camp.id, Decision.default_key.like("methods.enabled.%"))
        .order_by(Decision.created_at)
    ):
        m = d.default_key.split("methods.enabled.", 1)[1]
        decisions[m] = d.status
        decision_ids[m] = d.id
    pc = PlanContext(
        campaign_id=camp.id,
        campaign_name=camp.name,
        industry=label,
        industry_key=key,
        direction=brief.direction if brief else "",
        offer=brief.offer if brief else "",
        goal=goal,
        countries=list(camp.target_countries or []),
        geography=brief.geography if brief else "",
        guidance=(brief.research_guidance or "") if brief else "",
        extra_instructions=str(inp.get("extra_instructions") or row.instructions or ""),
        approved_methods=approved_methods(s, camp.id, exclude_plan_id=row.id),
        method_decisions=decisions,
        method_decision_ids=decision_ids,
        version=row.version,
    )
    return row, pc


def run_planner(ctx: AgentContext, inp: Mapping[str, Any]) -> ResearchResult:
    row, pc = load_context(ctx, inp)
    out = build_plan(pc, llm=ctx.llm, defaults=ctx.defaults, kb=ctx.knowledge)
    result = ResearchResult()
    result.proposed_decisions = list(out.proposals)
    result.logged_decisions.append(
        LoggedDecision(
            choice="research plan: " + ", ".join(m["method"] for m in out.plan["methods"]),
            options_considered=list(_menu(ctx.defaults)),
            reasoning=out.plan["moment"]["sentence"],
            rule_ids=list(RULE_IDS),
        )
    )
    result.output = {
        "agent": "proxy_researcher",
        "step": "research_plan",
        "research_plan_id": row.id,
        "campaign_id": row.campaign_id,
        "planned_by": out.planned_by,
        "research_plan": out.plan,
        "proposed_methods": [p.scope_ref.get("method") for p in out.proposals],
    }
    return result


__all__ = [
    "METHOD_PLAIN",
    "MOMENT_PLAIN",
    "TASK",
    "GuidanceReading",
    "PlanContext",
    "PlanDraft",
    "PlanOutcome",
    "build_plan",
    "fallback_draft",
    "infer_industry",
    "read_guidance",
    "run_planner",
]
