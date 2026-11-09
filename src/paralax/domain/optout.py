"""Opt-out text (pure): the outbound opt-out line we must include, and inbound opt-out detection.

Outbound: "Reply STOP to opt out." (English) and "للإلغاء، أرسل STOP." (Arabic), with minor variants.
Inbound: STOP / unsubscribe / remove me / do not contact ... and Arabic equivalents. Ambiguous everyday
uses of "stop" ("we never stop working") are NOT opt-outs; a whole-message "stop", an upper-case
"STOP" token, or an explicit phrase is.
"""

from __future__ import annotations

import re

OPT_OUT_LINE_EN = "Reply STOP to opt out."
OPT_OUT_LINE_AR = "للإلغاء، أرسل STOP."

# ---- Arabic normalisation -------------------------------------------------------------------------
_AR_DIACRITICS = re.compile("[ً-ْٰـ]")  # harakat, superscript alef, tatweel
_AR_ALEF = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا"})


def normalize_arabic(text: str) -> str:
    return _AR_DIACRITICS.sub("", text or "").translate(_AR_ALEF)


# ---- outbound opt-out line ------------------------------------------------------------------------
_STOP_Q = r"[\"'“”‘’«»]?\s*stop\s*[\"'“”‘’«»]?"
OPT_OUT_EN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        rf"\breply\s+(?:with\s+)?{_STOP_Q}\s+(?:to\s+)?(?:opt[\s-]?out|unsubscribe|stop\b)[^\n]*",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\b(?:text|send|reply)\s+{_STOP_Q}\s+(?:to\s+)?(?:opt[\s-]?out|unsubscribe)[^\n]*", re.IGNORECASE
    ),
    re.compile(r"\bSTOP\s+to\s+(?:opt[\s-]?out|unsubscribe)\b[^\n]*", re.IGNORECASE),
)
# Arabic: "للإلغاء، أرسل STOP" and variants (normalised alef), STOP may be Latin or "توقف".
_AR_CANCEL = r"(?:للالغاء|لالغاء|الغاء\s+الاشتراك|لالغاء\s+الاشتراك|للالغاء\s+الاشتراك)"
_AR_SEND = r"(?:ارسل|ارسلوا|رد|ردوا|اكتب)"
OPT_OUT_AR_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(rf"{_AR_CANCEL}[\s،,:]*{_AR_SEND}?\s*[\"'«»]?\s*(?:STOP|توقف)[^\n]*", re.IGNORECASE),
    re.compile(rf"{_AR_SEND}\s*[\"'«»]?\s*(?:STOP|توقف)[\"'«»]?\s*{_AR_CANCEL}[^\n]*", re.IGNORECASE),
)


def opt_out_spans(text: str) -> list[tuple[int, int]]:
    """Character spans of opt-out lines in `text` (Arabic patterns matched on a same-length normalisation)."""
    text = text or ""
    spans: list[tuple[int, int]] = []
    for p in OPT_OUT_EN_PATTERNS:
        spans += [m.span() for m in p.finditer(text)]
    # Arabic normalisation removes diacritics, which changes length; match on a length-preserving variant
    ar = text.translate(_AR_ALEF)
    ar = _AR_DIACRITICS.sub(" ", ar)
    for p in OPT_OUT_AR_PATTERNS:
        spans += [m.span() for m in p.finditer(ar)]
    spans.sort()
    merged: list[tuple[int, int]] = []
    for s, e in spans:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(e, merged[-1][1]))
        else:
            merged.append((s, e))
    return merged


def strip_opt_out(text: str) -> str:
    """The text with opt-out lines removed (for word counts, question checks, similarity)."""
    text = text or ""
    out, pos = [], 0
    for s, e in opt_out_spans(text):
        out.append(text[pos:s])
        pos = e
    out.append(text[pos:])
    return "".join(out).strip()


def has_english_opt_out(text: str) -> bool:
    return any(p.search(text or "") for p in OPT_OUT_EN_PATTERNS)


def has_arabic_opt_out(text: str) -> bool:
    norm = normalize_arabic(text or "")
    return any(p.search(norm) for p in OPT_OUT_AR_PATTERNS)


def opt_out_lines_text(text: str) -> list[str]:
    """The full lines of `text` that contain an opt-out line."""
    lines = []
    for s, _e in opt_out_spans(text):
        start = (text or "").rfind("\n", 0, s) + 1
        end = (text or "").find("\n", s)
        lines.append((text or "")[start : end if end != -1 else None])
    return lines


_ARABIC_LETTER = re.compile("[ء-ي]")


def has_arabic_text(text: str) -> bool:
    """True if the text (outside opt-out lines) contains Arabic words."""
    return len(_ARABIC_LETTER.findall(strip_opt_out(text))) >= 2


# ---- inbound opt-out detection --------------------------------------------------------------------
_BARE_KEYWORDS_EN = {
    "stop",
    "stop all",
    "stopall",
    "unsubscribe",
    "unsub",
    "cancel",
    "end",
    "quit",
    "opt out",
    "optout",
    "remove",
    "remove me",
    "stop please",
    "please stop",
    "pls stop",
    "stop it",
}
_BARE_KEYWORDS_AR = {"توقف", "ايقاف", "اوقف", "الغاء", "الغاء الاشتراك", "stop"}

