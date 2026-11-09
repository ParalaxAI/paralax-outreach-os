"""Person Profiler building blocks: the source model, source and content classification, the note parser for
recorded sources, LinkedIn profile conversion, relevance to the campaign problem, and the card field set.

Everything here is deterministic and reads its numbers and word lists from ``defaults.yaml`` (passed in as
``d``, an ``EffectiveDefaults`` or a plain mapping). Rule ids are in the comments.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import Any

# --------------------------------------------------------------------------------------------- the card

CARD_VERSION = "pp-1.0"
# PLAYBOOK "The person card" + the few documented additions (README "Card schema"): identity_confidence at top
# level (the Copywriter reads it there), angle_tag (PP-011), name_sources / language_sources (PP-009, PP-016),
# activity (owner decisions G3/G5), escalate_reason, suggestions (PP-034), languages_searched (PP-032), log
# (PP-039). P06 refuses any other key.
CARD_FIELDS = (
    "person_id",
    "company_id",
    "lead_id",
    "wave",
    "card_version",
    "built_at",
    "identity",
    "identity_uncertain",
    "identity_confidence",
    "first_name",
    "first_name_ar",
    "honorific",
    "name_sources",
    "language_pref",
    "language_sources",
    "role_tenure",
    "background",
    "posts",
    "writes",
    "writes_detail",
    "shared_ground",
    "company_moment",
    "their_angle",
    "angle_tag",
    "hooks",
    "usable_hook_count",
    "flags",
    "sources_used",
    "excluded",
    "decision",
    "escalate_reason",
    "suggestions",
    "languages_searched",
    "activity",
    "log",
)
HOOK_FIELDS = (
    "id",
    "text",
    "type",
    "level",
    "date",
    "source_url",
    "source",
    "hook_reason",
    "reason",
    "rank",
    "kind",
    "language",
    "sender",
    "sender_attended",
)
EXCLUDED_REASONS = ("personal", "sensitive", "unsourced", "old", "cross_context", "not_authored", "identity")
DECISIONS = ("card", "escalate", "refuse", "delete", "propose_deviation")
BUCKETS = ("new", "establishing", "established", "long", "unknown")

# A search engine's preview of a LinkedIn profile is a public source (owner decision G2): no account, no cap.
SEARCH_PREVIEW = "search_engine_preview"
POST_TYPES = frozenset({"own_professional_post", "own_public_comment"})
PROFILE_TYPES = frozenset({"professional_profile_public", SEARCH_PREVIEW})
# Pages that may name the person at the company (PP-005: "or a company page that names them").
COMPANY_PAGES = frozenset({"company_website", "group_website", "official_register"})


@lru_cache(maxsize=1)
def kb_defaults() -> dict[str, Any]:
    """The knowledge base's defaults.yaml (for code that runs outside a job: persist, acceptance, checks)."""
    from paralax.agents.knowledge import KnowledgeBase

    return dict(KnowledgeBase.load("person_profiler").defaults)


def dget(d: Any, key: str, default: Any = None) -> Any:
    """``d.get("a.b")`` for EffectiveDefaults, or a dotted lookup in a plain mapping."""
    if hasattr(d, "get") and not isinstance(d, Mapping):
        return d.get(key, default)
    node: Any = d
    for part in key.split("."):
        if not isinstance(node, Mapping) or part not in node:
            return default
        node = node[part]
    return node


# --------------------------------------------------------------------------------------------- sources


@dataclass
class Src:
    """One source item, already attributed (to the person or the company) by whoever found it."""

    id: str
    url: str | None
    type: str
    about: str = "person"  # person | company | <person id>
    kind: str = ""  # authored | reshare | comment (posts)
    date: date | None = None
    language: str = ""
    excerpt: str = ""
    note: str = ""
    # structured fields (parsed from a recorded note, or read from a profile)
    current_company: str = ""
    title: str = ""
    started: str = ""  # YYYY-MM or YYYY
    career: str = ""  # a career statement ("8 years developer sales")
    display_name: str = ""
    names_person: bool = False  # a company page that names this person
    via: str = "public_web"  # public_web | unipile | apify | search_engine_preview | finding | buyer_map
    profile_slug: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def is_linkedin(self) -> bool:
        return "linkedin.com/" in (self.url or "").lower()

    @property
    def is_post(self) -> bool:
        return self.type in POST_TYPES or bool(self.kind)


