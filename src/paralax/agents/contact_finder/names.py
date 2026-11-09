"""Name matching for WhatsApp confidence (CF-023), with Agent 3's canonical name keys (Buyer Mapper defaults
``names``: honorifics, particles, Latin variants). Pure.

A FULL match is the given name plus the family or father's name (by canonical key), or the full Arabic name;
anything else (given name only, another name, a company name, no name) is not a full match. The name only sets
confidence; it never blocks a verified number (owner decision D4). Arabic and Latin script are never compared
with each other (as in MM-025); the Arabic name is compared with ``name_ar``.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from typing import Any

_ARABIC = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿ]")
_LATIN = re.compile(r"[A-Za-z]")
_PUNCT = re.compile(r"[^\w\s]|_")
_AR_DIACRITICS = re.compile(r"[ً-ْٰـ]")
_FALLBACK = {
    "honorifics": ["sheikh", "shaikh", "sheikha", "dr", "eng", "engineer", "mr", "mrs", "ms", "he"],
    "honorifics_ar": ["الشيخ", "الشيخة", "سعادة", "د", "م", "الدكتور", "المهندس"],
    "particles_dropped_in_key": ["al", "el", "bin", "ibn", "bint", "abu", "ben"],
    "variants": {},
}


@lru_cache(maxsize=1)
def name_rules() -> dict[str, Any]:
    """Agent 3's ``names`` block (buyer_mapper/defaults.yaml); built-in fallback when it can't be read."""
    try:
        from paralax.agents.knowledge import KnowledgeBase

        names = dict(KnowledgeBase.load("buyer_mapper").defaults.get("names") or {})
    except Exception:  # noqa: BLE001
        names = {}
    return {k: names.get(k) or v for k, v in _FALLBACK.items()}


def script(text: str | None) -> str:
    t = text or ""
    return "ar" if len(_ARABIC.findall(t)) > len(_LATIN.findall(t)) else "latin"


def _clean(text: str) -> str:
    s = unicodedata.normalize("NFKC", text or "").casefold()
    s = _AR_DIACRITICS.sub("", s)
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ى", "ي")
    return s


@lru_cache(maxsize=1)
def _variant_index() -> dict[str, str]:
    out: dict[str, str] = {}
    for canon, variants in (name_rules().get("variants") or {}).items():
        for v in [canon, *(variants or [])]:
            out[" ".join(str(v).casefold().replace("-", " ").split())] = str(canon)
    return out


def name_key(text: str | None) -> list[str]:
    """Canonical tokens: honorifics and particles dropped, Latin variants folded (mohd -> muhammad), the
    Arabic article ال stripped from each token."""
    rules = name_rules()
    s = _clean(text or "")
    hon = {_clean(h).strip(".").strip() for h in [*rules["honorifics"], *rules["honorifics_ar"]]}
    s = _PUNCT.sub(" ", s.replace("-", " "))
    toks = [t for t in s.split() if t]
    while toks and toks[0] in hon:
        toks = toks[1:]
    particles = {str(p).strip("-").casefold() for p in rules["particles_dropped_in_key"]}
    idx = _variant_index()
    out = []
    for t in toks:
        if t in particles:
            continue
        if script(t) == "ar":
            t = t[2:] if t.startswith("ال") and len(t) > 3 else t
        else:
            for p in ("al", "el"):  # "alsayed" -> "sayed", only when what remains is a name
                if t.startswith(p) and len(t) > len(p) + 2 and t[len(p) :] in idx:
                    t = t[len(p) :]
            t = idx.get(t, t)
        out.append(t)
    return out


def full_name_match(profile_name: str | None, *, full_name: str = "", name_ar: str = "") -> bool:
    """True when the WhatsApp profile name has the given name AND a family/father name of the person."""
    name = (profile_name or "").strip()
    if not name:
        return False
    target = name_ar if script(name) == "ar" else full_name
    if not target or script(target) != script(name):
        return False
    have, want = name_key(name), name_key(target)
    if len(want) < 2 or len(have) < 2:
        return False
    return have[0] == want[0] and bool(set(have[1:]) & set(want[1:]))


def company_name_match(profile_name: str | None, company_name: str | None) -> bool:
    """A business profile named after the company (all core tokens of one inside the other)."""
    a, b = name_key(profile_name), name_key(company_name)
    if not a or not b:
        return False
    sa, sb = set(a), set(b)
    return sa <= sb or sb <= sa
