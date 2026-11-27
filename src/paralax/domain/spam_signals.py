"""What makes a cold email look like spam to a mail filter or a reader. Pure.

Mailbox providers score the subject and body of every message. A plain, one-to-one email can still land in
spam if it shouts, sells, hides characters or fakes a thread. These are the signals that matter most for
low-volume cold email (CO-028 and the Copywriter's CW-051), and each one is something the writer can fix by
rewording, so a failed check is a rewrite, never a judgement call.

Used by the content gate (Gate 6, default rule ``content.spam_signals``, email only) and, through it, by the
Copywriter's self-check, which rewrites a draft that trips any of them before a person ever sees it.
Reason codes are ``content:spam:<signal>``.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

# Phrases spam filters and readers associate with bulk selling. Matched case-insensitively on word boundaries.
# "free zone" (UAE company licences) is not a selling phrase, so a bare "free" is not on the list.
SPAM_PHRASES: tuple[str, ...] = (
    "for free",
    "free trial",
    "free audit",
    "free consultation",
    "free of charge",
    "free gift",
    "100% free",
    "risk-free",
    "risk free",
    "no obligation",
    "no strings attached",
    "no cost to you",
    "at no cost",
    "click here",
    "click below",
    "click the link",
    "buy now",
    "order now",
    "sign up now",
    "apply now",
    "make money",
    "earn money",
    "extra income",
    "cash bonus",
    "double your",
    "triple your",
    "you have been selected",
    "you've been selected",
    "urgent",
    "act immediately",
    "once in a lifetime",
    "special promotion",
    "exclusive deal",
    "exclusive offer",
    "lowest price",
    "best price",
    "save big",
    "dear friend",
    "not spam",
    "guarantee",
    "money back",
    "no risk",
)
_PHRASE_RE = re.compile(r"(?<![\w-])(" + "|".join(re.escape(p) for p in SPAM_PHRASES) + r")(?![\w-])", re.I)

# Link shorteners hide where a link goes; filters treat them as a strong spam signal in any message.
SHORTENER_RE = re.compile(
    r"\b(?:bit\.ly|tinyurl\.com|t\.co|goo\.gl|ow\.ly|is\.gd|buff\.ly|rebrand\.ly|cutt\.ly|shorturl\.at|"
    r"rb\.gy|tiny\.cc|s\.id|lnkd\.in)/",
    re.I,
)
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.I)
# Zero-width and bidi-control characters: invisible to the reader, used to dodge filters, and often left in by
# copy-paste or model output. Filters flag them.
_HIDDEN = frozenset(
    chr(c) for c in (0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x00AD)
)
_FAKE_THREAD_RE = re.compile(r"^\s*(?:re|fw|fwd|aw|tr)\s*:", re.I)
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'’-]*")
# Short acronyms are normal business words ("UAE", "CEO", "AED", "B2B" has a digit and never matches).
_ACRONYM_MAX = 4
_MONEY_HYPE_RE = re.compile(r"\${2,}|€{2,}|£{2,}|\d+\s?%\s?(?:off|free|discount)\b", re.I)


def _is_emoji(ch: str) -> bool:
    return unicodedata.category(ch) == "So" or 0x1F000 <= ord(ch) <= 0x1FAFF


def _shouting(text: str, names: Sequence[str] = ()) -> bool:
    """A word of 5+ capital letters, or 4+ words in capitals, not counting words of the names given (a company
    or person whose record is in capitals, e.g. "AL FUTTAIM")."""
    allowed = {w.casefold() for n in names for w in _WORD_RE.findall(n or "")}
    caps = [w for w in _WORD_RE.findall(text) if len(w) >= 2 and w.isupper() and w.casefold() not in allowed]
    return any(len(w) > _ACRONYM_MAX for w in caps) or len(caps) >= 4


def email_spam_signals(
    subject: str,
    body: str,
    *,
    is_first_touch: bool,
    is_reply: bool = False,
    names: Sequence[str] = (),
) -> list[str]:
    """Reason codes (``content:spam:<signal>``) for an email's subject and body. Empty means it reads clean.
    ``names``: the company's and the person's names, whose words may be in capitals as the record has them."""
    out: list[str] = []
    subject = subject or ""
    body = body or ""
    full = f"{subject}\n{body}"

    # Hard signals, in every email including replies: they hide something from the reader.
    if SHORTENER_RE.search(full):
        out.append("content:spam:link_shortener")
    if any(ch in _HIDDEN for ch in full):
        out.append("content:spam:hidden_characters")
    if is_reply:
        # A reply in a thread the person started is scored far more leniently; style signals would only stall
        # a live conversation.
        return out

    # subject
    if subject and _shouting(subject, names):
        out.append("content:spam:subject_shouting")
    if "!" in subject:
        out.append("content:spam:subject_exclamation")
    if any(_is_emoji(ch) for ch in subject):
        out.append("content:spam:subject_emoji")
    if is_first_touch and _FAKE_THREAD_RE.match(subject):
        out.append("content:spam:subject_fake_reply")

    # body and subject together
    if _shouting(body, names):
        out.append("content:spam:shouting")
    if full.count("!") > 1 or "!!" in full or "?!" in full or "!?" in full:
        out.append("content:spam:exclamation_marks")
    phrases = sorted({m.group(1).casefold() for m in _PHRASE_RE.finditer(full)})
    out.extend(f"content:spam:phrase:{p}" for p in phrases)
    if _MONEY_HYPE_RE.search(full):
        out.append("content:spam:money_hype")
    if len(_URL_RE.findall(body)) > 1:
        out.append("content:spam:too_many_links")
    if any(_is_emoji(ch) for ch in body):
        out.append("content:spam:emoji")
    return out


EXPLAIN: dict[str, str] = {
    "content:spam:subject_shouting": "Write the subject in normal case: no words in capitals.",
    "content:spam:subject_exclamation": "No exclamation mark in the subject.",
    "content:spam:subject_emoji": "No emoji in the subject.",
    "content:spam:subject_fake_reply": "A first email must not start the subject with 'Re:' or 'Fwd:'.",
    "content:spam:shouting": "Write in normal case: no words in capitals beyond short acronyms like UAE.",
    "content:spam:exclamation_marks": "At most one exclamation mark in the whole email, never two together.",
    "content:spam:money_hype": "No '$$$' or 'x% off' style money hype.",
    "content:spam:link_shortener": "Never use a link shortener (bit.ly and the like): filters block them.",
    "content:spam:too_many_links": "Keep to one link at most in an email.",
    "content:spam:hidden_characters": "Remove invisible characters (zero-width spaces, direction marks).",
    "content:spam:emoji": "No emoji in an email.",
}


def explain(reason: str) -> str:
    if reason in EXPLAIN:
        return EXPLAIN[reason]
    if reason.startswith("content:spam:phrase:"):
        return "Spam filters flag this selling phrase: say it plainly in other words, or leave it out."
    return ""