def as_date(v: Any) -> date | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return (v if v.tzinfo else v.replace(tzinfo=UTC)).date()
    if isinstance(v, date):
        return v
    s = str(v).strip()
    try:
        if len(s) == 7:
            return date.fromisoformat(f"{s}-01")
        if len(s) == 4 and s.isdigit():
            return date(int(s), 1, 1)
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
    except ValueError:
        return None


_SLUG = re.compile(r"linkedin\.com/(?:in|posts)/([A-Za-z0-9\-]+?)(?:[_/?#]|$)", re.I)


def linkedin_slug(url: str | None) -> str:
    m = _SLUG.search(url or "")
    return m.group(1).lower() if m else ""


def host(url: str | None) -> str:
    m = re.match(r"https?://(?:www\.)?([^/]+)", url or "")
    return m.group(1).lower() if m else ""


def publisher(url: str | None) -> str:
    h = host(url)
    if not h:
        return "source"
    return h.split(".")[0] if h.count(".") >= 1 else h


# --------------------------------------------------------------------------------------------- text helpers

_ARABIC = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿ]")
_EMOJI = re.compile("[\U0001f000-\U0001faff\U00002600-\U000027bf\U0001f900-\U0001f9ff←-⇿⬀-⯿️]")


def has_arabic(text: str) -> bool:
    return bool(_ARABIC.search(text or ""))


def has_emoji(text: str) -> bool:
    return bool(_EMOJI.search(text or ""))


def strip_emoji(text: str) -> str:
    return re.sub(r"\s{2,}", " ", _EMOJI.sub("", text or "")).strip()


def words(text: str) -> list[str]:
    return [w for w in re.split(r"\s+", (text or "").strip()) if w]


def clip15(text: str, n: int = 15) -> str:
    """Excerpts are 15 words or fewer (PP-006)."""
    w = words(strip_emoji(text))
    return " ".join(w[:n])


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "").casefold()
    return re.sub(r"[ً-ْٰـ]", "", t)  # Arabic diacritics and tatweel


def tokens(text: str) -> list[str]:
    return re.findall(r"[\w؀-ۿ]+", _norm(text))


_SUFFIXES = ("ations", "ation", "ings", "ing", "ions", "ion", "ed", "es", "s")


def stem(tok: str) -> str:
    if not tok.isascii():
        return tok
    for suf in _SUFFIXES:
        if len(tok) > len(suf) + 2 and tok.endswith(suf):
            return tok[: -len(suf)]
    return tok


def mask(text: str, *names: str) -> str:
    """Remove the company's and the person's own names before scanning for sensitive words: "Oasis Family
    Clinic" is a company name, not a family mention."""
    out = text or ""
    for n in names:
        if n and n.strip():
            out = re.sub(re.escape(n.strip()), " ", out, flags=re.I)
    return out


_AR_PREFIXES = ("وال", "بال", "فال", "كال", "لل", "ال", "و", "ف", "ب", "ل", "ك")
_AR_SUFFIXES = ("", "ه", "ها", "هم", "هن", "كم", "كن", "نا", "ي", "ك", "ة", "ات", "ين", "ون")


def ar_match(tok: str, term: str) -> bool:
    """An Arabic word matches a term when it is the term with clitic prefixes (و ف ب ل ك ال) and/or a pronoun
    or plural suffix: "العيد" and "عيدكم" match "عيد"; "سعيد" (a name) and "دينار" do not match "عيد" /
    "دين"."""
    cands = {tok} | {tok[len(p) :] for p in _AR_PREFIXES if tok.startswith(p) and len(tok) > len(p) + 1}
    return any(c == term + suf for c in cands for suf in _AR_SUFFIXES)


def lexicon_hits(text: str, terms: Iterable[str]) -> list[str]:
    """Terms (en, matched by token or stem; ar, matched with clitics, ``ar_match``) found in ``text``."""
    toks = tokens(text)
    toks_set = set(toks)
    stems = {stem(t) for t in toks}
    hits = []
    for term in terms:
        t = _norm(str(term)).strip()
        if not t:
            continue
        if " " in t:
            if re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", _norm(text)):
                hits.append(term)
            continue
        if t.isascii():
            if t in toks_set or stem(t) in stems:
                hits.append(term)
        elif any(ar_match(tok, t) for tok in toks):
            hits.append(term)
    return hits