_EN_PHRASES: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bunsubscribe\b",
        r"\bremove\s+me\b",
        r"\btake\s+me\s+off\b",
        r"\bopt(?:ing)?[\s-]?(?:me\s+)?out\b",
        r"\b(?:do\s*n[o']?t|dont|do\s+not|never)\s+(?:contact|message|email|e-mail|text|call|whatsapp|write\s+to|"
        r"spam)\s+(?:me|us)\b",
        r"\b(?:do\s*n[o']?t|dont|do\s+not)\s+contact\b",
        r"\bstop\s+(?:messaging|contacting|emailing|e-mailing|texting|sending|writing|spamming|calling|"
        r"bothering|whatsapping)\b",
        r"\b(?:please|pls|kindly)\s+stop\s*(?:it|this|now|that)?\s*[.!]*\s*$",
        r"\b(?:please|pls|kindly)\s+stop\s*(?:it|this|now|that)?\s*[.!,،]+",
        r"\bleave\s+(?:me|us)\s+alone\b",
        r"\bnot\s+interested[\s,.!]*(?:please|pls|kindly)?\s*stop\b",
        r"^\s*stop\s*[.!]*\s*$",  # a line that is only "stop"
        # Gaps found on 10 Nov 2026 by the Conversation Manager test set (its CHANGELOG, open point 3):
        r"^\s*stop\s*[.!]+(?=\s|$)",  # "Stop. Who is this?": a first sentence that is only "Stop"
        r"\b(?:remove|delete|erase|take)\s+(?:my|our)\s+(?:phone\s+)?(?:number|numbers|details|data|contact|"
        r"contacts|info|information|email|e-mail|address)\b",  # "please remove my number from your list"
        r"\b(?:no|don'?t\s+send\s+(?:me|us)(?:\s+any)?)\s+more\s+messages\b",
        r"\b(?:this|that|it)(?:\s+is|'s|s)\s+(?:just\s+|pure\s+|total\s+)?spam\b",  # "This is spam."
        r"\breport(?:ed|ing)?\s+(?:you|this|your)\b",  # "reported", "I will report this number"
        r"\b(?:i|we)\s+(?:have\s+|just\s+|already\s+)?(?:reported|blocked)(?:\s+(?:you|this|your|it)\b|\s*[.!]|\s*$)",
        r"^\s*(?:reported|blocked)\s*[.!]*\s*$",
    )
)
_UPPER_STOP = re.compile(r"(?<![A-Za-z-])STOP(?![A-Za-z])")  # case-sensitive: an explicit STOP keyword

# A negation right before "توقف" describes something that did not stop ("الشغل عندنا ما توقف", "our work
# never stopped"): not a request to stop (10 Nov 2026 false positive, Conversation Manager CHANGELOG).
_AR_NOT_NEGATED = (
    r"(?<!ما )(?<!لم )(?<!لن )(?<!مب )(?<!مو )(?<!مش )(?<!ولا )(?<!ماراح )(?<!ما راح )(?<!ما ي)(?<!ما ت)"
)

_AR_PHRASES: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p)
    for p in (
        _AR_NOT_NEGATED + r"(?<![ء-ي])[وف]?(?:توقف|توقفوا|توقفي)(?![ء-ي])",
        r"(?<![ء-ي])[وف]?(?:ايقاف|اوقف|اوقفوا)(?![ء-ي])",
        r"الغاء\s+الاشتراك",
        r"لا\s+(?:تراسلني|تراسلوني|تراسلونا|تتواصل|تتواصلوا|ترسل|ترسلوا|ترسلون|تتصل|تتصلوا)",
        # 10 Nov 2026 gaps: "delete / remove my number" (Gulf: شيلوا رقمي), "I don't want messages"
        r"(?<![ء-ي])(?:احذف|احذفوا|احذفي|امسح|امسحوا|شيل|شيلوا|شيلو|شيلي)\s+(?:رقمي|رقمنا|بياناتي|ايميلي)",
        r"(?<![ء-ي])(?:ما|لا|مب|مو)\s*(?:ابي|ابغى|ابغي|اريد|بدي|نبي|نبغى)\s+(?:اي\s+)?(?:رسايل|رسائل|رساله|رسالة)",
        r"(?<![ء-ي])(?:وقفوا|بطلوا|بطل)\s+(?:الرسايل|الرسائل|ترسلون|ترسل|رسايلكم|رسائلكم)",
    )
)


def detect_inbound_opt_out(text: str) -> bool:
    """True if an inbound message is an opt-out request (English or Arabic)."""
    raw = (text or "").strip()
    if not raw:
        return False
    bare = re.sub(r"[\s.!,؟?،]+", " ", raw).strip().lower()
    if bare in _BARE_KEYWORDS_EN:
        return True
    norm_ar = normalize_arabic(raw)
    bare_ar = re.sub(r"[\s.!,؟?،]+", " ", norm_ar).strip().lower()
    if bare_ar in _BARE_KEYWORDS_AR:
        return True
    if _UPPER_STOP.search(raw):
        return True
    for line in raw.splitlines():
        if any(p.search(line) for p in _EN_PHRASES):
            return True
    return any(p.search(norm_ar) for p in _AR_PHRASES)
