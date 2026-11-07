"""Agent 1 (Market Mapper) acceptance rule for a Direction Brief.

The brief is sent back unless it names a problem a buyer would pay to fix and a dated, numeric goal
(PROJECT_CONTEXT section 4). The problem check is a light heuristic, not a language model: a direction
must be a sentence (>= 6 words) that contains a pain word or phrase, so an industry name alone fails.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

ALLOWED_CHANNELS = ("email", "whatsapp", "linkedin")
ALLOWED_LANGUAGES = ("en", "ar")
MIN_DIRECTION_WORDS = 6

_PAIN_EN = re.compile(
    r"\b("
    r"lose|loses|losing|lost|loss|slow\w*|miss|misses|missed|missing|wait\w*|cost|costs|costing|costly|"
    r"struggl\w*|delay\w*|manual\w*|hours?|leak\w*|problems?|pain\w*|fail\w*|drop\w*|churn\w*|wast\w*|"
    r"late|lag\w*|unanswered|ignor\w*|errors?|mistakes?|expensive|overwhelm\w*|backlogs?|complain\w*|"
    r"abandon\w*|no-shows?|bottlenecks?|inefficien\w*|unable|cannot|can't|too long|too slow|too much"
    r")\b",
    re.IGNORECASE,
)
# A few Arabic pain words (substring match; Arabic has no ASCII word boundaries).
_PAIN_AR = re.compile(r"(تخسر|يخسر|خسارة|تفقد|يفقد|تأخير|تأخر|بطء|بطيء|انتظار|ينتظر|مشكلة|تكلفة|يدوي)")


@dataclass
class BriefValidation:
    ok: bool
    reasons: list[str] = field(default_factory=list)
    # Parsed values, so callers store exactly what was validated.
    goal_number: float | None = None
    goal_date: date | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "reasons": list(self.reasons)}


def parse_goal_number(raw: Any) -> float | None:
    """A finite number, or None if missing / not a number."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int | float):
        value = float(raw)
    else:
        text = str(raw).strip().replace(",", "")
        if not text:
            return None
        try:
            value = float(text)
        except ValueError:
            return None
    return value if math.isfinite(value) else None


def parse_goal_date(raw: Any) -> date | None:
    """An ISO date (YYYY-MM-DD) or a date object, or None."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    text = str(raw).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _is_blank(value: Any) -> bool:
    return value is None or not str(value).strip()


def validate_brief(
    direction: str | None,
    offer: str | None,
    geography: str | None,
    goal_number: Any,
    goal_metric: str | None,
    goal_date: Any,
    limits: dict[str, Any] | None,
    *,
    today: date | None = None,
) -> BriefValidation:
    """Return ok=True only if Agent 1 would accept the brief; otherwise every reason, human-readable."""
    today = today or datetime.now(UTC).date()
    reasons: list[str] = []

    # 1. Direction: a problem a buyer would pay to fix.
    direction_text = (direction or "").strip()
    if not direction_text:
        reasons.append(
            "Direction is missing. Name the problem the buyer would pay to fix, e.g. "
            "'Dealers lose leads because WhatsApp enquiries wait hours for a reply'."
        )
    else:
        words = direction_text.split()
        if len(words) < MIN_DIRECTION_WORDS:
            reasons.append(
                f"Direction is too short ({len(words)} words). Describe the problem in a sentence of at "
                f"least {MIN_DIRECTION_WORDS} words, not just an industry or market name."
            )
        if not (_PAIN_EN.search(direction_text) or _PAIN_AR.search(direction_text)):
            reasons.append(
                "Direction does not name a problem. Say what the buyer loses, waits for, misses or pays "
                "for today (e.g. 'lose leads', 'wait hours', 'manual follow-up')."
            )

    # 2. Offer and geography.
    if _is_blank(offer):
        reasons.append("Offer is missing. Say what we sell that fixes the problem.")
    if _is_blank(geography):
        reasons.append("Geography is missing. Say where the buyers are (e.g. 'UAE' or 'Dubai').")

    # 3. Goal: a positive number, a metric and a future date.
    number = parse_goal_number(goal_number)
    if _is_blank(goal_number):
        reasons.append("Goal number is missing. The goal must be a number, e.g. 10 meetings.")
    elif number is None:
        reasons.append(f"Goal number '{str(goal_number).strip()}' is not a number.")
    elif number <= 0:
        reasons.append("Goal number must be greater than zero.")
    if _is_blank(goal_metric):
        reasons.append("Goal metric is missing. Say what is counted, e.g. 'meetings booked'.")

    when = parse_goal_date(goal_date)
    if not isinstance(goal_date, date) and _is_blank(goal_date):
        reasons.append("Goal date is missing. The goal needs a date, e.g. 10 meetings by 15 Dec 2026.")
    elif when is None:
        reasons.append(f"Goal date '{str(goal_date).strip()}' is not a valid date (use YYYY-MM-DD).")
    elif when <= today:
        reasons.append(f"Goal date {when.isoformat()} is not in the future (today is {today.isoformat()}).")

    # 4. Limits.
    limits = limits or {}
    budget = limits.get("budget")
    if not _is_blank(budget):
        parsed_budget = parse_goal_number(budget)
        if parsed_budget is None:
            reasons.append(f"Budget '{budget}' is not a number.")
        elif parsed_budget < 0:
            reasons.append("Budget cannot be negative.")
    channels = list(limits.get("channels_allowed") or limits.get("channels") or [])
    if not channels:
        reasons.append("Choose at least one allowed channel (email, WhatsApp or LinkedIn).")
    bad_channels = [c for c in channels if c not in ALLOWED_CHANNELS]
    if bad_channels:
        reasons.append(f"Unknown channel(s): {', '.join(map(str, bad_channels))}.")
    languages = list(limits.get("languages") or [])
    bad_languages = [lang for lang in languages if lang not in ALLOWED_LANGUAGES]
    if bad_languages:
        reasons.append(f"Unsupported language(s): {', '.join(map(str, bad_languages))} (use en or ar).")

    return BriefValidation(ok=not reasons, reasons=reasons, goal_number=number, goal_date=when)