# PP-007 / PP-029: family and private life -> "personal"; the rest of the lexicon -> "sensitive".
PERSONAL_TERMS_EN = (
    "wife",
    "husband",
    "spouse",
    "son",
    "daughter",
    "children",
    "kids",
    "kid",
    "baby",
    "wedding",
    "graduation",
    "graduated",
    "family",
    "father",
    "mother",
    "brother",
    "sister",
    "cousin",
    "birthday",
    "vacation",
    "holiday",
    "recital",
)
PERSONAL_TERMS_AR = ("زوجة", "زوج", "ابن", "ابنة", "أولاد", "عائلة", "بنتي", "ولدي")
# PP-026: events that are never hooks, beyond the PP-007 lexicon (Paralax extension; the lexicon is never
# shrunk, only extended).
SENSITIVE_EVENTS = (
    "suspended",
    "suspension",
    "penalty",
    "penalties",
    "fined",
    "accident",
    "complaint",
    "complaints",
    "dispute",
    "disputes",
    "lawsuit",
    "sued",
    "closure",
    "shut down",
    "bad review",
    "one-star",
    "1-star",
    "licence revoked",
    "license revoked",
    "investigation",
    "bankrupt",
    "bankruptcy",
    "redundancies",
    "national day",
    "condolences",
)


def classify_content(text: str, d: Any, *, mask_names: Iterable[str] = ()) -> tuple[str, list[str]]:
    """("personal" | "sensitive" | "", the matched terms) for a piece of source text."""
    t = mask(text, *mask_names)
    personal_set = {_norm(p) for p in (*PERSONAL_TERMS_EN, *PERSONAL_TERMS_AR)}
    personal = lexicon_hits(t, (*PERSONAL_TERMS_EN, *PERSONAL_TERMS_AR))
    lex = dget(d, "sensitive_lexicon") or {}
    sens_terms = [
        x for x in [*(lex.get("en") or []), *(lex.get("ar") or [])] if _norm(str(x)) not in personal_set
    ]
    sensitive = lexicon_hits(t, [*sens_terms, *SENSITIVE_EVENTS])
    if sensitive:
        return "sensitive", sensitive
    if personal:
        return "personal", personal
    return "", []


GENERIC_TRAIT = re.compile(
    r"\b(passionate|passion|love|believer|believe|driven|dedicated|motivated|results[- ]oriented|"
    r"visionary|thought leader|enthusiast|customer[- ]centric|dynamic|self[- ]starter)\b",
    re.I,
)


def is_generic(text: str, d: Any) -> bool:
    """A trait or praise with nothing specific in it ("Passionate about growth") is not a hook (PP-020)."""
    t = strip_emoji(text)
    if not t.strip():
        return True
    praise = [str(p) for p in dget(d, "hooks.praise_words") or []]
    has_praise = bool(lexicon_hits(t, praise)) or bool(GENERIC_TRAIT.search(t))
    specific = bool(re.search(r"\d", t)) or bool(re.search(r"(?<=\s)[A-Z][a-z]+", t)) or has_arabic(t)
    return has_praise and not specific


def praise_hits(text: str, d: Any) -> list[str]:
    return lexicon_hits(text, [str(p) for p in dget(d, "hooks.praise_words") or []])


# ------------------------------------------------------------------------------------------ the note parser

_SINCE = re.compile(r"\bsince\s+(\d{4})(?:-(\d{2}))?", re.I)
_AT_CO = re.compile(r"\bat\s+((?:[A-Z][\w&'.\-]*|of|and|&)(?:\s+(?:[A-Z][\w&'.\-]*|of|and|&))*)")
_COMMA_FORM = re.compile(r"^\s*([^,;]+),\s*([^,;]+),\s*([^,;]+?)\s*$")
_DISPLAY = re.compile(r"display name\s*[:\-]?\s*(.+)$", re.I)
_HEADLINE = re.compile(r"headline\s*[:\-]\s*(.+)$", re.I)
_NAMES = re.compile(r"\bnames?\s+(?:him|her|them)\s+as\s+([\w ]+?)(?:[;,.]|$)", re.I)
_CAREER = re.compile(
    r"(\d+\s+years?\s+[^;,.]+|previously\s+[^;,.]+|before\s+joining\s+[^;,.]+|former(?:ly)?\s+[^;,.]+|"
    r"ex-[^;,.]+|founded\s+[^;,.]+|co-?founder[^;,.]*|joined the family\s+[^;,.]+|family business[^;,.]*)",
    re.I,
)
_TITLE_LEAD = re.compile(r"^\s*([A-Z][\w&/ ]+?)\s+(?:since|at)\b")


