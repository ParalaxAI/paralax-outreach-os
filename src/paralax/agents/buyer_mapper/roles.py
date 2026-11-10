"""Titles decide the role (BM-002, BM-004 to BM-010, BM-030), read against ``defaults.role_maps``.

The title is matched verbatim (English or Arabic) against the role map of the campaign's function. Longer
matches win over the words inside them ("Managing Director" is a signer term, not the ambiguous "Director";
"مدير المبيعات العام" is runs_function, not the "مدير المبيعات" inside it). No platform seniority tag is ever
read (BM-005).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from paralax.agents.buyer_mapper.names import fold

ROLES = ("signer", "runs_function", "feels_pain", "influencer")
FUNCTIONS = ("sales", "front_desk", "finance")
OFFER_TO_FUNCTION = {
    "speed_to_lead": "sales",
    "booking_assistant": "front_desk",
    "bookkeeping_outsourcing": "finance",
}
# Words in a title-less source excerpt that tie a person to the function (BM-030: still "uncertain").
FUNCTION_WORDS = {
    "sales": ("sales", "enquiries", "leads", "showroom", "customers", "المبيعات"),
    "front_desk": ("reception", "front desk", "bookings", "appointments", "patients", "الاستقبال"),
    "finance": ("numbers", "accounts", "finance", "books", "bookkeeping", "الحسابات", "المالية"),
}
GROUP_WORDS = ("group", "holding", "مجموعة")


@dataclass
class Match:
    role: str  # signer | runs_function | feels_pain | influencer | ic | other_function | ambiguous
    term: str
    start: int
    end: int


@dataclass
class TitleRead:
    roles: list[str] = field(default_factory=list)  # in wave order, primary first
    individual_contributor: bool = False
    other_function: bool = False
    ambiguous: bool = False  # only an ambiguous term matched (BM-006)
    group_level: bool = False  # a group executive above the buying unit (BM-008)
    unit_head: bool = False
    terms: list[str] = field(default_factory=list)

    @property
    def primary(self) -> str | None:
        return self.roles[0] if self.roles else None


def function_for(campaign: Mapping[str, Any]) -> str:
    """BM-002: the function the offer touches, from the campaign (``function`` or ``offer_type``)."""
    fn = str(campaign.get("function") or "").strip()
    if fn in FUNCTIONS:
        return fn
    return OFFER_TO_FUNCTION.get(str(campaign.get("offer_type") or "").strip(), "sales")


def _find(title_f: str, term: str) -> Iterable[tuple[int, int]]:
    t = fold(term)
    if not t:
        return []
    if t.isascii():
        pat = r"(?<![\w])" + re.escape(t) + r"(?![\w])"
    else:  # Arabic: substring (the definite article and suffixes attach to words)
        pat = re.escape(t)
    return [(m.start(), m.end()) for m in re.finditer(pat, title_f)]


def _terms(node: Any) -> list[str]:
    if isinstance(node, Mapping):
        return [str(x) for k in ("en", "ar") for x in node.get(k) or []]
    return [str(x) for x in node or []]


def _unit_head_regexes(d: Any) -> list[re.Pattern[str]]:
    out = []
    for p in d.get("role_maps.signer.unit_head_patterns") or []:
        parts = [re.escape(fold(x)) for x in str(p).split("<unit>")]
        out.append(
            re.compile(r"(?<![\w])" + r".+".join(parts) + (r".+" if str(p).endswith("<unit>") else ""))
        )
    return out


def read_title(
    title: str | None, function: str, d: Any, *, company: Mapping[str, Any] | None = None
) -> TitleRead:
    out = TitleRead()
    tf = fold(title or "")
    if not tf:
        return out
    company = company or {}
    fmap = d.get(f"role_maps.functions.{function}") or {}
    matches: list[Match] = []

    def add(role: str, terms: Iterable[str]) -> None:
        for term in terms:
            for s, e in _find(tf, term):
                matches.append(Match(role, term, s, e))

    add("signer", _terms(d.get("role_maps.signer")))
    for role in ("runs_function", "feels_pain", "influencer"):
        add(role, _terms(fmap.get(role)))
    add("ic", fmap.get("not_mapped_individual_contributors") or [])
    for other in FUNCTIONS:
        if other == function:
            continue
        om = d.get(f"role_maps.functions.{other}") or {}
        for role in ("runs_function", "feels_pain", "influencer"):
            add("other_function", _terms(om.get(role)))
    add("ambiguous", d.get("role_maps.ambiguous_titles") or [])

    # a group's business-unit head signs (BM-008)
    in_group = bool(company.get("group"))
    if in_group:
        for rx in _unit_head_regexes(d):
            m = rx.search(tf)
            if m and not any(w in tf for w in GROUP_WORDS):
                matches.append(Match("signer", rx.pattern, m.start(), m.end()))
                out.unit_head = True

    # longer matches swallow the words inside them
    kept = [
        m
        for m in matches
        if not any(
            (o.end - o.start) > (m.end - m.start) and o.start <= m.start and m.end <= o.end for o in matches
        )
    ]
    roles = {m.role for m in kept}
    out.terms = sorted({m.term for m in kept})
    out.roles = [r for r in ROLES if r in roles]
    out.individual_contributor = "ic" in roles and not out.roles
    out.other_function = "other_function" in roles and not out.roles
    out.ambiguous = "ambiguous" in roles and not out.roles and not out.individual_contributor
    if in_group and "signer" in out.roles:
        names = [fold(str(company.get("group") or ""))]
        if any(w in tf for w in GROUP_WORDS) or any(n and n in tf for n in names):
            if not out.unit_head:
                out.group_level = True
    return out


def has_manager_term(title: str | None, d: Any) -> bool:
    tf = fold(title or "")
    return any(_find(tf, t) for t in _terms(d.get("role_maps.manager_terms")))


def function_words_in(text: str | None, function: str) -> bool:
    tf = fold(text or "")
    return any(w in tf for w in FUNCTION_WORDS.get(function, ()))


SENIORITY_WORDS = ("senior", "sr", "principal", "أول", "أقدم")


def has_seniority_word(title: str | None) -> bool:
    """A senior individual contributor (owner decision 10 Nov 2026, the BM-009 exception)."""
    tf = fold(title or "")
    return any(_find(tf, w) for w in SENIORITY_WORDS)
