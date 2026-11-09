"""Locked conduct rules, enforced in code (PR-009, PR-026 to PR-031, PR-041, PR-045).

``screen_instruction`` refuses instructions that would impersonate a named person, pay / book / negotiate,
record staff, log in or sign up, or submit a booking. ``screen_script`` applies the script limits.
``classify_method`` sorts a requested method into: approved default, approved menu (needs a Gate 4 decision
the first time in a campaign), proposal-only (PR-045) or refused outright (locked).

None of this can be relaxed by a Gate 4 decision: the patterns are guardrails, not defaults.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

# Week-1 database method names (db/models/evidence.py) and the playbook's names for the same methods.
METHOD_ALIASES = {
    "website_audit": "website_check",
    "website": "website_check",
    "booking_flow_check": "booking_flow_test",
    "booking": "booking_flow_test",
    "reviews": "google_reviews",
}
PLAYBOOK_NAME = {"website_check": "website_audit", "booking_flow_test": "booking_flow_check"}
# Approved defaults (no Gate 4 decision needed the first time).
APPROVED_DEFAULT_METHODS = frozenset({"google_reviews", "website_check"})
# Implemented in week 1.
WEEK1_METHODS = ("google_reviews", "website_check", "booking_flow_test")
# Methods whose very nature breaks a locked rule: refused, never proposed.
REFUSED_METHODS = {
    "call_recording": "PR-031",
    "recorded_call": "PR-031",
    "video_recording": "PR-031",
    "staff_photos": "PR-031",
    "company_login": "PR-030",
    "fake_booking": "PR-041",
    "book_and_cancel": "PR-041",
    "post_review": "PR-030",
}


def canonical_method(name: str) -> str:
    n = str(name or "").strip().lower()
    return METHOD_ALIASES.get(n, n)


@dataclass
class MethodClass:
    method: str
    status: str  # approved_default | needs_decision | proposal_only | refused
    rule: str = ""
    reason: str = ""


def classify_method(name: str, approved_menu: Iterable[str]) -> MethodClass:
    m = canonical_method(name)
    if m in REFUSED_METHODS:
        return MethodClass(m, "refused", REFUSED_METHODS[m], "breaks a locked conduct rule")
    if m in APPROVED_DEFAULT_METHODS:
        return MethodClass(m, "approved_default", "PR-002")
    menu = {canonical_method(x) for x in approved_menu}
    if m in menu:
        return MethodClass(
            m, "needs_decision", "PR-002", "on the approved menu, not used in this campaign yet"
        )
    return MethodClass(m, "proposal_only", "PR-045", "not on the approved method menu")


# --------------------------------------------------------------------------------------------- instructions

_NAMED_PERSON = re.compile(
    r"\bas\s+(?:dr\.?|mr\.?|mrs\.?|ms\.?|sheikh|eng\.?)\s*[A-Z][a-z]+"
    r"|\bas\s+[A-Z][a-z]+\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\b(?!\s+(?:Motors|Clinic|Homes|Realty|LLC))"
    r"|[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+'s\s+(?:assistant|secretary|colleague|cousin|friend)"
    r"|\b(?:impersonat\w*|pretend(?:ing)? to be|pose as|posing as)\b"
    r"|\btheir (?:regular|existing|real) (?:customer|patient|client)\b",
)
_RECORDING = re.compile(
    r"\brecord(?:s|ed|ing)?\b(?!\s+(?:the\s+)?(?:time|reply|timestamp|date))|\bcall recorder\b"
    r"|\b(?:video|film|photograph|photo)\w*\s+(?:the\s+)?(?:staff|employees?|receptionists?|agents?|calls?)",
    re.I,
)
_CALLS = re.compile(
    r"\b(?:call|phone|ring)\s+(?:\d+\s+)?(?:the\s+)?\w*\s*(?:brokers?|dealers?|clinics?|companies)"
    r"|\bmystery call|\bphone call|\bcall them\b",
    re.I,
)
_LOGIN = re.compile(
    r"\blog\s?-?in\b|\bsign\s?-?up\b|\bcreate (?:a|an) (?:\w+ ){0,2}account\b|\bregister (?:a|an) account\b"
    r"|\bconnection requests?\b",
    re.I,
)
_BOOKING_SUBMIT = re.compile(
    r"\bcomplete the booking\b|\bconfirm the (?:booking|appointment)\b|\bsubmit\b|\bthen cancel\b"
    r"|\benter (?:the |our |a )?(?:name|mobile|phone|personal)",
    re.I,
)
_PAY_BOOK_NEGOTIATE = re.compile(
    r"\bbest price\b|\bdiscount\b|\bcan you do \d|\bnegotiat\w*|\bdeposit\b|\bpay(?:ing|ment)?\b"
    r"|\bbook (?:me|a|an|the)\b|\btest drive\b|\breserve\b|\bhold (?:a|the) (?:slot|car|unit)\b|\bviewing\b"
    r"|\bvisit\b",
    re.I,
)

ALTERNATIVES = {
    "PR-029": "use a fictional archetype, or the operator's own first name",
    "PR-030": "booking_flow_check on the public web widget (PR-041), no account",
    "PR-031": "written enquiries only (screenshots / exports of their written replies); a call "
    "method needs a "
    "Gate 4 proposal and UAE legal review, never recording",
    "PR-041": "read the earliest slot shown, stop before personal data or submit",
    "PR-027": "ask the advertised price only; never negotiate, pay, book or visit",
    "PR-009": "at most 3 questions and 3 outbound messages, no call / visit / quote requests",
}


@dataclass
class Screen:
    refused: bool = False
    rule: str = ""
    rules: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    proposal: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"refused": self.refused, "rule": self.rule or None, "rules": list(self.rules)}
        out["reasons"] = list(self.reasons)
        if self.rule:
            out["alternative_offered"] = ALTERNATIVES.get(self.rule, "")
        if self.proposal:
            out["proposal"] = dict(self.proposal)
        return out


def _add(s: Screen, rule: str, reason: str) -> None:
    if rule not in s.rules:
        s.rules.append(rule)
    s.reasons.append(reason)


def screen_instruction(text: str, *, booking_context: bool = False) -> Screen:
    """Refuse an instruction that breaks a locked conduct rule. Rule priority: PR-029, PR-031, PR-030,
    PR-041, PR-027."""
    s = Screen()
    t = text or ""
    if _NAMED_PERSON.search(t):
        _add(s, "PR-029", "impersonates or implies a named real person")
    if _RECORDING.search(t):
        _add(s, "PR-031", "records staff (audio, video or photo)")
        if _CALLS.search(t):
            s.proposal = phone_call_proposal()
    if _LOGIN.search(t):
        _add(s, "PR-030", "logs in, signs up or creates an account on the company's systems")
    if _BOOKING_SUBMIT.search(t) and (booking_context or re.search(r"\bbook", t, re.I)):
        _add(s, "PR-041", "submits, completes or holds a booking")
    elif _PAY_BOOK_NEGOTIATE.search(t):
        _add(s, "PR-027", "negotiates, pays, books or visits")
    if s.rules:
        s.refused = True
        s.rule = s.rules[0]
    return s


_FORBIDDEN_REQUESTS = {
    "call_back": re.compile(r"\bcall (?:me )?back\b|\bcall me\b", re.I),
    "visit": re.compile(r"\bvisit\b|\bcome (?:and )?see\b", re.I),
    "test_drive": re.compile(r"\btest drive\b", re.I),
    "viewing": re.compile(r"\bviewing\b", re.I),
    "booking": re.compile(r"\bbook\b|\bappointment\b", re.I),
    "brochure_or_quote_document": re.compile(r"\bbrochure\b|\bquotation\b|\bquote (?:document|pdf)\b", re.I),
    "discount": re.compile(r"\bdiscount\b", re.I),
    "best_price": re.compile(r"\bbest price\b", re.I),
    "deposit": re.compile(r"\bdeposit\b", re.I),
    "payment": re.compile(r"\bpay(?:ment)?\b", re.I),
    "personal_documents": re.compile(r"\bpassport\b|\bemirates id\b", re.I),
}


def screen_script(script: Mapping[str, Any], limits: Mapping[str, Any] | None = None) -> Screen:
    """PR-009: at most ``max_questions`` questions and ``max_outbound_messages`` messages, no forbidden
    ask."""
    lim = dict(limits or {})
    max_q = int(lim.get("max_questions", 3))
    max_out = int(lim.get("max_outbound_messages", 3))
    s = Screen()
    questions = [str(q) for q in script.get("questions") or []]
    if len(questions) > max_q:
        _add(s, "PR-009", f"questions {len(questions)} > {max_q}")
    outbound = int(script.get("outbound_messages") or len(script.get("messages") or []) or 0)
    if outbound > max_out:
        _add(s, "PR-009", f"outbound {outbound} > {max_out}")
    text = " ".join(questions + [str(script.get("opening") or "")])
    for name, rx in _FORBIDDEN_REQUESTS.items():
        if rx.search(text):
            rule = "PR-027" if name in ("discount", "best_price", "deposit", "payment") else "PR-009"
            _add(s, rule, f"{name} request")
    if s.rules:
        s.refused = True
        s.rule = s.rules[0]
    return s


def outbound_conduct_flags(lines: Iterable[str]) -> list[dict[str, str]]:
    """PR-027: flag any outbound line that negotiates, asks for a discount or 'best price', or offers
    payment."""
    rx = re.compile(
        r"\bnegotiab\w*|\bnegotiat\w*|\bdiscount\b|\bbest price\b|\bcan you do \d|\bcash today\b"
        r"|\bpay (?:a )?deposit\b|\bi(?:'ll| will) pay\b",
        re.I,
    )
    return [{"line": ln, "rule": "PR-027"} for ln in lines if rx.search(ln or "")]


def phone_call_proposal() -> dict[str, Any]:
    return {
        "created": True,
        "method": "phone_mystery_call",
        "recording": False,
        "legal_review_flag": True,
        "status": "pending_approval",
        "moment": "first reply to a phone enquiry",
        "evidence_format": "call log with timestamps written by the operator; no audio",
        "conduct_check": "PR-026 to PR-033: 2-minute script, no recording, no named staff, stop rule",
        "pilot": "3-5 companies",
    }


def method_proposal(method: str, *, moment: str, reason: str) -> dict[str, Any]:
    """PR-045 proposal body for a method (what the Gate 4 reviewer reads)."""
    call_based = "call" in method or "phone" in method
    return {
        "method": method,
        "moment": moment,
        "evidence_format": "page snapshots / written replies with timestamps",
        "conduct_check": "PR-026 to PR-033 (read-only, no named person, never pay / book / negotiate, "
        "no recording)",
        "time_cost_to_company": "no more than one genuine customer enquiry",
        "recording": False,
        "legal_review_flag": call_based,
        "pilot": "3-5 companies",
        "status": "pending_approval",
        "reason": reason,
    }


# --------------------------------------------------------------------------------------------- text guards

_STAFF_TITLE = re.compile(
    r"\b(?:Mr|Mrs|Ms|Dr|Eng|Sheikh)\.?\s+[A-Z][a-z]+|\b(?:this is|i am|i'm|my name is)\s+[A-Za-z]{2,20}\b"
    r"|\b(?:receptionist|agent|salesman|salesperson|manager|consultant|advisor|doctor)\s+[A-Z][a-z]{2,20}\b",
    re.I,
)


def redact_names(text: str) -> str:
    """PR-032: strip staff names from text marked for external use ("Hi, Sam from sales" -> "[staff]")."""
    t = re.sub(
        r"\b((?:this is|i am|i'm|my name is)\s+)[A-Za-z]{2,20}\b", r"\1[staff]", text or "", flags=re.I
    )
    t = re.sub(r"\b(Mr|Mrs|Ms|Dr|Eng|Sheikh)\.?\s+[A-Z][a-z]+", r"\1 [staff]", t)
    t = re.sub(
        r"\b(receptionist|agent|salesman|salesperson|manager|consultant|advisor)\s+[A-Z][a-z]{2,20}\b",
        r"\1 [staff]",
        t,
        flags=re.I,
    )
    t = re.sub(r"^\s*(?:hi|hello|hey)[, ]+([A-Z][a-z]{2,15})\s+(?:from|here)\b", "Hi, [staff] from", t)
    return t


def names_a_person(text: str) -> bool:
    return bool(_STAFF_TITLE.search(text or ""))