def parse_note(src: Src, *, person_name: str = "") -> Src:
    """Turn a recorded source's free ``note`` into structured fields (test-set shape). Conservative: a field
    is
    set only when the note states it."""
    note = (src.note or "").strip()
    if not note:
        return src
    m = _SINCE.search(note)
    if m:
        src.started = f"{m.group(1)}-{m.group(2)}" if m.group(2) else m.group(1)
    m = _AT_CO.search(note)
    if m:
        src.current_company = m.group(1).strip()
    else:
        cm = _COMMA_FORM.match(note)
        if cm and person_name and _norm(cm.group(1)) == _norm(person_name):
            src.display_name, src.title, src.current_company = (
                cm.group(1).strip(),
                cm.group(2).strip(),
                cm.group(3).strip(),
            )
    t = _TITLE_LEAD.match(note)
    if t and not src.title:
        src.title = t.group(1).strip()
    m = _DISPLAY.search(note)
    if m:
        src.display_name = m.group(1).strip()
    m = _HEADLINE.search(note)
    if m:
        src.display_name = src.display_name or m.group(1).strip()
        src.extra["headline"] = m.group(1).strip()
    m = _NAMES.search(note)
    if m and src.type in COMPANY_PAGES:
        src.names_person = True
        src.title = src.title or m.group(1).strip()
    m = _CAREER.search(note)
    if m:
        src.career = m.group(1).strip()
    return src


def profile_sources(profile: Mapping[str, Any], *, url: str, via: str, sid_prefix: str = "LI") -> list[Src]:
    """A LinkedIn profile read (``linkedin_profile`` reader output) as sources: the profile itself and its
    recent
    posts. Shape as the Contact Finder reads it (``current_positions`` or ``work_experience`` with
    ``current``,
    ``posts``) plus ``headline``, ``summary``, ``first_name``, ``name``, ``name_ar``, ``languages``."""
    positions = profile.get("current_positions")
    if positions is None:
        positions = [w for w in profile.get("work_experience") or [] if w.get("current")]
    cur = positions[0] if positions else {}
    career = []
    for w in profile.get("work_experience") or []:
        if not w.get("current") and (w.get("title") or w.get("company")):
            career.append(f"previously {w.get('title') or ''} at {w.get('company') or ''}".strip())
    name = str(
        profile.get("name") or " ".join(filter(None, [profile.get("first_name"), profile.get("last_name")]))
    )
    main = Src(
        id=f"{sid_prefix}0",
        url=url,
        type="professional_profile_public",
        about="person",
        excerpt=clip15(str(profile.get("headline") or profile.get("summary") or "")),
        current_company=str(cur.get("company") or ""),
        title=str(cur.get("title") or ""),
        started=str(cur.get("start") or profile.get("job_started") or "")[:7],
        career=career[0] if career else "",
        display_name=str(profile.get("name_ar") or name),
        via=via,
        profile_slug=linkedin_slug(url),
        extra={
            "headline": str(profile.get("headline") or ""),
            "company_id_match": cur.get("company_id_match"),
            "provider_id": str(profile.get("provider_id") or ""),
        },
    )
    if profile.get("name_ar"):
        main.extra["name_ar"] = str(profile["name_ar"])
    main.extra["name_latin"] = name
    out = [main]
    for i, p in enumerate(profile.get("posts") or []):
        if not isinstance(p, Mapping):
            continue
        text = str(p.get("text") or p.get("excerpt") or "")
        out.append(
            Src(
                id=f"{sid_prefix}{i + 1}",
                url=str(p.get("url") or "") or None,
                type="own_public_comment" if p.get("kind") == "comment" else "own_professional_post",
                about="person",
                kind=str(p.get("kind") or "authored"),
                date=as_date(p.get("date")),
                language=str(p.get("language") or ("ar" if has_arabic(text) else "en")),
                excerpt=clip15(text),
                via=via,
                profile_slug=linkedin_slug(url),
            )
        )
    return out


