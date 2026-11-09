"""Names (BM-024 to BM-027): canonical name keys, honorifics, common names, "is this a person's name".

Latin is compared with Latin only (``names.compare_scripts_directly: false``); the Arabic name is kept as the
source writes it and never transliterated. Honorifics are stripped only at the START of a name, so a family
name "Sheikh" (Imran Sheikh) or "Al-Sayed" stays part of the name.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

_PUNCT = re.compile(r"[^\w\s']+", re.UNICODE)


@dataclass(frozen=True)
class NameInfo:
    written: str
    honorific: str | None  # as written in the source ("Sheikh", "Dr")
    key: str  # canonical key, e.g. "muhammad sayed"
    tokens: tuple[str, ...]  # canonical tokens (particles dropped)
    escalate: bool  # honorific in names.escalate_honorifics (BM-026)

    @property
    def given(self) -> str:
        return self.tokens[0] if self.tokens else ""

    @property
    def family(self) -> str:
        return self.tokens[-1] if len(self.tokens) > 1 else ""


def fold(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "").casefold()
    return " ".join(t.split())


def _words(text: str) -> list[str]:
    t = fold(text).replace("-", " ").replace("’", "'")
    return [w for w in _PUNCT.sub(" ", t).split() if w]


@lru_cache(maxsize=64)
def _variant_map(items: tuple[tuple[str, tuple[str, ...]], ...]) -> dict[str, str]:
    out: dict[str, str] = {}
    for canon, variants in items:
        for v in variants:
            vw = " ".join(_words(v))
            if " " not in vw:
                out.setdefault(vw, canon)
    return out


def _variants(d: Any) -> dict[str, str]:
    raw = d.get("names.variants") or {}
    return _variant_map(tuple((str(k), tuple(map(str, v or []))) for k, v in raw.items()))


# "sayed" is both سعيد (said) and سيد (sayyid): mapped to "said" only when the Arabic confirms سعيد
# (defaults.yaml names.variants comment); otherwise it stays as written.
_AMBIGUOUS_SAID = {"sayed"}


def _honorific_prefix(words: list[str], raw_tokens: list[str], d: Any) -> tuple[str | None, int]:
    hons = sorted(
        {" ".join(_words(h)) for h in (d.get("names.honorifics") or []) if _words(h)},
        key=lambda h: -len(h.split()),
    )
    for h in hons:
        n = len(h.split())
        if len(words) > n and " ".join(words[:n]) == h:
            return " ".join(raw_tokens[:n]).strip(" .,"), n
    return None, 0


def parse_name(name: str | None, *, name_ar: str | None = None, d: Any) -> NameInfo:
    """Canonical key: case-fold, strip a LEADING honorific, drop particles, map spelling variants."""
    written = (name or "").strip()
    raw_tokens = [t for t in re.split(r"[\s]+", written.replace("-", " ")) if t]
    words = _words(written)
    honorific, skip = _honorific_prefix(words, raw_tokens, d)
    words = words[skip:]
    particles = {" ".join(_words(p)) for p in (d.get("names.particles_dropped_in_key") or [])}
    vmap = _variants(d)
    ar = fold(name_ar or "")
    out: list[str] = []
    for w in words:
        if w in particles:
            continue
        if w in _AMBIGUOUS_SAID:
            out.append("said" if "سعيد" in ar else w)
            continue
        out.append(vmap.get(w, w))
    esc = {fold(h).strip(" .") for h in (d.get("names.escalate_honorifics") or [])}
    escalate = bool(honorific) and fold(honorific or "").strip(" .") in esc
    if not escalate and name_ar:  # an Arabic-only honorific (الشيخ) escalates too
        escalate = any(fold(name_ar).startswith(fold(h)) for h in esc if not h.isascii())
    return NameInfo(written, honorific, " ".join(out), tuple(out), escalate)


def is_common(info: NameInfo, d: Any) -> bool:
    """BM-027: both the given and the family part are on the common lists."""
    given = set(map(str, d.get("names.common_given") or []))
    family = {" ".join(_words(f)) for f in d.get("names.common_family") or []}
    fam = info.family
    fam_canon = _variants(d).get(fam, fam)
    return bool(info.given in given and fam and (fam in family or fam_canon in family))


def is_initial(token: str) -> bool:
    return len(token.strip(".")) <= 1


def names_a_person(name: str | None, d: Any) -> bool:
    """A signature names a person when, after the honorific, at least one part is more than an initial
    ("Omar" yes, "Dr. S." no; BM-018)."""
    info = parse_name(name, d=d)
    return any(not is_initial(t) for t in info.tokens)


def complete_name(info: NameInfo) -> bool:
    """Given name and family name, neither an initial."""
    real = [t for t in info.tokens if not is_initial(t)]
    return len(real) >= 2


def shares_family_name(info: NameInfo, others: Iterable[NameInfo]) -> bool:
    fam = info.family
    return bool(fam) and any(o.family == fam and o.key != info.key for o in others)


def dnc_keys(names: Iterable[str], d: Mapping[str, Any] | Any) -> set[str]:
    return {parse_name(n, d=d).key for n in names if n}
