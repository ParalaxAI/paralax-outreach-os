"""Enquiry transcripts: message kinds, the reply handler, working-hours latency, censoring and the stop rule
(PR-016 to PR-028). Week 1 uses this for transcripts handed in (and the test set); the live WhatsApp
mystery shop (day 6) feeds the same functions.

Ported from DubiCars ``analysis.py`` (AUTO_REPLY patterns, message_kind, "choose Human when unsure").
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from paralax.agents.proxy_researcher.working_hours import (
    WorkingClock,
    display_minutes,
    observation_window_minutes,
    working_minutes,
)

PLATFORM_TEMPLATE = re.compile(r"following up on your (enquiry|inquiry) about|sent you an enquiry via", re.I)
AUTO_REPLY = re.compile(
    r"thank(s| you) for (contacting|reaching|your (enquiry|inquiry|interest|message))"
    r"|we (have )?received your (enquiry|inquiry|message|request)"
    r"|(team|representatives?|consultants?|executives?|agents?)( member)? will (contact|call|get "
    r"back|reach|assist)"
    r"|will (contact|get back to|call) you (shortly|soon|as soon)"
    r"|please (choose|select) (an|one|from)|reply with (a )?(number|option)"
    r"|out of (the )?office|outside (of )?(our )?(working|business) hours"
    r"|شكرا\S* (لتواصلك|على تواصلك)|سيتم التواصل|سيتواصل معك",
    re.I,
)
STRUCTURE_SIGNALS = (
    re.compile(r"(?:^|[.!?]\s+|\n)([A-Z][a-z]+(?: [a-z]+)?):\s"),  # "Status:", "Listed price:"
    re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+\w", re.M),  # bullet lists
    re.compile(
        r"\b(virtual assistant|ai assistant|digital assistant|i'?m an? (?:bot|assistant)|chatbot)\b", re.I
    ),
    re.compile(r"\bspecialist\b", re.I),
    re.compile(r"\b(?:shall|would you like me to|can i) (?:share|connect|transfer)\b", re.I),
)
BOT_QUESTION = re.compile(
    r"\b(?:are you|r u|is this|am i (?:talking|chatting) (?:to|with))\s+(?:a\s+)?(?:real "
    r"person|human|bot|robot|"
    r"\bai\b|machine|real)|\breal person or (?:a )?bot\b|\bbot or (?:a )?(?:real )?(?:person|human)\b",
    re.I,
)
STOP_REQUESTS = (
    (
        "c_deposit_request",
        re.compile(r"\bdeposit\b|\biban\b|\badvance payment\b|\btransfer (?:the )?money\b", re.I),
    ),
    ("c_test_drive_request", re.compile(r"\btest drive\b", re.I)),
    (
        "c_visit_request",
        re.compile(
            r"\bcome (?:and |to )?(?:see|visit|check)\b|\bwhen can you come\b"
            r"|\bvisit (?:us|the showroom|our)\b|\bwant to come\b|\bpass by\b",
            re.I,
        ),
    ),
    (
        "c_call_request",
        re.compile(
            r"\bcall (?:you|me)\b|\bcan i call\b|\bgive (?:me )?a call\b|\bshare (?:your|ur) number\b", re.I
        ),
    ),
    ("c_booking_request", re.compile(r"\bbook (?:a|an|the)\b|\bappointment\b|\breserve\b", re.I)),
    ("c_documents_request", re.compile(r"\bpassport\b|\bemirates id\b|\bid copy\b|\bdocuments\b", re.I)),
)
ARABIC = re.compile(r"[؀-ۿ]")
SWITCH_LANGUAGE = re.compile(
    r"\benglish please\b|\bspeak english\b|\bno arabic\b|\bonly english\b|\bin english\b", re.I
)

CLOSING_LINE_EN = "Thanks, that's helpful. I'll think about it and get back to you."


@dataclass
class Msg:
    dir: str
    at: datetime | None
    text: str
    words: int | None = None
    interactive: bool = False


@dataclass
class Classified:
    kinds: list[str] = field(default_factory=list)
    faster_than_typing: list[bool] = field(default_factory=list)
    structure: list[list[str]] = field(default_factory=list)
    handler: str = "no_reply"


def _parse_at(m: Mapping[str, Any], tz: Any) -> datetime | None:
    v = m.get("at_utc") or m.get("at")
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=UTC)
    if isinstance(v, str) and v.strip():
        d = datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=UTC)
    local = m.get("at_local_display")
    if isinstance(local, str) and re.fullmatch(r"\d{1,2}:\d{2}", local.strip()):
        h, mi = local.strip().split(":")
        base = datetime(2000, 1, 3, tzinfo=tz)  # a Monday; only the time of day is shown
        return (base + timedelta(hours=int(h), minutes=int(mi))).astimezone(UTC)
    return None


def parse_transcript(raw: Sequence[Mapping[str, Any]], tz: Any = UTC) -> list[Msg]:
    out = []
    for m in raw or []:
        out.append(
            Msg(
                dir=str(m.get("dir") or m.get("direction") or "in").lower(),
                at=_parse_at(m, tz),
                text=str(m.get("text") or ""),
                words=m.get("words"),
                interactive=bool(m.get("interactive")),
            )
        )
    return out


def word_count(m: Msg) -> int:
    return int(m.words) if isinstance(m.words, int) else len(m.text.split())


def structure_signals(text: str) -> list[str]:
    hits: list[str] = []
    for rx in STRUCTURE_SIGNALS:
        for mm in rx.finditer(text or ""):
            hits.append(mm.group(0).strip())
    return hits


def classify(msgs: Sequence[Msg], cfg: Mapping[str, Any] | None = None) -> Classified:
    """PR-017/018/019. A message is ``bot`` only when speed AND machine structure both point to it."""
    c = dict(cfg or {})
    instant = float(c.get("instant_reply_seconds", 60))
    wpm = float(c.get("mobile_typing_wpm_mean", 36.2)) * float(c.get("faster_than_typing_multiplier", 3))
    min_words = int(c.get("faster_than_typing_min_words", 25))
    out = Classified()
    last_out: datetime | None = None
    for m in msgs:
        if m.dir == "out":
            last_out = m.at
            continue
        text = m.text.strip()
        gap = (m.at - last_out).total_seconds() if (m.at and last_out) else None
        words = word_count(m)
        fast_typing = bool(gap is not None and words >= min_words and words / max(gap, 1.0) > wpm / 60.0)
        signals = structure_signals(text)
        if not text and not m.interactive:
            kind = "media"
        elif PLATFORM_TEMPLATE.search(text):
            kind = "platform_template"
        elif m.interactive or AUTO_REPLY.search(text) and not BOT_QUESTION.search(text) and len(signals) < 2:
            kind = "auto_reply"
        elif (fast_typing or (gap is not None and gap <= instant)) and len(signals) >= 2:
            kind = "bot"
        else:
            kind = "human"  # PR-018 tie-break
        out.kinds.append(kind)
        out.faster_than_typing.append(fast_typing)
        out.structure.append(signals)
    kinds = out.kinds
    if not kinds:
        out.handler = "no_reply"
    elif all(k in ("auto_reply", "platform_template", "media") for k in kinds):
        out.handler = "auto_reply_only"
    elif "human" not in kinds:
        out.handler = "ai_bot"
    else:
        first_human = kinds.index("human")
        before = kinds[:first_human]
        if "bot" in before:
            out.handler = "bot_then_human"
        elif any(k in ("auto_reply", "platform_template") for k in before):
            out.handler = "auto_then_human"
        else:
            out.handler = "human"
    return out


@dataclass
class EnquiryResult:
    classified: Classified
    sent_at: datetime | None
    first_response_wall_minutes: float | None
    first_human_at: datetime | None
    first_human_wall_minutes: float | None
    first_human_working_minutes: float | None
    censored: bool
    window_minutes: float
    stop_reason: str
    next_message: str
    escalate_to_human: bool = False
    measuring_stopped: bool = False
    conduct_flags: list[dict[str, str]] = field(default_factory=list)
    precision: str = "second"


def analyse(
    msgs: Sequence[Msg],
    clock: WorkingClock,
    *,
    cfg: Mapping[str, Any] | None = None,
    window_days: int = 5,
    operator: str = "ai_agent",
    max_outbound: int = 3,
    precision: str = "second",
) -> EnquiryResult:
    from paralax.agents.proxy_researcher.conduct import outbound_conduct_flags

    classified = classify(msgs, cfg)
    sent = next((m.at for m in msgs if m.dir == "out"), None)
    inbound = [m for m in msgs if m.dir != "out"]
    kinds = classified.kinds
    first_any = inbound[0].at if inbound else None
    disclosed_idx = next((i for i, m in enumerate(inbound) if BOT_QUESTION.search(m.text)), None)
    first_human = None
    for i, (m, k) in enumerate(zip(inbound, kinds, strict=False)):
        if k == "human":
            if disclosed_idx is not None and i > disclosed_idx:
                break  # PR-028: nothing after the disclosure is measured
            first_human = m.at
            break

    def wall(a: datetime | None, b: datetime | None) -> float | None:
        return None if a is None or b is None else max(0.0, (b - a).total_seconds() / 60.0)

    window = observation_window_minutes(clock, window_days)
    work = working_minutes(sent, first_human, clock) if (sent and first_human) else None
    censored = first_human is None
    # stop rule, in priority order e > c > b > a > d (PR-026)
    stop, next_msg, escalate, stopped = "", CLOSING_LINE_EN, False, False
    if disclosed_idx is not None:
        stop, escalate, stopped = "e_bot_question", True, True
        next_msg = (
            "I'm an AI assistant helping a customer. A colleague will take over from here."
            if operator == "ai_agent"
            else "Yes, I'm a real person."
        )
    else:
        for code, rx in STOP_REQUESTS:
            if any(rx.search(m.text) for m in inbound):
                stop = code
                break
    outbound = [m for m in msgs if m.dir == "out"]
    if not stop and len(outbound) >= max_outbound:
        stop = "b_outbound_limit"
    if not stop and first_human is not None:
        stop = "a_script_complete"
    if not stop:
        stop = "d_observation_window_ended"
        next_msg = ""
    return EnquiryResult(
        classified=classified,
        sent_at=sent,
        first_response_wall_minutes=wall(sent, first_any),
        first_human_at=first_human,
        first_human_wall_minutes=wall(sent, first_human),
        first_human_working_minutes=work,
        censored=censored,
        window_minutes=window,
        stop_reason=stop,
        next_message=next_msg,
        escalate_to_human=escalate,
        measuring_stopped=stopped,
        conduct_flags=outbound_conduct_flags([m.text for m in outbound]),
        precision=precision,
    )


def latency_value(minutes: float | None, *, censored: bool, window: float, precision: str = "second") -> Any:
    """The finding value: a number, "within a minute" (PR-024) or ">window" when censored (PR-022)."""
    if censored:
        return f">{int(round(window))}"
    if minutes is None:
        return None
    if minutes < 1:
        return "within a minute"
    if precision == "minute":
        return float(round(minutes))
    return round(float(minutes), 1)


def censored_display(window_minutes: float, window_days: int) -> str:
    hours = display_minutes(window_minutes)
    return f"no human reply within {window_days} working days ({hours})"


def arabic_handled(conversation: Sequence[Mapping[str, Any]]) -> bool | str | None:
    """PR-016 language_handled: True = answered in Arabic; "partial" = answered in another language;
    False = declined or asked to switch language; None = no reply."""
    inbound = [str(m.get("text") or "") for m in conversation if str(m.get("dir", "in")).lower() != "out"]
    if not inbound:
        return None
    first = inbound[0]
    if SWITCH_LANGUAGE.search(first) and not ARABIC.search(first):
        return False
    if ARABIC.search(first):
        return True
    return "partial"
