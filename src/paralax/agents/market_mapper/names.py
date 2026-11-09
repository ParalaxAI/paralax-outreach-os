"""Company-name standardisation and similarity (MM-022, MM-024, MM-025). Pure functions, stdlib only.

Similarity = max(Jaro-Winkler on the core name, token-set ratio on the core tokens) [S20: no single metric is
best]. Arabic-script and Latin-script names are never compared (MM-025, locked).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_NO_SPACE = re.compile(r"[.'’`ـ]")  # dots, apostrophes and the Arabic tatweel vanish ("L.L.C." -> "llc")
_PUNCT = re.compile(r"[^\w\s]|_")
_ARABIC = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿ]")
_LATIN = re.compile(r"[A-Za-z]")


def basic(text: str | None) -> str:
    s = unicodedata.normalize("NFKC", text or "").casefold().translate(_AR_DIGITS)
    s = _NO_SPACE.sub("", s)
    s = _PUNCT.sub(" ", s)
    return " ".join(s.split())


def script(text: str | None) -> str:
    """``ar`` when the name is written in Arabic script, ``latin`` otherwise (empty -> ``latin``)."""
    t = text or ""
    ar, la = len(_ARABIC.findall(t)), len(_LATIN.findall(t))
    return "ar" if ar > la else "latin"


@dataclass(frozen=True)
class NameRules:
    legal_suffixes: tuple[tuple[str, ...], ...]
    articles: frozenset[str]
    arabic_prefix_articles: tuple[str, ...]

    @classmethod
    def from_lists(cls, legal_suffixes: Iterable[str], articles: Iterable[str]) -> NameRules:
        seqs = {tuple(basic(x).split()) for x in legal_suffixes}
        arts = {basic(a) for a in articles if basic(a)}
        ar_prefix = tuple(sorted({a for a in arts if script(a) == "ar"}, key=len, reverse=True))
        return cls(
            legal_suffixes=tuple(sorted((s for s in seqs if s), key=len, reverse=True)),
            articles=frozenset(a for a in arts if script(a) == "latin"),
            arabic_prefix_articles=ar_prefix,
        )


def name_tokens(name: str | None, rules: NameRules) -> list[str]:
    """Standardised tokens: legal suffixes stripped from the end, articles removed (MM-022)."""
    toks = basic(name).split()
    changed = True
    while changed and toks:
        changed = False
        for seq in rules.legal_suffixes:
            n = len(seq)
            if len(toks) > n and tuple(toks[-n:]) == seq:
                toks = toks[:-n]
                changed = True
                break
    out = []
    for t in toks:
        if t in rules.articles:
            continue
        for art in rules.arabic_prefix_articles:
            if t.startswith(art) and len(t) > len(art) + 1:
                t = t[len(art) :]
                break
        out.append(t)
    return out or toks


def core_tokens(tokens: Sequence[str], generic: Iterable[str]) -> list[str]:
    """Tokens without the industry-generic words (low idf). Falls back to all tokens if nothing is left."""
    g = {basic(x) for x in generic}
    core = [t for t in tokens if t not in g]
    return core or list(tokens)


# ----------------------------------------------------------------------------------------- similarity


def jaro(a: str, b: str) -> float:
    if a == b:
        return 1.0 if a else 0.0
    la, lb = len(a), len(b)
    if not la or not lb:
        return 0.0
    window = max(la, lb) // 2 - 1
    window = max(window, 0)
    ma, mb = [False] * la, [False] * lb
    matches = 0
    for i, ch in enumerate(a):
        lo, hi = max(0, i - window), min(lb, i + window + 1)
        for j in range(lo, hi):
            if not mb[j] and b[j] == ch:
                ma[i] = mb[j] = True
                matches += 1
                break
    if not matches:
        return 0.0
    transpositions, k = 0, 0
    for i in range(la):
        if ma[i]:
            while not mb[k]:
                k += 1
            if a[i] != b[k]:
                transpositions += 1
            k += 1
    m = float(matches)
    return (m / la + m / lb + (m - transpositions / 2) / m) / 3


def jaro_winkler(a: str, b: str, *, prefix_scale: float = 0.1, max_prefix: int = 4) -> float:
    """Standard Jaro-Winkler (p = 0.1, prefix up to 4: the textbook constants of the metric itself)."""
    j = jaro(a, b)
    prefix = 0
    for x, y in zip(a[:max_prefix], b[:max_prefix], strict=False):
        if x != y:
            break
        prefix += 1
    return j + prefix * prefix_scale * (1 - j)


def _ratio(a: str, b: str) -> float:
    if not a and not b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def token_set_ratio(ta: Sequence[str], tb: Sequence[str]) -> float:
    sa, sb = set(ta), set(tb)
    if not sa or not sb:
        return 0.0
    inter = " ".join(sorted(sa & sb))
    da, db = " ".join(sorted(sa - sb)), " ".join(sorted(sb - sa))
    if inter and (not da or not db):
        return 1.0  # one name's tokens are a subset of the other's
    t1, t2 = f"{inter} {da}".strip(), f"{inter} {db}".strip()
    scores = [_ratio(t1, t2)]
    if inter:
        scores += [_ratio(inter, t1), _ratio(inter, t2)]
    return max(scores)


def similarity(core_a: Sequence[str], core_b: Sequence[str]) -> float:
    return max(jaro_winkler(" ".join(core_a), " ".join(core_b)), token_set_ratio(core_a, core_b))


def common_leading_words(names: Sequence[str]) -> str:
    """The longest run of leading words shared by every name (case-insensitive), in the first name's
    casing."""
    split = [n.split() for n in names if n and n.strip()]
    if not split:
        return ""
    first = split[0]
    n = 0
    while n < len(first) and all(len(s) > n and s[n].casefold() == first[n].casefold() for s in split):
        n += 1
    return " ".join(first[:n]).strip(" -|,")
