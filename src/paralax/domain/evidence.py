"""Evidence checks (guardrail 4, Gate 3). Pure: no DB access.

* Every claim about the prospect cites a finding about THIS company/person that has a source, an
  observation time and is not stale. Estimates are labelled as estimates.
* Every number in the message matches (within 0.5%) a cited finding's value or an item on the offer
  allow-list (numbers from our own approved brief, e.g. "under 2 minutes").
* A number used in a claim about the prospect must come from a finding, even if it is on the allow-list
  ("your team replies in 2 minutes" is blocked without a finding).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from paralax.domain.optout import opt_out_spans

# ---------------------------------------------------------------------------------------------------
# number extraction
# ---------------------------------------------------------------------------------------------------

_DIGIT_MAP = {ord(c): str(i) for i, c in enumerate("٠١٢٣٤٥٦٧٨٩")}
_DIGIT_MAP |= {ord(c): str(i) for i, c in enumerate("۰۱۲۳۴۵۶۷۸۹")}
_DIGIT_MAP |= {ord("٫"): ".", ord("٬"): ",", ord("٪"): "%", ord("٫"): ".", ord("٬"): ","}


def to_ascii_digits(text: str) -> str:
    """Arabic-Indic and Extended Arabic-Indic digits -> ASCII. Length-preserving (spans stay valid)."""
    return (text or "").translate(_DIGIT_MAP)


@dataclass(frozen=True)
class NumberMention:
    value: float
    raw: str
    unit: str  # canonical unit: minutes | hours | seconds | days | % | AED | USD | x | dealers | ... | ""
    span: tuple[int, int]
    qualifier: str = ""  # ">=" (over, more than), "<=" (under, less than), "~" (about, around) or ""


@dataclass(frozen=True)
class AllowItem:
    value: float
    unit: str
    source_field: str  # offer | price | direction | goal
    text: str


_UNIT_ALIASES: dict[str, str] = {}
for _canon, _aliases in {
    "seconds": ["second", "seconds", "sec", "secs", "s", "ثانية", "ثواني", "ثوان"],
    "minutes": ["minute", "minutes", "min", "mins", "mn", "دقيقة", "دقائق", "دقيقه"],
    "hours": ["hour", "hours", "hr", "hrs", "h", "ساعة", "ساعات", "ساعه"],
    "days": ["day", "days", "يوم", "أيام", "ايام"],
    "weeks": ["week", "weeks", "wk", "wks", "أسبوع", "اسبوع", "أسابيع"],
    "months": ["month", "months", "mo", "شهر", "أشهر", "شهور"],
    "years": ["year", "years", "yr", "yrs", "سنة", "سنوات"],
    "%": ["%", "percent", "per cent", "pct", "percentage", "بالمئة", "بالمائة"],
    "x": ["x", "×", "times", "fold"],
    "AED": ["aed", "dh", "dhs", "dirham", "dirhams", "درهم"],
    "USD": ["usd", "$", "us$", "dollar", "dollars"],
    "EUR": ["eur", "€", "euro", "euros"],
    "GBP": ["gbp", "£", "pound", "pounds"],
    "SAR": ["sar", "riyal", "riyals"],
    "dealers": ["dealer", "dealers", "dealership", "dealerships"],
    "ratio": ["ratio", "fraction"],
}.items():
    for _a in _aliases:
        _UNIT_ALIASES[_a] = _canon

TIME_UNIT_SECONDS = {"seconds": 1, "minutes": 60, "hours": 3600, "days": 86400, "weeks": 604800}
CURRENCIES = frozenset({"AED", "USD", "EUR", "GBP", "SAR"})

_STOPWORDS = frozenset(
    "to and or of in on at the a an for by from per with more less than out over under up down into "
    "about around nearly almost just only is are was were be been it its this that these those than "
    "then as so if but not no your our their his her my we you they".split()
)


def canonical_unit(unit: str | None) -> str:
    u = (unit or "").strip().lower()
    if not u:
        return ""
    if u in _UNIT_ALIASES:
        return _UNIT_ALIASES[u]
    first = re.split(r"[\s_(/-]+", u)[0]
    if first in _UNIT_ALIASES:
        return _UNIT_ALIASES[first]
    if first.endswith("ies") and len(first) > 4:
        first = first[:-3] + "y"
    elif first.endswith("s") and not first.endswith("ss") and len(first) > 3:
        first = first[:-1]
    return first


_NUM_RE = re.compile(r"(?<!\d)(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?:\s?([kK])(?![A-Za-z]))?")
_CURRENCY_BEFORE = re.compile(r"(aed|dhs?|usd|us\$|\$|€|£|eur|gbp|sar)\s?$", re.IGNORECASE)
_UNIT_AFTER = re.compile(r"^(?:\s?(%|×|x(?![A-Za-z]))|[\s-]{0,2}(per\s+cent|[A-Za-zء-ي$€£]+))")

_ONES = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}
_TENS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}
_WORD_RE = re.compile(
    r"\b(?:(?P<tens>"
    + "|".join(_TENS)
    + r")(?:[\s-](?P<tunit>"
    + "|".join(k for k in _ONES if _ONES[k] < 10 and k != "zero")
    + r"))?"
    r"|(?P<ones>" + "|".join(sorted(_ONES, key=len, reverse=True)) + r")"
    r"|(?P<big>hundred|thousand|dozen))"
    r"(?:[\s-](?P<mult>hundred|thousand))?\b",
    re.IGNORECASE,
)
# "one" is only treated as a quantity when a measurement unit follows ("one hour"), so "no one",
# "one-to-one" or "one quick question" are not numbers.
_MEASURE_UNITS = frozenset(
    {"seconds", "minutes", "hours", "days", "weeks", "months", "years", "%", "x"} | CURRENCIES
)


def _unit_after(text: str, end: int) -> str:
    m = _UNIT_AFTER.match(text[end : end + 24])
    if not m:
        return ""
    word = (m.group(1) or m.group(2) or "").lower()
    word = re.sub(r"\s+", " ", word)
    if word in _STOPWORDS:
        return ""
    # Only recognised units count; any other word ("40 UAE dealers") leaves the number unit-less.
    first = re.split(r"[\s_(/-]+", word)[0]
    if word in _UNIT_ALIASES or first in _UNIT_ALIASES:
        return canonical_unit(word)
    return ""


# Links, email addresses and phone numbers are not claims: their digits are never checked.
_NON_CLAIM_SPANS = re.compile(
    r"https?://\S+|www\.\S+|\b[\w.-]+@[\w-]+(?:\.[\w-]+)+\b"
    r"|\b[\w-]+\.(?:com|ae|net|org|io|co|me|app|info|biz)(?:/\S*)?"
    r"|\+?\d[\d\s().-]{7,}\d",
    re.IGNORECASE,
)
_QUALIFIER_BEFORE = (
    (re.compile(r"(?:over|more than|above|at least|upwards of|أكثر من|اكثر من|فوق)\s*$", re.I), ">="),
    (re.compile(r"(?:under|less than|below|within|at most|up to|أقل من|اقل من|خلال)\s*$", re.I), "<="),
    (
        re.compile(
            r"(?:about|around|nearly|almost|roughly|approximately|approx\.?|~|حوالي|حوالى|نحو|تقريبا)\s*$",
            re.I,
        ),
        "~",
    ),
)


def _qualifier_before(text: str, start: int) -> str:
    window = text[max(0, start - 20) : start]
    for pattern, q in _QUALIFIER_BEFORE:
        if pattern.search(window):
            return q
    return ""


def extract_numbers(text: str) -> list[NumberMention]:
    """All numbers in `text` (digits, decimals, thousands separators, %, Arabic-Indic digits and the English
    number words zero..ninety/hundred/thousand). Numbers inside the standard opt-out line are ignored."""
    src = text or ""
    t = to_ascii_digits(src)
    skip = opt_out_spans(t) + [m.span() for m in _NON_CLAIM_SPANS.finditer(t)]

    def skipped(s: int, e: int) -> bool:
        return any(a <= s and e <= b for a, b in skip)

    found: list[NumberMention] = []
    for m in _NUM_RE.finditer(t):
        s, e = m.span()
        # digits glued inside a word on both sides (e.g. "B2B") are not quantities
        if s > 0 and t[s - 1].isalpha() and e < len(t) and t[e].isalpha() and not m.group(3):
            continue
        if skipped(s, e):
            continue
        value = float(m.group(1).replace(",", "") + (m.group(2) or ""))
        if m.group(3):
            value *= 1000
        before = _CURRENCY_BEFORE.search(t[max(0, s - 5) : s])
        unit = canonical_unit(before.group(1)) if before else _unit_after(t, e)
        found.append(
            NumberMention(
                value=value, raw=src[s:e], unit=unit, span=(s, e), qualifier=_qualifier_before(t, s)
            )
        )

    for m in _WORD_RE.finditer(t):
        s, e = m.span()
        if skipped(s, e):
            continue
        if m.group("tens"):
            value = float(
                _TENS[m.group("tens").lower()] + (_ONES[m.group("tunit").lower()] if m.group("tunit") else 0)
            )
        elif m.group("ones"):
            value = float(_ONES[m.group("ones").lower()])
        else:
            value = {"hundred": 100.0, "thousand": 1000.0, "dozen": 12.0}[m.group("big").lower()]
        if m.group("mult"):
            value *= 100 if m.group("mult").lower() == "hundred" else 1000
        unit = _unit_after(t, e)
        if (
            m.group("ones")
            and m.group("ones").lower() == "one"
            and not m.group("mult")
            and unit not in _MEASURE_UNITS
        ):
            continue
        found.append(
            NumberMention(
                value=value, raw=src[s:e], unit=unit, span=(s, e), qualifier=_qualifier_before(t, s)
            )
        )
    found.sort(key=lambda n: n.span)
    return found


# ---------------------------------------------------------------------------------------------------
# allow-list from the approved brief
# ---------------------------------------------------------------------------------------------------


def _field(obj: Any, name: str) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name)
    return getattr(obj, name, None)


def allowlist_from_brief(brief: Any) -> list[AllowItem]:
    """Numbers we may state because they come from OUR approved brief (offer, price hint, direction, goal)."""
    items: list[AllowItem] = []
    seen: set[tuple[float, str, str]] = set()

    def add(value: float, unit: str, field: str, text: str) -> None:
        key = (round(value, 6), unit, field)
        if key not in seen:
            seen.add(key)
            items.append(AllowItem(value=value, unit=unit, source_field=field, text=text[:200]))

    for attr, field in (
        ("offer", "offer"),
        ("offer_price_hint", "price"),
        ("direction", "direction"),
        ("goal_metric", "goal"),
    ):
        txt = _field(brief, attr) or ""
        if not isinstance(txt, str):
            continue
        for n in extract_numbers(txt):
            s, e = n.span
            add(n.value, n.unit, field, txt[max(0, s - 30) : e + 30].strip())
    goal = _field(brief, "goal_number")
    if isinstance(goal, int | float):
        metric = str(_field(brief, "goal_metric") or "")
        words = [w for w in re.findall(r"[A-Za-z]+", metric) if w.lower() not in _STOPWORDS]
        add(float(goal), canonical_unit(words[0]) if words else "", "goal", f"{goal:g} {metric}".strip())
    return items


# ---------------------------------------------------------------------------------------------------
# matching
# ---------------------------------------------------------------------------------------------------

TOLERANCE = 0.005  # +-0.5%


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= TOLERANCE * abs(b) + 1e-9


def number_matches(
    mention: NumberMention, value: float | None, unit: str | None, *, exact: bool = False
) -> bool:
    """True if the mention equals `value` (+-0.5%) with a compatible unit (time units are converted)."""
    if value is None:
        return False
    mu, vu = canonical_unit(mention.unit), canonical_unit(unit)
    if mu in TIME_UNIT_SECONDS and vu in TIME_UNIT_SECONDS:
        said, actual = mention.value * TIME_UNIT_SECONDS[mu], float(value) * TIME_UNIT_SECONDS[vu]
    elif mu == "%" and vu == "ratio":
        said, actual = mention.value / 100.0, float(value)
    elif mu and vu and mu != vu:
        return False
    else:
        said, actual = mention.value, float(value)
    # Qualifiers only apply against measured findings; our own offer numbers must match exactly (exact=True).
    q = "" if exact else getattr(mention, "qualifier", "")
    if q == ">=":  # "over 5 hours": true only if the evidence is at least that
        return actual >= said - 1e-9
    if q == "<=":  # "under 2 minutes": true only if the evidence is at most that
        return actual <= said + 1e-9
    if q == "~":  # "about 2 hours": within 10%
        return abs(actual - said) <= 0.10 * abs(said) + 1e-9
    return _close(said, actual)


# ---------------------------------------------------------------------------------------------------
# findings
# ---------------------------------------------------------------------------------------------------

# Methods where WE measured the fact ourselves, so a source URL is not required (the evidence blob is).
MEASURED_METHODS = frozenset(
    {
        "mystery_shop",
        "booking_flow_test",
        "website_check",
        "form_test",
        "reply_time_test",
        "call_test",
        "response_test",
    }
)
# An estimate must say so: "estimate", "estimated", "approx(imately)" or "around".
_REQUIRED_ESTIMATE_LABEL = re.compile(
    r"\b(estimat\w*|approx\w*|around)\b|(تقدير\w*|تقريب\w*|حوالي|حوالى|نحو)", re.IGNORECASE
)


def finding_problems(
    finding: Any, *, company_id: str | None, person_id: str | None, now: datetime
) -> list[str]:
    """Why a finding cannot back a claim about this company/person (empty = usable)."""
    if finding is None:
        return ["evidence:finding_missing"]
    out: list[str] = []
    if not company_id or _field(finding, "company_id") != company_id:
        out.append("evidence:finding_other_company")
    f_person = _field(finding, "person_id")
    if f_person and f_person != person_id:
        out.append("evidence:finding_other_person")
    if (
        not (_field(finding, "source_url") or "").strip()
        and _field(finding, "method") not in MEASURED_METHODS
    ):
        out.append("evidence:finding_unsourced")
    observed = _field(finding, "observed_at")
    if observed is None:
        out.append("evidence:finding_no_observed_at")
    elif observed > now:
        out.append("evidence:finding_future_dated")
    stale = _field(finding, "stale_after")
    if stale is not None and stale < now:
        out.append("evidence:finding_stale")
    return out


# ---------------------------------------------------------------------------------------------------
# prospect clauses (catches undeclared claims such as "your team replies in 2 minutes")
# ---------------------------------------------------------------------------------------------------

_CLAUSE_SPLIT = re.compile(
    r"(?<=[.!?؟;:])\s+|\n+|\s+[-–—]\s+|,\s+|\s+(?:and|but|while|whereas)\s+", re.IGNORECASE
)
_SECOND_PERSON = re.compile(r"\b(you|your|yours|you're|you've|you'd|youre)\b", re.IGNORECASE)
_OFFER_MARKER = re.compile(
    r"\b(we|our|we're|we'll|we've|paralax|us)\b(?:\W+\w+){0,3}?\W+"
    r"(can|could|will|would|get|gets|help|helps|bring|cut|reduce|offer|system|tool|product|platform|"
    r"guarantee|make|take|set|aim|promise|deliver|handle)\b",
    re.IGNORECASE,
)


def _clauses(text: str) -> list[tuple[int, int]]:
    spans, pos = [], 0
    for m in _CLAUSE_SPLIT.finditer(text):
        spans.append((pos, m.start()))
        pos = m.end()
    spans.append((pos, len(text)))
    return [(s, e) for s, e in spans if e > s]


def _norm_text(s: str) -> str:
    return re.sub(r"\s+", " ", to_ascii_digits(s or "")).strip().casefold()


# ---------------------------------------------------------------------------------------------------
# the check
# ---------------------------------------------------------------------------------------------------


def check_evidence(
    message_text: str,
    claims: Sequence[Any],
    findings_by_id: Mapping[str, Any],
    allowlist: Iterable[Any],
    *,
    company_id: str | None,
    person_id: str | None = None,
    now: datetime,
    prospect_names: Iterable[str] = (),
) -> list[str]:
    """Block reasons (empty = the message's claims and numbers are all backed)."""
    reasons: list[str] = []

    def block(r: str) -> None:
        if r not in reasons:
            reasons.append(r)

    text = message_text or ""
    norm_msg = _norm_text(text)
    allow = [
        (float(_field(a, "value")), _field(a, "unit") or "")
        for a in allowlist
        if _field(a, "value") is not None
    ]

    valid_cited: dict[str, Any] = {}  # finding id -> finding, only usable findings
    prospect_claim_numbers: list[tuple[NumberMention, Any]] = []  # (mention in claim text, its finding)

    for c in claims:
        about = (_field(c, "about") or "prospect").strip().lower()
        claim_text = _field(c, "claim_text") or ""
        if not claim_text.strip():
            block("evidence:empty_claim")
            continue
        if _norm_text(claim_text).rstrip(".!?") not in norm_msg:
            block("evidence:claim_not_in_message")
        if about == "offer":
            continue  # numbers are still checked below against findings / allow-list
        # anything that is not explicitly about our offer is treated as a claim about the prospect
        fid = _field(c, "finding_id")
        if not fid:
            block("evidence:untraced_claim")
            for n in extract_numbers(claim_text):
                prospect_claim_numbers.append((n, None))
            continue
        finding = findings_by_id.get(fid)
        problems = finding_problems(finding, company_id=company_id, person_id=person_id, now=now)
        for p in problems:
            block(p)
        if (
            finding is not None
            and (_field(finding, "kind") or "") == "estimate"
            and not _REQUIRED_ESTIMATE_LABEL.search(claim_text)
        ):
            block("evidence:estimate_unlabelled")
        usable = finding if not problems else None
        if usable is not None:
            valid_cited[fid] = usable
        for n in extract_numbers(claim_text):
            prospect_claim_numbers.append((n, usable))

    def matches_cited(n: NumberMention) -> bool:
        return any(number_matches(n, _field(f, "value_num"), _field(f, "unit")) for f in valid_cited.values())

    def matches_allow(n: NumberMention) -> bool:
        return any(number_matches(n, v, u, exact=True) for v, u in allow)

    # 1. numbers inside declared prospect claims must match THAT claim's finding
    for n, f in prospect_claim_numbers:
        if f is not None and (
            number_matches(n, _field(f, "value_num"), _field(f, "unit")) or matches_cited(n)
        ):
            continue
        if matches_allow(n):
            block(f"evidence:prospect_number_from_allowlist:{n.raw}")
        else:
            block(f"evidence:prospect_number_without_finding:{n.raw}")

    names = [re.escape(x.strip()) for x in prospect_names if x and len(x.strip()) >= 3]
    name_re = re.compile(r"\b(" + "|".join(names) + r")\b", re.IGNORECASE) if names else None
    # a digit inside the prospect's own name ("AK7 Motors", "777 Cars Trading") is a name, not a claim
    name_spans = [m.span() for m in name_re.finditer(text)] if name_re else []

    def in_name(n: Any) -> bool:
        return any(a <= n.span[0] and n.span[1] <= b for a, b in name_spans)

    # 2. every number in the message matches a cited finding or the allow-list
    mentions = [n for n in extract_numbers(text) if not in_name(n)]
    for n in mentions:
        if not (matches_cited(n) or matches_allow(n)):
            block(f"evidence:unsupported_number:{n.raw}")

    # 3. undeclared prospect claims: a clause that talks about the prospect (you/your/their name) and is
    #    not about what WE offer may only use numbers from a cited finding.
    ascii_text = to_ascii_digits(text)
    for s, e in _clauses(ascii_text):
        clause = ascii_text[s:e]
        about_prospect = bool(_SECOND_PERSON.search(clause) or (name_re and name_re.search(clause)))
        if not about_prospect or _OFFER_MARKER.search(clause):
            continue
        for n in mentions:
            if s <= n.span[0] and n.span[1] <= e and not matches_cited(n) and matches_allow(n):
                block(f"evidence:prospect_number_from_allowlist:{n.raw}")
    return reasons