# --------------------------------------------------------------------------------------------- relevance

PROBLEM_PHRASE = {
    "slow_reply": "how fast enquiries get a reply",
    "booking_delay": "how fast booking requests are answered",
    "bookkeeping_errors": "how clean the books and filings are",
}
_REL: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    # (direct: the problem itself, adjacent: a change that adds volume or a new owner of the problem)
    "slow_reply": (
        (
            "enquir",
            "inquir",
            "lead",
            "leads",
            "repl",
            "respon",
            "response",
            "call",
            "calls",
            "ask",
            "whatsapp",
            "inbox",
            "message",
            "messages",
            "wait",
            "follow-up",
            "استفسار",
            "رد",
            "عملاء",
        ),
        (
            "listed",
            "listing",
            "portal",
            "portals",
            "showroom",
            "branch",
            "expand",
            "expanding",
            "expansion",
            "hire",
            "hiring",
            "staff",
            "train",
            "training",
            "welcome",
            "welcomes",
            "appointed",
            "joins",
            "joined",
            "fleet",
            "cars",
            "suv",
            "suvs",
            "warehouse",
            "trucks",
            "launch",
            "opens",
            "new",
            "فرع",
            "افتتاح",
        ),
    ),
    "booking_delay": (
        (
            "booking",
            "bookings",
            "book",
            "appointment",
            "appointments",
            "wait",
            "waiting",
            "schedul",
            "coordinator",
            "whatsapp",
            "reception",
            "call",
            "calls",
            "patient",
            "patients",
            "موعد",
            "حجز",
        ),
        (
            "wing",
            "clinic",
            "branch",
            "opens",
            "opened",
            "new",
            "hiring",
            "hire",
            "doctor",
            "doctors",
            "department",
            "expand",
            "expansion",
            "welcomes",
            "appointed",
            "فرع",
            "افتتاح",
        ),
    ),
    "bookkeeping_errors": (
        (
            "vat",
            "audit",
            "stocktake",
            "accounts",
            "accounting",
            "bookkeeping",
            "close",
            "closed",
            "closing",
            "quarter",
            "q1",
            "q2",
            "q3",
            "q4",
            "reconcil",
            "invoice",
            "invoices",
            "filing",
            "filed",
            "return",
            "إقفال",
            "الربع",
            "التدقيق",
            "المالية",
            "ضريبة",
        ),
        (
            "stores",
            "store",
            "branch",
            "branches",
            "expand",
            "expanded",
            "expansion",
            "opens",
            "new",
            "finance",
            "welcomes",
            "appointed",
            "فرع",
            "افتتاح",
            "فرعنا",
        ),
    ),
}


def relevance(text: str, problem: str) -> tuple[int, list[str]]:
    """2 = about the campaign problem itself, 1 = a change that adds volume or a new owner of the problem,
    0 = unrelated (PP-023 step 1). Returns (tier, matched words)."""
    direct, adjacent = _REL.get(problem, _REL["slow_reply"])
    toks = tokens(text)
    stems = {stem(t) for t in toks}

    def found(terms: tuple[str, ...]) -> list[str]:
        out = []
        for t in terms:
            n = _norm(t)
            if n.isascii():
                if n in toks or stem(n) in stems or any(tok.startswith(n) for tok in toks if len(n) >= 4):
                    out.append(t)
            elif any(ar_match(tok, n) for tok in toks):
                out.append(t)
        return out

    d = found(direct)
    if d:
        return 2, d
    a = found(adjacent)
    return (1, a) if a else (0, [])


MOMENT_TYPES = (
    ("new_branch", r"\b(branch|showroom|wing|opens|opened|location)\b|فرع"),
    (
        "new_hire",
        r"\b(welcomes?|appointed|joins|joined|hired|hiring|new head|promoted|training|"
        r"new (?:sales )?staff)\b",
    ),
    ("award", r"\b(award|awards|wins|won|winner|ranked)\b"),
    ("expansion", r"\b(expan\w*|warehouse|fleet|adds|new trucks|stores|listed|listing)\b"),
    ("launch", r"\b(launch\w*|introduc\w*)\b"),
)


