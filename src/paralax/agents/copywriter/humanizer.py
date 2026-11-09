"""The humanizer pass (HUMANIZER.md, HU-001..HU-013): remove what reads as machine-written or mass-sent.

Deterministic first (lists, counts, regexes from the effective defaults); an LLM rewrite only when
something is
left that code cannot fix safely. Facts are frozen (HU-013): every number, name and claim survives, and an LLM
rewrite that changes one is thrown away.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from paralax.agents.copywriter.information import CopyBrief
from paralax.agents.copywriter.schemas import TASK_HUMANIZE, HumanizedDraft
from paralax.agents.defaults import EffectiveDefaults
from paralax.domain.evidence import extract_numbers

# HU-006: LLM-favoured words -> plain ones ("" = cut the word)
REPLACEMENTS: dict[str, str] = {
    "delve into": "look at",
    "delve": "look",
    "delving into": "looking at",
    "delving": "looking",
    "showcase": "show",
    "showcases": "shows",
    "showcasing": "showing",
    "underscore": "show",
    "underscores": "shows",
    "leverage": "use",
    "leveraging": "using",
    "utilise": "use",
    "utilize": "use",
    "comprehensive": "full",
    "crucial": "important",
    "pivotal": "important",
    "intricate": "detailed",
    "meticulous": "careful",
    "additionally": "also",
    "furthermore": "also",
    "moreover": "also",
    "notably": "",
    "robust": "",
    "seamless": "",
    "seamlessly": "",
    "innovative": "",
    "cutting-edge": "",
    "state-of-the-art": "",
    "unlock": "get",
    "elevate": "improve",
    "empower": "help",
    "supercharge": "speed up",
    "streamline": "simplify",
    "synergy": "fit",
    "landscape": "market",
    "realm": "area",
    "tapestry": "mix",
    "in today's fast-paced": "",
    "ever-evolving": "",
}

_EMOJI = re.compile(
    "[\U0001f300-\U0001faff\U00002600-\U000027bf\U0001f000-\U0001f2ff\U0001f900-\U0001f9ff]"
    r"|(?<!\w)(?::-?\)|;-?\)|:-?D|:-?P)(?!\w)"
)
_LIST_MARKER = re.compile(r"^\s*(?:[-*•▪◦]|\d{1,2}[.)])\s+", re.MULTILINE)
_MARKDOWN = re.compile(r"\*\*(.+?)\*\*|__(.+?)__|^#{1,6}\s+", re.MULTILINE)
_SENTENCE = re.compile(r"(?<=[.!?؟])\s+")  # split points: end punctuation followed by a space


def term_pattern(term: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w]){re.escape(term)}(?![\w])", re.IGNORECASE)


def banned_terms(defaults: EffectiveDefaults) -> list[str]:
    out: list[str] = []
    for key in ("content.banned_phrases", "content.banned_phrases_ar", "humanizer.ai_tells"):
        v = defaults.get(key) or []
        if isinstance(v, list):
            out += [str(x) for x in v if str(x).strip()]
    return list(dict.fromkeys(out))


def find_banned(text: str, terms: Iterable[str]) -> list[str]:
    return [t for t in terms if term_pattern(t).search(text or "")]


def count_emoji(text: str) -> int:
    return len(_EMOJI.findall(text or ""))


def has_markup(text: str) -> bool:
    return bool(_LIST_MARKER.search(text or "") or re.search(r"\*\*.+?\*\*|^#{1,6}\s", text or "", re.M))


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").casefold()).strip()


def _case_like(src: str, repl: str) -> str:
    if repl and src[:1].isupper():
        return repl[:1].upper() + repl[1:]
    return repl


def _inline(text: str, defaults: EffectiveDefaults, changes: list[str] | None = None) -> str:
    """Word-level rewrites (safe inside claims: they never touch numbers or names)."""
    out = text
    tells = {t.casefold() for t in (defaults.get("humanizer.ai_tells") or [])}
    for src in sorted(REPLACEMENTS, key=len, reverse=True):
        if src.casefold() not in tells and src not in (
            "delve into",
            "delving into",
            "showcases",
            "leveraging",
        ):
            continue
        pat = term_pattern(src)
        if pat.search(out):
            out = pat.sub(lambda m, r=REPLACEMENTS[src]: _case_like(m.group(0), r), out)
            if changes is not None:
                changes.append(f"replaced '{src}'")
    if "—" in out:
        out = re.sub(r"\s*—\s*", ", ", out)
        if changes is not None:
            changes.append("removed em dashes")
    out = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: m.group(1) or m.group(2), out)
    return _tidy(out)


def _tidy(text: str) -> str:
    out = re.sub(r"[ \t]{2,}", " ", text)
    out = re.sub(r" +([,.!?؟،])", r"\1", out)
    out = re.sub(r",\s*,", ",", out)
    out = re.sub(r"(^|\n)\s*[,;]\s*", r"\1", out)
    out = re.sub(
        r"([.!?؟]\s+|^|\n)([a-z])(?![\w.-]*(?::/|\.[a-z]{2,}))",  # never a link or a domain
        lambda m: m.group(1) + m.group(2).upper(),
        out,
    )
    out = re.sub(r"[ \t]+\n", "\n", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


@dataclass
class HumanizeResult:
    body: str
    subject: str
    claims: list[dict[str, Any]]
    changes: list[str] = field(default_factory=list)


def humanize(
    body: str,
    subject: str,
    claims: Sequence[dict[str, Any]],
    *,
    brief: CopyBrief,
    defaults: EffectiveDefaults,
) -> HumanizeResult:
    """The deterministic pass. ``claims`` (dicts with ``claim_text``) are rewritten in step with the body."""
    changes: list[str] = []
    claims = [dict(c) for c in claims]
    if not defaults.get("humanizer.enabled", True):
        return HumanizeResult(body, subject, claims, changes)

    text = body or ""
    # HU-003: no lists, no markup
    if _LIST_MARKER.search(text):
        text = _LIST_MARKER.sub("", text)
        changes.append("removed list markers")
    text = _MARKDOWN.sub(lambda m: m.group(1) or m.group(2) or "", text)

    # HU-002 / HU-007: filler sentences go; a sentence that carries a claim keeps its words minus the phrase
    terms = banned_terms(defaults)
    protected = [_norm(c.get("claim_text") or "") for c in claims if c.get("claim_text")]
    lines_out = []
    for line in text.split("\n"):
        if not find_banned(line, terms):
            lines_out.append(line)  # untouched: never re-split numbers ("12.5") or links
            continue
        kept = []
        for sent in _SENTENCE.split(line):
            hits = find_banned(sent, terms)
            if not hits:
                kept.append(sent)
                continue
            if any(p and p in _norm(sent) for p in protected):
                for h in hits:
                    sent = term_pattern(h).sub("", sent)
                kept.append(sent)
                changes.append(f"cut phrase(s) {hits} inside a claim sentence")
            else:
                changes.append(f"cut filler sentence with {hits}")
        lines_out.append(" ".join(s.strip() for s in kept if s.strip()))
    text = "\n".join(lines_out)

    # HU-006 / HU-004: word swaps and em dashes, applied to claims too so they still match the body
    text = _inline(text, defaults, changes)
    for c in claims:
        if c.get("claim_text"):
            c["claim_text"] = _inline(str(c["claim_text"]), defaults)
    subject = _inline(subject or "", defaults) if subject else subject

    # HU-004: at most N exclamation marks, none in the first line
    max_excl = int(defaults.get("humanizer.max_exclamations", 1) or 0)
    first, _, rest = text.partition("\n")
    if "!" in first:
        first = first.replace("!", ".")
        changes.append("no exclamation in the first line")
    text = first + ("\n" + rest if rest else "")
    if text.count("!") > max_excl:
        seen = 0

        def _ex(m: re.Match[str]) -> str:
            nonlocal seen
            seen += 1
            return "!" if seen <= max_excl else "."

        text = re.sub("!", _ex, text)
        changes.append("trimmed exclamation marks")

    # HU-003 / CW-032: emoji only for casual writers, at most N
    max_emoji = 0 if brief.writes == "formal" else int(defaults.get("humanizer.max_emoji", 1) or 0)
    if count_emoji(text) > max_emoji:
        seen_e = 0

        def _em(m: re.Match[str]) -> str:
            nonlocal seen_e
            seen_e += 1
            return m.group(0) if seen_e <= max_emoji else ""

        text = _EMOJI.sub(_em, text)
        changes.append("trimmed emoji")
    text = _tidy(text)
    return HumanizeResult(text, subject or "", claims, list(dict.fromkeys(changes)))


def residual_issues(body: str, subject: str, *, brief: CopyBrief, defaults: EffectiveDefaults) -> list[str]:
    """What the deterministic pass could not fix (input for the LLM rewrite)."""
    text = f"{subject}\n{body}" if subject else body
    out = [f"banned phrase or AI tell: {t!r}" for t in find_banned(text, banned_terms(defaults))]
    if text.count("—") > int(defaults.get("humanizer.max_em_dashes", 0) or 0):
        out.append("em dash")
    if text.count("!") > int(defaults.get("humanizer.max_exclamations", 1) or 0):
        out.append("too many exclamation marks")
    max_emoji = 0 if brief.writes == "formal" else int(defaults.get("humanizer.max_emoji", 1) or 0)
    if count_emoji(text) > max_emoji:
        out.append("too many emoji for this writer")
    if has_markup(body):
        out.append("list or markup")
    return out


def numbers_signature(text: str) -> Counter[tuple[float, str]]:
    return Counter((n.value, n.unit) for n in extract_numbers(text or ""))


def facts_frozen(
    before: str, after: str, claims: Sequence[dict[str, Any]], names: Sequence[str]
) -> list[str]:
    """HU-013: what an LLM rewrite changed that it must not."""
    out = []
    if numbers_signature(before) != numbers_signature(after):
        out.append("numbers changed")
    na = _norm(after)
    for c in claims:
        t = _norm(c.get("claim_text") or "").rstrip(".!?؟")
        if t and t not in na:
            out.append(f"claim changed: {c.get('claim_text')!r}")
    for n in names:
        if n and _norm(n) in _norm(before) and _norm(n) not in na:
            out.append(f"name dropped: {n}")
    return out


def llm_humanize(
    llm: Any,
    *,
    body: str,
    subject: str,
    claims: Sequence[dict[str, Any]],
    issues: Sequence[str],
    brief: CopyBrief,
    rules_text: str,
) -> HumanizedDraft | None:
    """LLM rewrite of the remaining issues. Returns None (keep the deterministic version) if the call fails
    or the rewrite breaks a frozen fact."""
    system = (
        "You are the humanizer pass for a one-to-one B2B message. Fix ONLY the listed issues. Do not add, "
        "remove or change any number, name, finding or claim sentence; keep every claim sentence word for "
        "word. Do not add the opt-out line. Return JSON.\n\n" + rules_text
    )
    user = json.dumps(
        {
            "issues": list(issues),
            "subject": subject,
            "body": body,
            "claims_to_keep_verbatim": [c.get("claim_text") for c in claims],
            "writer_register": brief.writes,
            "language": brief.language,
        },
        ensure_ascii=False,
        indent=1,
    )
    try:
        out = llm.complete_json(
            TASK_HUMANIZE, system=system, user=user, schema=HumanizedDraft, model_tier="fast"
        )
    except Exception:  # noqa: BLE001 - the deterministic version stands
        return None
    if facts_frozen(body, out.body, claims, brief.prospect_names() + [brief.sender_name]):
        return None
    return out
