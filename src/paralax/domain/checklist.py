"""Message content checklist (Gate 6). Pure.

Locked rules (guardrails 2/3, never overridable):
  proof before pitch; message 1 has no links and no booking ask; names correct (and no OTHER campaign
  company named: the wrong-recipient catch); unique within the company; no empty template fields.
Default rules (overridable only by an approved Gate 4 policy key):
  word limits, exactly one question at the end, no attachments/images/price in message 1, banned phrases,
  and for email the spam signals in ``domain.spam_signals`` (policy key ``content.spam_signals``).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from paralax.domain.attachments import owner_videos_only
from paralax.domain.optout import strip_opt_out
from paralax.domain.spam_signals import email_spam_signals

CHAT_CHANNELS = frozenset({"whatsapp", "linkedin", "sms"})

# ---- links ----------------------------------------------------------------------------------------
_TLDS = (
    "com|net|org|io|co|ai|app|dev|me|info|biz|ae|sa|qa|kw|om|bh|eg|jo|lb|uk|us|in|pk|de|fr|es|it|nl|ch|"
    "eu|xyz|online|site|store|shop|tech|link|ly|gl|gg|to|cc|tv|ws|page|so|sh|im|cloud|digital|agency|"
    "email|live|pro|global|world|ar|ca|au|nz|sg|hk|my|tr|ru|cn|jp|br|mx|za|ng|ke"
)
LINK_RE = re.compile(
    r"(?:https?://|ftp://|www\.)\S+"
    r"|\b(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:" + _TLDS + r")\b(?:/\S*)?"
    r"|<a\s+href|\]\(",
    re.IGNORECASE,
)

BOOKING_RE = re.compile(
    r"calendly|cal\.com|hubspot\.com/meetings|savvycal|zcal|tidycal|youcanbook"
    r"|\bbook\s+(?:a|an|some|your|the)?\s*(?:quick\s+|short\s+|\d+[\s-]*min(?:ute)?s?\s+)?"
    r"(?:call|meeting|demo|time|slot|session|chat)\b"
    r"|\bschedule\s+(?:a|an|some|your|the)?\s*(?:quick\s+|short\s+)?(?:call|meeting|demo|time|chat|session)\b"
    r"|\bbook\s+(?:a\s+)?time\b|\bpick\s+(?:a|any)\s+(?:slot|time)\b|\bgrab\s+(?:a\s+)?(?:slot|time)\b"
    r"|\bbooking\s+link\b|\bmy\s+calendar\b",
    re.IGNORECASE,
)

TEMPLATE_RE = re.compile(
    r"\{\{.*?\}\}|\{[^{}\n]{0,60}\}|<[^<>\n]{1,60}>|\[[A-Za-z_ ]{1,40}\]|%[A-Z_]{2,40}%|\$\{[^}]*\}"
    r"|\b(?:lorem ipsum|TODO|TBD|FIXME|XXX)\b"
)

PRICE_RE = re.compile(
    r"(?:\b(?:aed|dhs?|usd|eur|gbp|sar)|us\$|\$|€|£)\s?\d"
    r"|\d[\d,.]*\s?(?:k\s)?(?:aed|dhs?|dirhams?|usd|dollars?|eur|euros?|gbp|sar|riyals?)\b"
    r"|\d\s?(?:/|per\s)(?:month|mo|year|yr|seat|user)\b",
    re.IGNORECASE,
)
IMAGE_RE = re.compile(r"<img\b|!\[[^\]]*\]\(", re.IGNORECASE)

BANNED_PHRASES: tuple[str, ...] = (
    "i hope this email finds you well",
    "i hope this message finds you well",
    "game-changer",
    "game changer",
    "revolutionary",
    "guaranteed",
    "100%",
    "act now",
    "limited time",
)

SIMILARITY_MAX = 0.85
DEFAULT_MAX_WORDS = {"chat": 60, "email": 80}  # strict: a message must have FEWER words than this

_LEGAL_SUFFIXES = re.compile(
    r"\b(l\.?\s?l\.?\s?c|fz\s?-?\s?llc|fzco|fze|fzc|dmcc|ltd|limited|inc|co|company|est|establishment|"
    r"trading|group|plc|gmbh|pvt|private|holding|holdings|br|branch)\b\.?",
    re.IGNORECASE,
)
# Only the greeting word is case-insensitive; the captured name must be a Capitalised word.
_GREETING = re.compile(
    r"^\W*(?i:hi|hello|hey|dear|good\s+(?:morning|afternoon|evening)|salam|marhaba|ahlan)\b,?\s+"
    r"(?:(?i:dr|mr|mrs|ms|miss|eng|engr|prof|sheikh|sheikha|sh)\.?\s+)?"
    r"(?P<name>[A-Z][\w'-]*)(?P<after>[^\n]{0,40})"
)
# "Hi, Ali from Paralax here." / "Hello Ali at Paralax": the captured word is the SENDER introducing
# themselves, not the recipient.
_SENDER_INTRO_AFTER = re.compile(r"^(?:\s+(?:from|at)\b|,?\s+here\b)", re.IGNORECASE)
_GENERIC_GREETING_WORDS = frozenset(
    {"team", "there", "all", "everyone", "folks", "sir", "madam", "friends", "both", "again", "from", "and"}
)


@dataclass
class ContentContext:
    body: str
    channel: str
    is_first_touch: bool
    subject: str = ""
    is_reply: bool = False
    recipient_first_name: str | None = None
    company_name: str = ""
    other_company_names: Sequence[str] = ()
    cited_measured_count: int = 0
    prior_texts_same_company: Sequence[str] = ()
    attachments: Sequence[Any] = field(default_factory=list)
    # owner, 6 Dec 2026: a first message that leads with a result from OUR offer (campaign switch on, no
    # measured finding cited). It needs no measured finding and may end without a question.
    offer_led: bool = False


_ARABIC_PUNCT = str.maketrans({c: " " for c in "،؛؟«»٫٬۔"})


def norm_name(s: str) -> str:
    """Company/person name for matching: casefold, legal suffixes removed, punctuation -> space."""
    s = _LEGAL_SUFFIXES.sub(" ", (s or "").translate(_ARABIC_PUNCT))
    s = re.sub(r"[^\w؀-ۿ]+", " ", s.casefold())
    return re.sub(r"\s+", " ", s).strip()


def _norm_body(s: str) -> str:
    s = (s or "").translate(_ARABIC_PUNCT)
    return " " + re.sub(r"[^\w؀-ۿ]+", " ", (s or "").casefold()).strip() + " "


def _contains_name(body_norm: str, name: str) -> bool:
    n = norm_name(name)
    return bool(n) and f" {n} " in body_norm


def word_count(text: str) -> int:
    return len(re.findall(r"[\w؀-ۿ]+(?:['’-][\w؀-ۿ]+)*", text or ""))


def similarity(a: str, b: str) -> float:
    na = re.sub(r"\s+", " ", strip_opt_out(a).casefold()).strip()
    nb = re.sub(r"\s+", " ", strip_opt_out(b).casefold()).strip()
    if not na or not nb:
        return 0.0
    return SequenceMatcher(None, na, nb).ratio()


def locked_content_blocks(ctx: ContentContext) -> list[str]:
    out: list[str] = []
    full = f"{ctx.subject}\n{ctx.body}" if ctx.subject else ctx.body
    body = ctx.body or ""

    if not body.strip():
        return ["content:empty_body"]
    if TEMPLATE_RE.search(full):
        out.append("content:empty_template_field")

    if ctx.is_first_touch:
        if LINK_RE.search(full):
            out.append("content:link_in_first_message")
        if BOOKING_RE.search(full):
            out.append("content:booking_ask_in_first_message")
        if ctx.cited_measured_count < 1 and not ctx.offer_led:
            out.append("content:no_measured_finding")

    body_norm = _norm_body(full)
    # names
    first = (ctx.recipient_first_name or "").strip()
    # Case-blind: a list may hold "MOHAMED RAZIL" or "ziad kassem" while the note greets "Mohamed" (owner, 12 Dec)
    if first and not re.search(rf"(?<![\w]){re.escape(first)}(?![\w])", body, re.IGNORECASE):
        out.append("content:recipient_name_missing")
    g = _GREETING.match(body)
    if g and not _SENDER_INTRO_AFTER.match(g.group("after")):
        greeted = g.group("name")
        ok_words = set(norm_name(ctx.company_name).split()) | _GENERIC_GREETING_WORDS
        if first:
            if greeted.casefold() != first.casefold() and greeted.casefold() not in ok_words:
                out.append("content:wrong_recipient_name")
        elif greeted.casefold() not in ok_words:
            out.append("content:wrong_recipient_name")
    if ctx.is_first_touch and not _contains_name(body_norm, ctx.company_name):
        out.append("content:company_name_missing")
    # the wrong-recipient catch: another campaign company's name must not appear
    own = norm_name(ctx.company_name)
    scrubbed = body_norm.replace(f" {own} ", " ") if own else body_norm
    for other in ctx.other_company_names:
        n = norm_name(other)
        if len(n) >= 4 and n != own and f" {n} " in scrubbed:
            out.append("content:other_company_named")
            break

    for prior in ctx.prior_texts_same_company:
        if similarity(body, prior) >= SIMILARITY_MAX:
            out.append("content:too_similar_to_company_message")
            break
    return out


def _off(overrides: Mapping[str, Any], key: str) -> bool:
    v = overrides.get(key, True)
    return v is False or (isinstance(v, str) and v.strip().lower() in {"off", "false", "disabled", "no"})


def default_content_blocks(ctx: ContentContext, overrides: Mapping[str, Any] | None = None) -> list[str]:
    ov = overrides or {}
    out: list[str] = []
    body = strip_opt_out(ctx.body or "")
    full_low = f"{ctx.subject}\n{body}".casefold()

    kind = "chat" if ctx.channel in CHAT_CHANNELS else "email"
    key = f"content.max_words.{kind}"
    if not _off(ov, key):
        limit = ov.get(key, DEFAULT_MAX_WORDS[kind])
        if not isinstance(limit, int) or isinstance(limit, bool):
            limit = DEFAULT_MAX_WORDS[kind]
        if word_count(body) >= limit:
            out.append(f"content:too_many_words:{kind}")

    if not ctx.is_reply and not _off(ov, "content.single_question"):
        qs = [m.start() for m in re.finditer(r"[?؟]", body)]
        if len(qs) > 1 or (len(qs) == 0 and not ctx.offer_led):
            out.append("content:not_exactly_one_question")
        elif qs and word_count(body[qs[0] + 1 :]) > 8:  # allow a short sign-off after the question
            out.append("content:question_not_at_end")

    if ctx.is_first_touch:
        if (
            ctx.attachments
            and not owner_videos_only(ctx.attachments)
            and not _off(ov, "content.no_attachments_first_touch")
        ):
            out.append("content:attachment_in_first_message")
        if IMAGE_RE.search(ctx.body or "") and not _off(ov, "content.no_images_first_touch"):
            out.append("content:image_in_first_message")
        if PRICE_RE.search(f"{ctx.subject}\n{body}") and not _off(ov, "content.no_price_first_touch"):
            out.append("content:price_in_first_message")

    if not _off(ov, "content.banned_phrases"):
        for p in BANNED_PHRASES:
            if p in full_low:
                out.append(f"content:banned_phrase:{p}")

    if kind == "email" and not _off(ov, "content.spam_signals"):
        out += email_spam_signals(
            ctx.subject,
            body,  # our own opt-out line ("Reply STOP ...") is not the writer's text
            is_first_touch=ctx.is_first_touch,
            is_reply=ctx.is_reply,
            names=[ctx.company_name, ctx.recipient_first_name or ""],
        )
    return out