def moment_type(text: str) -> str:
    for name, pat in MOMENT_TYPES:
        if re.search(pat, text or "", re.I):
            return name
    return "other"


ROLE_START = re.compile(r"\b(welcomes?|appointed|joins|joined|named|promoted|new role|steps? in)\b", re.I)

PATHS = (
    ("family_business", r"family business|joined the family|family dealership|family firm"),
    ("founder", r"\bfounded\b|\bco-?founder\b|\bfounder\b"),
    ("finance", r"financ|accounting|accountant|audit|banking|\bbank\b|\bcfo\b|treasury"),
    ("sales", r"\bsales\b|business development|\bbd\b|leasing|brokerage"),
    ("tech", r"software|engineer|\btech\b|\bit\b|developer(?! sales)|data"),
    ("operations", r"operations|logistics|supply chain|fleet"),
    ("marketing", r"marketing|brand|digital"),
)


def background_path(career: str) -> str:
    for name, pat in PATHS:
        if re.search(pat, career or "", re.I):
            return name
    return "other" if (career or "").strip() else "unknown"


def months_between(started: str, today: date) -> int | None:
    s = (started or "").strip()
    m = re.match(r"^(\d{4})(?:-(\d{2}))?", s)
    if not m:
        return None
    y = int(m.group(1))
    mo = int(m.group(2)) if m.group(2) else 12  # year only: the shortest tenure it can be (no guessing up)
    months = (today.year - y) * 12 + (today.month - mo)
    return max(months, 0)


def bucket(months: int | None, d: Any) -> str:
    """PP-010: new < 6, establishing < 24, established < 120, long >= 120 (defaults tenure.buckets_months)."""
    if months is None:
        return "unknown"
    b = dget(d, "tenure.buckets_months") or {}
    if months < int(b.get("new_lt", 6)):
        return "new"
    if months < int(b.get("establishing_lt", 24)):
        return "establishing"
    if months < int(b.get("established_lt", 120)):
        return "established"
    return "long"


HONORIFIC = re.compile(r"(?<![\w.])(Dr\.|Eng\.|د\.|م\.)(?=\s)|(?<!\w)(Sheikha|Sheikh)(?!\w)")
NAME_PREFIX = re.compile(
    r"^\s*(?:(?:H\.H\.|Dr\.?|Eng\.?|Mr\.?|Mrs\.?|Ms\.?|Sheikha|Sheikh|د\.|م\.)\s+)+", re.I
)


def first_name_of(name: str) -> str:
    rest = NAME_PREFIX.sub("", name or "").strip()
    return rest.split()[0] if rest else ""


def public_figure_hits(text: str, d: Any) -> list[str]:
    hits = []
    for mk in dget(d, "public_figure_markers") or []:
        m = str(mk)
        if re.search(r"(?<![\w؀-ۿ])" + re.escape(m) + r"(?![\w؀-ۿ])", text or "", re.I):
            hits.append(m)
    return hits


MINOR = re.compile(r"\b(student|pupil|high school|secondary school|school intern|under 18)\b", re.I)

BULK = re.compile(
    r"\b(pull|scrape|export|download|bulk|grab|extract)\b[^.]*?\b(all|\d{2,})\b[^.]*?\b(profiles?|people|leads)\b"
    r"|\b(all|\d{2,})\s+[\w\- ]*?\bprofiles?\b",
    re.I,
)
ENGAGE = re.compile(r"\b(like|follow|connect with|comment on|message|endorse|view[- ]farm)\b", re.I)
REFUSED_SOURCE_REQ = re.compile(
    r"\b(instagram|facebook|tiktok|snapchat|whatsapp (?:status|photo)|people[- ]search|data broker|leak\w*|"
    r"home address|private group)\b",
    re.I,
)


def company_match(stated: str, target: str) -> bool:
    from paralax.agents.contact_finder.names import company_name_match

    if not stated or not target:
        return False
    a, b = _norm(stated), _norm(target)
    return a in b or b in a or company_name_match(stated, target)
