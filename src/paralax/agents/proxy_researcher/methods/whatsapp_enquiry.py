"""Research method ``whatsapp_enquiry``: the WhatsApp mystery shop, the DubiCars approach (owner decision M1).

One enquiry per company, sent from the DEDICATED mystery-shop number to the company's own published WhatsApp
number, as a fictional archetype customer with a frozen script. Replies on that number are routed here (never
to the Conversation Manager), classified, timed on the company's working clock and turned into ordinary Proxy
Researcher findings with the chat transcript as evidence.

Flow:
1. ``run(call)`` is registered as ``whatsapp_enquiry`` in ``method_registry`` (the Research Planner looks it
   up by name) and wraps ``start(req)``: checks, then sends the archetype's opening line and stores a
   ``ResearchEnquiry`` with the frozen snapshot (PR-010). Outcome ``started``; findings come later.
2. ``poll_account`` (called by ``chat_poll`` for a mystery-shop account) / ``route_inbound`` (WAHA webhook):
   store the company's messages on the enquiry (text only), then ``advance`` decides our next line.
3. ``tick_account``: sends queued lines when sending is allowed, closes enquiries whose observation window
   ended, and writes the findings when an enquiry stops (``finalize``).

Locked guardrails (enforced here, not configurable):
- runs only from a WhatsApp account whose roles are exactly ``["mystery_shop"]``; never a sending or a
  check-only number (``domain.mystery_shop``); the outreach paths refuse that number in turn;
- the target is company level: a verified, publicly listed WhatsApp contact point of the COMPANY (no person);
- no named person (PR-029): the scripts and every line we send are screened; the archetype is fictional;
- "are you a bot / who is this?" -> the truthful AI-assistant answer, then a human takes over (HumanTask) and
  measuring stops (PR-028);
- stop rule (PR-026): script complete, outbound limit, the company asks for a call / visit / test drive /
  booking / deposit / documents, observation window ended, bot question;
- never pay, book, negotiate or visit (PR-027); at most 3 questions and 3 outbound lines (PR-009);
- no recording (PR-031 / A4): only the text of the written replies is kept; media is a placeholder;
- no staff names in findings or evidence (PR-032): inbound text is redacted before it becomes evidence;
- nothing is sent on Saturday or Sunday (decision L3), and only in UAE weekday hours; the first enquiry also
  waits for the run's time band (PR-007).
Pacing (PR-011, defaults): one enquiry per company per campaign, a daily cap per mystery-shop number, a gap
between new enquiries, and no repeat to the same company or number within the repeat window.
"""

from __future__ import annotations

import random
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.agents.proxy_researcher import enquiry as enq
from paralax.agents.proxy_researcher.conduct import (
    names_a_person,
    outbound_conduct_flags,
    redact_names,
    screen_instruction,
    screen_script,
)
from paralax.agents.proxy_researcher.findings import (
    ResearchResult,
    evidence_item,
    make_finding,
    snapshot_json,
)
from paralax.agents.proxy_researcher.method_registry import MethodOutcome, register_method
from paralax.agents.proxy_researcher.working_hours import (
    DAYS,
    WorkingClock,
    display_minutes,
    select_clock,
    window_end,
)
from paralax.db.events import record_event
from paralax.domain.mystery_shop import is_dedicated_mystery_shop, is_mystery_shop_account

METHOD = "whatsapp_enquiry"
AGENT = "proxy_researcher"
RULE_ACCOUNT = "M1"  # owner decision M1: dedicated mystery-shop number only (locked)
RULE_WEEKEND = "L3"  # owner decision L3: nothing on Saturday or Sunday (locked)
WEEKEND = frozenset({5, 6})  # Sat, Sun: never sends, whatever the configuration says
OPEN, HANDED_OVER, CLOSED = "open", "handed_over", "closed"
CURSOR_KEY = "chat_last_seen"  # same cursor key as chat_poll (account.config[...][chat_id])

# Reply content, ported from DubiCars analysis.py (read-only reference): PRICE / FIXED / SOLD / AVAILABLE.
PRICE = re.compile(
    r"(?:aed|dhs?|dirhams?|درهم)\.?\s*\d[\d,.]*\s*k?\b|\b\d{1,3}(?:,\d{3})+\b|\b\d{2,4}\s?k\b"
    r"|\b\d{4,7}\s*(?:aed|dhs?|dirhams?|درهم)",
    re.I,
)
FIXED = re.compile(
    r"price (is )?(fixed|final|non[- ]?negotiable)|fixed price|no (negotiation|discount)|last price"
    r"|السعر (ثابت|نهائي)",
    re.I,
)
SOLD = re.compile(
    r"\b(sold|no longer available|not available|isn'?t available|booked|reserved|fully booked)\b"
    r"|تم البيع|مباع|غير متوفر",
    re.I,
)
AVAILABLE = re.compile(
    r"\bavailable\b|\bwe have\b|\bstill (?:there|here|for sale)\b|متوفر|متوفرة|موجودة", re.I
)
QUESTION = re.compile(
    r"[?؟]|^\s*(?:may i|can i|could you|would you|when|what|which|how|where|do you|are you|is it)\b",
    re.I | re.M,
)
PHONE = re.compile(r"(?<![\w,.])\+?\d[\d\s-]{8,}\d(?![\w,])")
# "who is this?" asks who we are: answered as truthfully as "are you a bot?" (PR-028)
WHO_IS_THIS = re.compile(
    r"\bwho(?:'s| is) (?:this|that|speaking|texting|messaging)\b|\bwho are you\b"
    r"|\bwho am i (?:talking|speaking)|\bmay i know who\b|\bwhat(?:'s| is) your (?:good )?name\b|\bur name\b"
    r"|مين معي|من معي|مين حضرتك|من انت",
    re.I,
)


def is_identity_question(text: str) -> bool:
    return bool(enq.BOT_QUESTION.search(text or "") or WHO_IS_THIS.search(text or ""))


STATUSES = ("started", "deferred", "skipped", "refused")


@dataclass
class EnquiryRequest:
    """What ``start`` needs (``run`` builds it from the planner's ``MethodCall``)."""

    session: Any  # sqlalchemy Session; adds + flushes only, the caller commits
    clock: Any
    campaign_company_id: str
    params: Mapping[str, Any] = field(default_factory=dict)  # archetype_id, account_id, fill, instruction
    adapters: Mapping[str, Any] = field(default_factory=dict)  # optional whatsapp_sender
    defaults: Any = None  # EffectiveDefaults for proxy_researcher; None -> loaded for the campaign
    job_id: str | None = None


@dataclass
class EnquiryStart:
    """``start``'s answer. ``status``: started | deferred (try again at ``next_at``) | skipped | refused."""

    campaign_company_id: str
    status: str
    reason: str = ""
    rule: str = ""  # the locked rule / decision behind a refusal or a weekend deferral
    refs: dict[str, Any] = field(default_factory=dict)
    next_at: datetime | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "method": METHOD,
            "status": self.status,
            "reason": self.reason,
            "rule": self.rule,
            "refs": dict(self.refs),
            "next_at": self.next_at.isoformat() if self.next_at else None,
        }


# ============================================================================================ configuration


@dataclass
class Config:
    send_days: frozenset[int]
    send_start: time
    send_end: time
    tz_name: str
    band: dict[str, Any] | None
    reply_delay: tuple[float, float]
    cap_per_day: int
    min_gap_seconds: float
    repeat_window_days: int
    per_company: int
    archetype_by_industry: dict[str, str]
    scripts: dict[str, dict[str, Any]]
    window_days: int
    max_outbound: int
    script_limits: dict[str, Any]
    classification: dict[str, Any]
    working_clocks: dict[str, Any]
    closing_en: str
    closing_ar: str
    bot_answer: str
    time_bands: dict[str, Any] = field(default_factory=dict)
    bot_answer_ar: str = ""
    first_band_name: str = ""
    after_hours_allowed: bool = False  # owner decision pending (evening enquiries): off until the owner says
    listing_paths: dict[str, list[str]] = field(default_factory=dict)
    listing_prefer: dict[str, list[str]] = field(default_factory=dict)
    require_script_approval: bool = True  # locked: the owner sees every script before it is used
    pilot_max_per_campaign: int = 5  # first real run: at most this many enquiries until the owner raises it

    def closing_for(self, language: str) -> str:
        return self.closing_ar if language == "ar" and self.closing_ar else self.closing_en

    def bot_answer_for(self, language: str) -> str:
        return self.bot_answer_ar if language == "ar" and self.bot_answer_ar else self.bot_answer

    def band_for(self, arch: Mapping[str, Any] | None) -> tuple[str, dict[str, Any] | None]:
        """(band name, band) for a script: its own ``band``, else the default first-message band."""
        name = str((arch or {}).get("band") or self.first_band_name or "")
        band = self.time_bands.get(name) if name else None
        if band is None and name == self.first_band_name:
            band = self.band
        return name, (dict(band) if band else None)


def _hm(s: str) -> time:
    h, m = str(s).split(":")
    return time(int(h), int(m))


def _day_set(raw: Any) -> frozenset[int]:
    out = set()
    for d in raw or []:
        if isinstance(d, int):
            out.add(d)
        elif str(d)[:3].title() in DAYS:
            out.add(DAYS.index(str(d)[:3].title()))
    return frozenset(out)


def load_config(defaults: Any) -> Config:
    def g(key: str, default: Any = None) -> Any:
        v = defaults.get(key) if defaults is not None else None
        return default if v is None else v

    we = dict(g("whatsapp_enquiry", {}) or {})
    hours = dict(we.get("send_hours") or {})
    bands = dict(g("run.time_bands", {}) or {})
    band_name = we.get("first_message_band")
    delay = we.get("reply_delay_seconds") or [90, 300]
    limits = dict(g("script_limits", {}) or {})
    return Config(
        send_days=_day_set(hours.get("weekdays") or ["Mon", "Tue", "Wed", "Thu", "Fri"]) - WEEKEND,
        send_start=_hm(hours.get("start") or "09:00"),
        send_end=_hm(hours.get("end") or "18:00"),
        tz_name=str(hours.get("tz") or g("display_timezone_default", "Asia/Dubai")),
        band=dict(bands.get(band_name) or {}) if band_name else None,
        reply_delay=(float(delay[0]), float(delay[-1])),
        cap_per_day=int(we.get("max_enquiries_per_number_per_day") or 10),
        min_gap_seconds=float(we.get("min_gap_seconds") or g("pacing.min_gap_seconds", 120)),
        repeat_window_days=int(we.get("repeat_window_days") or 180),
        per_company=int(we.get("per_company") or 1),
        archetype_by_industry=dict(we.get("archetype_by_industry") or {}),
        scripts=dict(we.get("scripts") or {}),
        window_days=int(g("observation.window_working_days", 5)),
        max_outbound=int(limits.get("max_outbound_messages", 3)),
        script_limits=limits,
        classification=dict(g("classification", {}) or {}),
        working_clocks=dict(g("working_clocks", {}) or {}),
        closing_en=str(g("stop_rule.closing_line_en", enq.CLOSING_LINE_EN)),
        closing_ar=str(g("stop_rule.closing_line_ar", "")),
        bot_answer=str(
            g(
                "bot_question.ai_agent_answer_en",
                "I'm an AI assistant helping a customer. A colleague will take over from here.",
            )
        ),
        time_bands=bands,
        bot_answer_ar=str(g("bot_question.ai_agent_answer_ar", "")),
        first_band_name=str(band_name or ""),
        after_hours_allowed=bool(we.get("after_hours_allowed", False)),
        listing_paths={k: list(v) for k, v in dict(we.get("listing_paths") or {}).items()},
        listing_prefer={k: list(v) for k, v in dict(we.get("listing_prefer") or {}).items()},
        require_script_approval=True,  # locked; not read from configuration
        pilot_max_per_campaign=int(we.get("pilot_max_enquiries_per_campaign") or 5),
    )


def _defaults_for(session: Session, campaign_id: str | None, given: Any) -> Any:
    if given is not None:
        return given
    from paralax.agents.defaults import effective_defaults

    return effective_defaults(session, AGENT, campaign_id=campaign_id)


# ============================================================================================ sending hours


def _tz(cfg: Config) -> Any:
    from paralax.agents.proxy_researcher.working_hours import _tz as tz_of

    return tz_of(cfg.tz_name)


AFTER_HOURS = "after_hours"  # the A4 band: evening enquiries, only once the owner allows them


def _band_window(band: Mapping[str, Any], weekday: int) -> tuple[time, time] | None:
    if weekday not in _day_set(band.get("days")):
        return None
    lo, hi = _hm(band.get("start") or "00:00"), _hm(band.get("end") or "23:59")
    return (lo, hi) if lo < hi else None


def _windows_for_day(
    cfg: Config, weekday: int, *, first: bool, band: Mapping[str, Any] | None = None, band_name: str = ""
) -> list[tuple[time, time]]:
    """Today's sending windows. UAE weekday hours, intersected with the script's time band for a first
    enquiry. An after-hours script (only when the owner allows evening enquiries) sends its first line inside
    its own evening band, and its later lines in weekday hours or that band."""
    if weekday in WEEKEND or weekday not in cfg.send_days:
        return []  # L3 (locked): nothing on Saturday or Sunday
    band = cfg.band if band is None and first and not band_name else band
    evening = band_name == AFTER_HOURS and cfg.after_hours_allowed and band is not None
    day = (cfg.send_start, cfg.send_end)
    if evening:
        bw = _band_window(band or {}, weekday)
        if first:
            return [bw] if bw else []
        return [day] + ([bw] if bw else [])
    if first and band:
        bw = _band_window(band, weekday)
        if not bw:
            return []
        lo, hi = max(day[0], bw[0]), min(day[1], bw[1])
        return [(lo, hi)] if lo < hi else []
    return [day] if day[0] < day[1] else []


def sending_allowed(
    cfg: Config,
    at: datetime,
    *,
    first: bool = False,
    band: Mapping[str, Any] | None = None,
    band_name: str = "",
) -> bool:
    local = at.astimezone(_tz(cfg))
    now_t = local.time().replace(tzinfo=None)
    wins = _windows_for_day(cfg, local.weekday(), first=first, band=band, band_name=band_name)
    return any(lo <= now_t < hi for lo, hi in wins)


def next_allowed(
    cfg: Config,
    at: datetime,
    *,
    first: bool = False,
    days: int = 14,
    band: Mapping[str, Any] | None = None,
    band_name: str = "",
) -> datetime | None:
    """The earliest instant at or after ``at`` when we may send (None if nothing within ``days``)."""
    tz = _tz(cfg)
    local = at.astimezone(tz)
    for i in range(days + 1):
        day = (local + timedelta(days=i)).replace(hour=0, minute=0, second=0, microsecond=0)
        for lo, hi in sorted(
            _windows_for_day(cfg, day.weekday(), first=first, band=band, band_name=band_name)
        ):
            start = day.replace(hour=lo.hour, minute=lo.minute)
            end = day.replace(hour=hi.hour, minute=hi.minute)
            cand = max(start, local)
            if cand < end:
                return cand.astimezone(UTC)
    return None


def _enquiry_band(e: Any, cfg: Config) -> tuple[str, dict[str, Any] | None]:
    name = str((e.snapshot or {}).get("band") or "")
    return cfg.band_for({"band": name} if name else None)


# ============================================================================================ conduct


def screen_line(text: str) -> list[str]:
    """Problems with one line we would send, as rule ids (empty = fine). Locked: PR-027 / PR-029 / PR-009."""
    rules: list[str] = []
    if names_a_person(text):
        rules.append("PR-029")
    if outbound_conduct_flags([text]):
        rules.append("PR-027")
    sc = screen_script({"questions": [text]}, {"max_questions": 99, "max_outbound_messages": 99})
    rules += [r for r in sc.rules if r not in rules]
    ins = screen_instruction(text)
    rules += [r for r in ins.rules if r not in rules and r in ("PR-029", "PR-031", "PR-030")]
    return rules


def screen_archetype(arch: Mapping[str, Any], cfg: Config) -> tuple[list[str], list[str]]:
    """(rules broken, reasons) for an archetype's frozen script (PR-005/006/009/027/029)."""
    rules: list[str] = []
    reasons: list[str] = []
    msgs = [m for m in arch.get("messages") or [] if isinstance(m, Mapping)]
    if not msgs:
        return ["PR-006"], ["the archetype has no script"]
    asks = [a for m in msgs for a in (m.get("asks") or [])]
    sc = screen_script(
        {"questions": asks, "messages": [m.get("text") for m in msgs]} | {"outbound_messages": len(msgs) + 1},
        cfg.script_limits,
    )
    for r, why in zip(sc.rules, sc.reasons, strict=False):
        rules.append(r)
        reasons.append(why)
    for m in msgs:
        for r in screen_line(fill(str(m.get("text") or ""), arch)):
            if r not in rules:
                rules.append(r)
            reasons.append(f"{r}: {m.get('text')!r}")
    story = " ".join(str(v) for v in (arch.get("story") or {}).values())
    if story and names_a_person(story):
        rules.append("PR-029")
        reasons.append("the story names a person")
    return rules, reasons


def fill(text: str, arch: Mapping[str, Any]) -> str:
    vals = {k: str(v) for k, v in (arch.get("fill") or {}).items()}
    return re.sub(r"\{(\w+)\}", lambda m: vals.get(m.group(1), m.group(0)), text)


# ============================================================================================ reply analysis


def label_message(text: str, kind: str) -> list[str]:
    """Labels for one inbound message (analysis.py style): its kind, then what it gave us."""
    base = {
        "auto_reply": "auto_reply",
        "platform_template": "auto_reply",
        "human": "human_reply",
        "bot": "bot_reply",
        "media": "media",
    }.get(kind, kind)
    out = [base]
    if kind in ("human", "bot"):
        if PRICE.search(text or "") or FIXED.search(text or ""):
            out.append("price_given")
        if SOLD.search(text or "") or AVAILABLE.search(text or ""):
            out.append("availability_answered")
        if QUESTION.search(text or ""):
            out.append("follow_up_question")
    return out


@dataclass
class Quality:
    labels: list[list[str]]
    reply_labels: list[str]
    price_given: bool
    price_in_first_reply: bool
    availability_answered: bool
    company_asked_question: bool
    questions_total: int
    questions_answered: int


def reply_quality(
    msgs: Sequence[enq.Msg], kinds: Sequence[str], asked: Sequence[str], *, until: datetime | None = None
) -> Quality:
    """What the company's replies gave us. Only messages before ``until`` (the bot-question disclosure)."""
    inbound = [m for m in msgs if m.dir != "out" and (until is None or m.at is None or m.at < until)]
    labels = [label_message(m.text, k) for m, k in zip(inbound, kinds, strict=False)]
    answered_by = [lab for lab in labels if lab[0] in ("human_reply", "bot_reply")]
    flat = {x for lab in answered_by for x in lab}
    price = "price_given" in flat
    avail = "availability_answered" in flat
    first = answered_by[0] if answered_by else []
    n_ok = 0
    for a in asked:
        if a == "price":
            n_ok += int(price)
        elif a == "availability":
            n_ok += int(avail)
        else:
            n_ok += int(bool(answered_by))
    reply_labels = sorted({lab[0] for lab in labels} | (flat - {"human_reply", "bot_reply"})) or ["no_reply"]
    return Quality(
        labels=labels,
        reply_labels=reply_labels,
        price_given=price,
        price_in_first_reply="price_given" in first,
        availability_answered=avail,
        company_asked_question="follow_up_question" in flat,
        questions_total=len(asked),
        questions_answered=min(n_ok, len(asked)),
    )


def redact_for_evidence(text: str) -> str:
    """PR-032: staff names and personal phone numbers out of anything that becomes evidence or a finding."""
    return PHONE.sub("[number]", redact_names(text or ""))


# ============================================================================================ helpers


def _aware(d: datetime | None) -> datetime | None:
    return d.replace(tzinfo=UTC) if d is not None and d.tzinfo is None else d


def _iso(d: datetime) -> str:
    return d.astimezone(UTC).isoformat()


def _event(session: Session, e: Any, type_: str, payload: dict[str, Any], clock: Any) -> None:
    record_event(
        session,
        entity_type="research_enquiry",
        entity_id=e.id,
        type=type_,
        actor_type="agent",
        actor_id=f"{AGENT}.{METHOD}",
        campaign_id=e.campaign_id,
        payload=payload,
        clock=clock,
    )


def _sender(account: Any, given: Any = None) -> Any:
    if given is not None:
        return given
    from paralax.orchestrator.chat_sends import chat_sender_for

    return chat_sender_for(account)


def _account_usable(session: Session, account: Any, now: datetime) -> str:
    """'' when the mystery-shop number may start a new chat now, else why not."""
    from paralax.db.models import AccountPool
    from paralax.domain.never_send import is_never_send
    from paralax.orchestrator.waha_events import timelock_active

    if account.status not in ("active", "warming"):
        return f"mystery-shop number is {account.status}"
    if account.subscription_status not in ("active", ""):
        return f"mystery-shop number subscription is {account.subscription_status}"
    if account.rested_until is not None and _aware(account.rested_until) > now:
        return "mystery-shop number is resting"
    if is_never_send(account.address):
        return "mystery-shop number is on the never-send-from list"
    if timelock_active(account, now):
        return "WhatsApp is limiting new chats from the mystery-shop number"
    pool = session.get(AccountPool, account.pool_id)
    if pool is not None and pool.status != "active":
        return f"mystery-shop number's pool is {pool.status}"
    if not account.provider_account_ref and account.provider != "fake":
        return "mystery-shop number has no provider session"
    if not (account.health or {}).get("foreign_snapshot_at"):
        # shared-account rule: chats already on the number are recorded as foreign at first connect; an
        # enquiry started before that snapshot would itself be swept up as foreign
        return "mystery-shop number is not connected yet (first-connect snapshot missing)"
    return ""


def _day_window(now: datetime, cfg: Config) -> tuple[datetime, datetime]:
    local = now.astimezone(_tz(cfg))
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)


def enquiries_today(session: Session, account_id: str, now: datetime, cfg: Config) -> int:
    from paralax.db.models import ResearchEnquiry

    start, end = _day_window(now, cfg)
    return int(
        session.scalar(
            select(func.count(ResearchEnquiry.id)).where(
                ResearchEnquiry.sending_account_id == account_id,
                ResearchEnquiry.sent_at >= start,
                ResearchEnquiry.sent_at < end,
            )
        )
        or 0
    )


def _cap(account: Any, cfg: Config) -> int:
    vol = int(account.current_daily_volume or 0)
    return min(cfg.cap_per_day, vol) if vol > 0 else cfg.cap_per_day


def _choose_account(
    session: Session, req: EnquiryRequest, now: datetime, cfg: Config
) -> tuple[Any, str, str]:
    """(account, status, reason): the dedicated mystery-shop number to use, or why none."""
    from paralax.db.models import SendingAccount

    want = (req.params or {}).get("account_id")
    if want:
        acc = session.get(SendingAccount, want)
        if acc is None:
            return None, "refused", f"unknown account {want}"
        if not is_dedicated_mystery_shop(acc):
            return (
                None,
                "refused",
                "whatsapp_enquiry runs only from the dedicated mystery-shop number "
                "(a WhatsApp account whose only role is mystery_shop); never a sending or check-only number",
            )
        cands = [acc]
    else:
        cands = [
            a
            for a in session.scalars(
                select(SendingAccount).where(SendingAccount.channel == "whatsapp").order_by(SendingAccount.id)
            )
            if is_dedicated_mystery_shop(a)
        ]
        if not cands:
            return None, "skipped", "no dedicated mystery-shop WhatsApp number is set up"
    why_not: list[str] = []
    for acc in cands:
        why = _account_usable(session, acc, now)
        if why:
            why_not.append(why)
            continue
        if enquiries_today(session, acc.id, now, cfg) >= _cap(acc, cfg):
            why_not.append("daily enquiry cap reached on the mystery-shop number")
            continue
        return acc, "ok", ""
    return None, "deferred", "; ".join(dict.fromkeys(why_not))


def _target(session: Session, company_id: str) -> Any:
    """The company's own published WhatsApp number: company level, verified, publicly listed."""
    from paralax.db.models import ContactPoint

    return session.scalars(
        select(ContactPoint)
        .where(
            ContactPoint.company_id == company_id,
            ContactPoint.person_id.is_(None),
            ContactPoint.channel == "whatsapp",
            ContactPoint.verification == "verified",
            ContactPoint.publicly_listed.is_(True),
            ContactPoint.erased_at.is_(None),
        )
        .order_by(ContactPoint.created_at)
    ).first()


def _clock_for(company: Any, industry: str, cfg: Config) -> WorkingClock:
    ext = dict(company.external_ids or {})
    return select_clock(
        cfg.working_clocks,
        industry=industry or "default",
        country=company.country or "AE",
        published_hours=ext.get("published_hours") or None,
        published_source=str(ext.get("published_hours_source") or ""),
    )


def _industry(session: Session, cc: Any) -> str:
    from paralax.agents.proxy_researcher.agent import industry_key
    from paralax.db.models import Industry

    ind = session.get(Industry, cc.industry_id) if cc.industry_id else None
    return industry_key(ind.name if ind else "")


# ============================================================================================ start


def start(req: EnquiryRequest) -> EnquiryStart:
    """Send one enquiry to one campaign company (registered as ``whatsapp_enquiry``)."""
    from paralax.db.models import CampaignCompany, Company, ResearchEnquiry

    s, now = req.session, req.clock.now()
    params = dict(req.params or {})
    ccid = req.campaign_company_id

    def out(status: str, reason: str, *, rule: str = "", **kw: Any) -> EnquiryStart:
        return EnquiryStart(ccid, status, reason=reason, rule=rule, **kw)

    cc = s.get(CampaignCompany, ccid)
    if cc is None:
        return out("skipped", f"unknown campaign company {ccid}")
    company = s.get_one(Company, cc.company_id)
    cfg = load_config(_defaults_for(s, cc.campaign_id, req.defaults))

    # owner / planner instruction: a locked-rule instruction is refused with the rule (PR-027..PR-031)
    if params.get("instruction"):
        sc = screen_instruction(str(params["instruction"]))
        if sc.refused:
            return out("refused", "; ".join(sc.reasons), rule=sc.rule)

    account, st, why = _choose_account(s, req, now, cfg)
    if account is None:
        nxt = next_allowed(cfg, _day_window(now, cfg)[1], first=True) if st == "deferred" else None
        return out(st, why, rule=RULE_ACCOUNT if st == "refused" else "", next_at=nxt)

    # an enquiry to a real company is live: it waits while the go-live hold or any matching kill switch is on
    from paralax.db.models import Campaign

    stopped = _stopped(s, account, s.get(Campaign, cc.campaign_id))
    if stopped:
        return out("deferred", stopped, rule="go-live", next_at=None)

    cp = _target(s, company.id)
    if cp is None:
        # an imported company (the owner's list): its numbers are checked on WhatsApp now, paced, first
        verified, why, retry_at = _verify_company_numbers(s, company, req.clock)
        if verified:
            cp = _target(s, company.id)
        elif retry_at is not None:
            return out("deferred", why, next_at=retry_at)
        elif why:
            return out("skipped", why)
    if cp is None:
        return out("skipped", "the company has no verified, publicly listed WhatsApp number")
    target = cp.value_normalized
    if is_dedicated_mystery_shop(account) and target == account.address:
        return out("refused", "target is our own number")
    from paralax.domain.suppression import is_suppressed

    if is_suppressed(s, company_id=company.id, contact_values=[("whatsapp", target)]):
        return out("skipped", "the company or its number is on the do-not-contact list")

    # pacing: one per company per campaign; no repeat to the company or number within the long window
    prior = list(
        s.scalars(
            select(ResearchEnquiry).where(
                ResearchEnquiry.method == METHOD,
                (ResearchEnquiry.company_id == company.id) | (ResearchEnquiry.target == target),
            )
        )
    )
    in_campaign = [e for e in prior if e.campaign_id == cc.campaign_id and e.company_id == company.id]
    if len(in_campaign) >= cfg.per_company:
        return out(
            "skipped",
            "already enquired at this company in this campaign",
            refs={"enquiry_id": in_campaign[0].id},
        )
    done_in_campaign = int(
        s.scalar(
            select(func.count(ResearchEnquiry.id)).where(
                ResearchEnquiry.method == METHOD, ResearchEnquiry.campaign_id == cc.campaign_id
            )
        )
        or 0
    )
    from paralax.services.campaign_options import pilot_cap

    cap = pilot_cap(s.get(Campaign, cc.campaign_id)) or cfg.pilot_max_per_campaign
    if done_in_campaign >= cap:
        return out(
            "deferred",
            f"pilot limit: {done_in_campaign} enquiries sent in this campaign; review them, then raise "
            "the cap: paralax mystery-pilot --campaign <id> --cap <n>",
            rule="PR-011",
        )
    since = now - timedelta(days=cfg.repeat_window_days)
    recent = [e for e in prior if e.sent_at is not None and _aware(e.sent_at) >= since]
    if recent:
        return out(
            "skipped",
            f"enquired at this company or number within the last {cfg.repeat_window_days} days",
            refs={"enquiry_id": recent[0].id},
        )

    # archetype + frozen script (PR-005/006/009/029)
    industry = _industry(s, cc)
    arch_id = str(
        params.get("archetype_id")
        or cfg.archetype_by_industry.get(industry)
        or cfg.archetype_by_industry.get("default")
        or ""
    )
    arch = dict(cfg.scripts.get(arch_id) or {})
    if not arch:
        return out("skipped", f"no script for archetype {arch_id or '(none)'}")
    template = dict(arch)  # the script as approved: {listing} still a slot
    given_fill = dict(params["fill"]) if isinstance(params.get("fill"), Mapping) else {}
    arch["fill"] = {k: str(v) for k, v in given_fill.items() if k != "listing"}
    rules, reasons = screen_archetype({**arch, "fill": {**arch["fill"], **_str_map(given_fill)}}, cfg)
    if rules:
        return out("refused", "; ".join(reasons), rule=rules[0])

    # the owner sees and approves every script before it is used (locked)
    from paralax.services import enquiry_scripts

    content = enquiry_scripts.script_content(arch_id, template, cfg)
    approval = enquiry_scripts.status(s, template, content)
    if approval != "approved":
        enquiry_scripts.request(s, arch_id, template, content, clock=req.clock)
        sid = enquiry_scripts.subject_id(template)
        why = (
            f"script {sid} was rejected; it is not used"
            if approval == "rejected"
            else f"script {sid} is waiting for your approval (Approvals, Enquiry scripts)"
        )
        _skip_event(s, cc, why, req.clock, archetype_id=arch_id)
        return out("skipped", why, rule="PR-006")

    # after-hours enquiries (A4) wait on the owner's decision about evening enquiries
    band_name, band = cfg.band_for(template)
    if band_name == AFTER_HOURS and not cfg.after_hours_allowed:
        why = "after-hours enquiries are off until you decide whether evening enquiries are allowed"
        _skip_event(s, cc, why, req.clock, archetype_id=arch_id)
        return out("skipped", why, rule="owner decision pending")

    # time: UAE weekday hours and the script's band; never on a weekend (L3)
    if not sending_allowed(cfg, now, first=True, band=band, band_name=band_name):
        local = now.astimezone(_tz(cfg))
        weekend = local.weekday() in WEEKEND
        return out(
            "deferred",
            "weekend: nothing is sent on Saturday or Sunday" if weekend else "outside the enquiry time band",
            rule=RULE_WEEKEND if weekend else "PR-007",
            next_at=next_allowed(cfg, now, first=True, band=band, band_name=band_name),
        )
    last = s.scalar(
        select(func.max(ResearchEnquiry.sent_at)).where(ResearchEnquiry.sending_account_id == account.id)
    )
    if last is not None and (now - _aware(last)).total_seconds() < cfg.min_gap_seconds:
        nxt = _aware(last) + timedelta(seconds=cfg.min_gap_seconds)
        return out("deferred", "too soon after the last enquiry from this number (human pace)", next_at=nxt)

    # a real, specific public listing of this company; none found -> skipped with the reason (never generic)
    msgs = [dict(m) for m in arch.get("messages") or []]
    listing = None
    if any("{listing}" in str(m.get("text") or "") for m in msgs):
        from paralax.agents.proxy_researcher import listings as lst

        listing = lst.given_listing(given_fill, now=now)
        if listing is None:
            fetcher = (req.adapters or {}).get("web_fetch")
            kind = str(arch.get("listing_kind") or "service")
            found = lst.search(
                fetcher,
                company.website or "",
                kind,
                now=now,
                paths=cfg.listing_paths.get(kind) or None,
                prefer=cfg.listing_prefer.get(kind) or [],
            )
            listing = found.listing
            if listing is None:
                why = f"no enquiry: {found.reason}"
                _skip_event(s, cc, why, req.clock, archetype_id=arch_id, pages_checked=found.pages_checked)
                return out("skipped", why, refs={"pages_checked": found.pages_checked})
        arch["fill"] = {**arch["fill"], "listing": listing.text}
    filled = [fill(str(m.get("text") or ""), arch) for m in msgs]
    if any(re.search(r"\{\w+\}", t) for t in filled):
        why = "no enquiry: a script line still has an empty slot"
        _skip_event(s, cc, why, req.clock, archetype_id=arch_id)
        return out("skipped", why)
    for t in filled:
        bad = screen_line(t)
        if bad:  # the listing text itself must not break a conduct rule (e.g. name a person)
            return out("refused", f"{bad[0]}: {t!r}", rule=bad[0])
    opening = filled[0]
    sender = _sender(account, req.adapters.get("whatsapp_sender") if req.adapters else None)
    try:
        sent = sender.start_chat(account.provider_account_ref or account.id, target, opening)
    except Exception as exc:  # noqa: BLE001 - nothing stored; the planner may try again later
        return out("deferred", f"send failed: {type(exc).__name__}", next_at=now + timedelta(minutes=30))

    language = str(arch.get("language") or "en")
    snapshot = {
        "archetype_id": arch_id,
        "type": arch.get("type"),
        "language": language,
        "band": band_name or arch.get("band"),
        "story_fields": dict(arch.get("story") or {}),
        "fill": dict(arch.get("fill") or {}),
        "listing": listing.as_dict() if listing is not None else None,
        "script_approval": (
            f"{enquiry_scripts.subject_id(template)} {enquiry_scripts.content_hash(content)[:12]}"
        ),
        "operator_first_name": None,  # PR-029: fictional archetype, no name used
        "script_id": arch.get("script_id"),
        "script_version": arch.get("version"),
        "messages": [
            {"text": t, "asks": list(m.get("asks") or [])} for t, m in zip(filled, msgs, strict=True)
        ],
        "closing_line": cfg.closing_for(language),
        "bot_answer": cfg.bot_answer_for(language),
        "industry": industry,
        "frozen_at": _iso(now),
    }
    clock = _clock_for(company, industry, cfg)
    window_minutes = cfg.window_days * clock.day_minutes
    e = ResearchEnquiry(
        method=METHOD,
        campaign_id=cc.campaign_id,
        campaign_company_id=cc.id,
        company_id=company.id,
        contact_point_id=cp.id,
        sending_account_id=account.id,
        channel="whatsapp",
        target=target,
        target_source_url=str(cp.source or "")[:1000],
        provider_chat_id=sent.chat_id or "",
        archetype_id=arch_id,
        script_id=str(arch.get("script_id") or ""),
        script_version=str(arch.get("version") or ""),
        snapshot=snapshot,
        status=OPEN,
        outbound_count=1,
        questions_asked=len(msgs[0].get("asks") or []),
        transcript=[{"dir": "out", "at_utc": _iso(now), "text": opening, "id": sent.message_id or ""}],
        pending=[],
        sent_at=now,
        window_ends_at=window_end(now, clock, window_minutes),
        extra={"script_step": 1, "clock": clock.as_dict(), "job_id": req.job_id},
    )
    s.add(e)
    s.flush()
    _event(
        s,
        e,
        "research.enquiry_sent",
        {"company_id": company.id, "archetype_id": arch_id, "script": f"{e.script_id} {e.script_version}"},
        req.clock,
    )
    return out("started", "enquiry sent from the mystery-shop number", refs={"enquiry_id": e.id})


def _stopped(session: Session, account: Any, campaign: Any = None) -> str:
    """'' when an enquiry may go to a company now, else why not (go-live hold, emergency stop, channel or
    account kill switch)."""
    from paralax.db.models import KillSwitch

    for ks in session.scalars(select(KillSwitch).where(KillSwitch.engaged.is_(True))):
        scope, ref = (ks.scope or "").lower(), ks.scope_ref or ""
        if scope == "go_live_hold":
            from paralax.services.campaign_options import option

            if campaign is not None and option(campaign, "mystery_shop_pilot"):
                continue  # the owner allowed a capped real-enquiry pilot for this campaign (testing mode)
            return "held: not live yet (switch on Go live, or the campaign's mystery-shop pilot, to start)"
        if (
            scope == "global"
            or (scope == "channel" and ref == "whatsapp")
            or (scope == "account" and ref == account.id)
            or (scope == "pool" and ref == account.pool_id)
        ):
            return f"a kill switch is on ({scope})"
    return ""


def _verify_company_numbers(session: Session, company: Any, clock: Any) -> tuple[bool, str, datetime | None]:
    """Check the company's unverified WhatsApp numbers (at most 3, in order) through the paced checker.
    Returns (a number is now verified, why not, when to retry). A number that is not marked publicly listed is
    never checked for the mystery-shop: only the owner can attest that (import --numbers-public)."""
    from paralax.adapters.impl._common import AdapterNotConfigured
    from paralax.adapters.registry import get_adapter
    from paralax.db.models import ContactPoint
    from paralax.orchestrator.whatsapp_checks import WhatsAppCheckDeferred

    rows = list(
        session.scalars(
            select(ContactPoint)
            .where(
                ContactPoint.company_id == company.id,
                ContactPoint.person_id.is_(None),
                ContactPoint.channel == "whatsapp",
                ContactPoint.verification == "unverified",
                ContactPoint.erased_at.is_(None),
            )
            .order_by(ContactPoint.created_at)
        )
    )
    if not rows:
        return False, "", None
    rows = [r for r in rows if r.publicly_listed]
    if not rows:
        return (
            False,
            "the company's numbers are not marked as published business numbers "
            "(import with --numbers-public if they are)",
            None,
        )
    try:
        checker = get_adapter("whatsapp_check", session=session, clock=clock)
    except AdapterNotConfigured as exc:
        return False, f"no WhatsApp number checker is available: {exc}", None
    now = clock.now()
    for cp in rows[:3]:
        try:
            chk = checker.check(cp.value_normalized)
        except WhatsAppCheckDeferred as exc:
            return (
                False,
                f"waiting for the number checker: {getattr(exc, 'reason', 'busy')}",
                getattr(exc, "retry_at", None) or now + timedelta(minutes=30),
            )
        except Exception as exc:  # noqa: BLE001 - a failed lookup is not a verdict
            return (
                False,
                f"number check failed ({type(exc).__name__}); will retry",
                now + timedelta(minutes=30),
            )
        if chk.live is True:
            cp.verification, cp.verified_at, cp.verifier = (
                "verified",
                now,
                str(chk.provider or "whatsapp_check"),
            )
            session.flush()
            return True, "", None
        if chk.live is False:
            cp.verification, cp.verified_at, cp.verifier = (
                "failed",
                now,
                str(chk.provider or "whatsapp_check"),
            )
    session.flush()
    return False, "none of the company's numbers is on WhatsApp", None


def _str_map(m: Mapping[str, Any]) -> dict[str, str]:
    return {str(k): str(v) for k, v in m.items()}


def _skip_event(session: Session, cc: Any, why: str, clock: Any, **payload: Any) -> None:
    """Record why no enquiry went to this company (shown on the company's timeline)."""
    record_event(
        session,
        entity_type="campaign_company",
        entity_id=cc.id,
        type="research.enquiry_skipped",
        actor_type="agent",
        actor_id=f"{AGENT}.{METHOD}",
        campaign_id=cc.campaign_id,
        payload={"reason": why, **payload},
        clock=clock,
    )


PARAM_KEYS = ("archetype_id", "account_id", "fill", "instruction")


def run(call: Any) -> MethodOutcome:
    """The ``method_registry`` runner: ``run(MethodCall) -> MethodOutcome``.

    ``started``: the enquiry went out (``detail.refs.enquiry_id``); findings are written when the chat ends
    (``finalize``), as Proxy Researcher findings with method ``whatsapp_enquiry``. Anything else is
    ``skipped`` with a note, and ``detail.status`` says which: ``deferred`` (``detail.next_at``: try again
    then; e.g. the weekend, the time band, the daily cap), ``skipped`` (nothing to do: no mystery-shop number,
    no verified company number, already enquired) or ``refused`` (``detail.rule``: a locked rule).
    Optional ``plan_entry`` keys (or ``plan_entry["params"]``): archetype_id, account_id, fill, instruction.
    """
    entry = dict(getattr(call, "plan_entry", None) or {})
    params = {k: entry[k] for k in PARAM_KEYS if k in entry}
    params.update({k: v for k, v in dict(entry.get("params") or {}).items() if k in PARAM_KEYS})
    ctx = call.ctx
    # the sender is the mystery-shop account's own (chat_sends.chat_sender_for: WAHA / fake by provider),
    # never the context's default WhatsApp adapter, which may belong to the outreach numbers
    got = start(
        EnquiryRequest(
            session=ctx.session,
            clock=ctx.clock,
            campaign_company_id=call.campaign_company_id,
            params=params,
            # only the read-only web fetcher (to find the listing); never the context's WhatsApp sender
            adapters={"web_fetch": (getattr(ctx, "adapters", None) or {}).get("web_fetch")},
            defaults=getattr(ctx, "defaults", None),
            job_id=getattr(ctx, "job_id", None),
        )
    )
    detail = got.as_dict()
    if got.status == "started":
        return MethodOutcome(status="started", notes=[got.reason], detail=detail)
    note = f"whatsapp_enquiry {got.status}: {got.reason}" + (f" ({got.rule})" if got.rule else "")
    return MethodOutcome(status="skipped", notes=[note], detail=detail)


register_method(METHOD, run)


# ============================================================================================ inbound


def find_enquiry(session: Session, account: Any, chat_id: str, attendee_phone: str | None) -> Any:
    """The open enquiry this chat belongs to (by chat id, else by the company number we wrote to)."""
    from paralax.db.models import ResearchEnquiry

    if chat_id:
        e = session.scalars(
            select(ResearchEnquiry).where(
                ResearchEnquiry.sending_account_id == account.id, ResearchEnquiry.provider_chat_id == chat_id
            )
        ).first()
        if e is not None:
            return e
    if attendee_phone:
        return session.scalars(
            select(ResearchEnquiry)
            .where(ResearchEnquiry.sending_account_id == account.id, ResearchEnquiry.target == attendee_phone)
            .order_by(ResearchEnquiry.sent_at.desc())
        ).first()
    return None


def record_messages(session: Session, e: Any, messages: Sequence[Any], *, clock: Any) -> int:
    """Append the company's messages to the enquiry (text only; deduplicated by provider message id)."""
    seen = {str(m.get("id") or "") for m in e.transcript or []} - {""}
    rows = list(e.transcript or [])
    added = 0
    for m in sorted(messages, key=lambda x: x.sent_at):
        if getattr(m, "is_from_us", False):
            continue  # our own lines are logged when we send them
        mid = str(m.message_id or "")
        if mid and mid in seen:
            continue
        text = str(m.text or "")
        row = {"dir": "in", "at_utc": _iso(m.sent_at), "text": text, "id": mid}
        if not text.strip():
            row["media"] = True  # PR-031 / A4: a voice note, photo or file is never fetched or kept
        if e.disclosed_at is not None and m.sent_at >= _aware(e.disclosed_at):
            row["after_disclosure"] = True  # PR-028: not measured
        rows.append(row)
        seen.add(mid)
        added += 1
        if e.last_inbound_at is None or m.sent_at > _aware(e.last_inbound_at):
            e.last_inbound_at = m.sent_at
    if added:
        rows.sort(key=lambda r: r["at_utc"])
        e.transcript = rows
        session.flush()
    return added


def route_inbound(
    session: Session,
    account: Any,
    chat: Any,
    messages: Sequence[Any],
    *,
    clock: Any,
    sender: Any = None,
    defaults: Any = None,
) -> dict[str, int]:
    """One chat's new messages on the mystery-shop number. Never a lead, never the Conversation Manager."""
    counts = {"stored": 0, "ignored": 0}
    if not is_mystery_shop_account(account):
        raise ValueError("route_inbound is only for the mystery-shop number")
    if getattr(chat, "is_group", False):
        counts["ignored"] = len(messages)
        return counts
    e = find_enquiry(session, account, chat.chat_id, getattr(chat, "attendee_phone", None))
    if e is None:
        counts["ignored"] = len(messages)  # a chat we did not start: nothing stored
        return counts
    if not e.provider_chat_id:
        e.provider_chat_id = chat.chat_id
    added = record_messages(session, e, messages, clock=clock)
    counts["stored"] = added
    if added:
        _event(session, e, "research.reply_received", {"messages": added}, clock)
        cfg = load_config(_defaults_for(session, e.campaign_id, defaults))
        advance(session, e, clock=clock, cfg=cfg)
        tick_enquiry(session, e, account, clock=clock, cfg=cfg, sender=sender)
    return counts


# ============================================================================================ conversation


def _msgs(e: Any, cfg: Config) -> tuple[list[enq.Msg], WorkingClock]:
    clock = _clock_for_enquiry(e, cfg)
    return enq.parse_transcript(e.transcript or [], clock.tz), clock


def _clock_for_enquiry(e: Any, cfg: Config) -> WorkingClock:
    from paralax.db.models import Company

    session = _session_of(e)
    company = session.get(Company, e.company_id) if session is not None else None
    if company is None:
        return select_clock(cfg.working_clocks, industry=e.snapshot.get("industry") or "default")
    return _clock_for(company, str(e.snapshot.get("industry") or ""), cfg)


def _session_of(obj: Any) -> Session | None:
    from sqlalchemy.orm import object_session

    return object_session(obj)


def _queue(e: Any, kind: str, text: str, due: datetime) -> None:
    e.pending = [*list(e.pending or []), {"kind": kind, "text": text, "due_at": _iso(due)}]


def _planned_outbound(e: Any) -> int:
    return int(e.outbound_count or 0) + len(e.pending or [])


def advance(session: Session, e: Any, *, clock: Any, cfg: Config) -> str:
    """Decide our next line after new inbound (PR-026/027/028). Returns what was decided."""
    if e.status != OPEN:
        return "not_open"
    now = clock.now()
    msgs, wclock = _msgs(e, cfg)
    res = enq.analyse(msgs, wclock, cfg=cfg.classification, window_days=cfg.window_days, max_outbound=99)
    rng = random.Random(f"{e.id}:{len(e.transcript or [])}")  # noqa: S311 - pacing jitter only
    delay = timedelta(seconds=rng.uniform(*cfg.reply_delay))

    first_q = next((m for m in msgs if m.dir != "out" and is_identity_question(m.text)), None)
    if first_q is not None:
        # PR-028 (locked): "are you a bot?" / "who is this?" -> answer truthfully at once, hand over to a
        # person, stop measuring (nothing after the question is measured)
        e.disclosed_at = first_q.at or now
        e.pending = []
        language = str((e.snapshot or {}).get("language") or "en")
        _queue(
            e, "bot_answer", str((e.snapshot or {}).get("bot_answer") or cfg.bot_answer_for(language)), now
        )
        e.status = HANDED_OVER
        e.stop_reason = "e_bot_question"
        _hand_over(session, e, clock=clock)
        finalize(session, e, clock=clock, cfg=cfg)
        return "handed_over"

    stop = res.stop_reason if res.stop_reason.startswith("c_") else ""
    if stop:
        _close_with_line(session, e, stop, now + delay, clock=clock, cfg=cfg)
        return stop

    if res.first_human_at is None:
        return "waiting"
    # only move on after a human reply that came after our latest line
    last_out = max((m.at for m in msgs if m.dir == "out" and m.at), default=None)
    human_after = any(
        m.dir != "out" and k == "human" and m.at and (last_out is None or m.at > last_out)
        for m, k in zip([m for m in msgs if m.dir != "out"], res.classified.kinds, strict=False)
    )
    if not human_after or e.pending:
        return "waiting"
    step = int((e.extra or {}).get("script_step") or 1)
    script = list(e.snapshot.get("messages") or [])
    if step < len(script) and _planned_outbound(e) + 2 <= cfg.max_outbound:  # leave room for the closing line
        nxt = script[step]
        if screen_line(nxt["text"]):  # pragma: no cover - screened at start; belt and braces
            _close_with_line(session, e, "a_script_complete", now + delay, clock=clock, cfg=cfg)
            return "a_script_complete"
        _queue(e, "script", nxt["text"], now + delay)
        e.questions_asked = int(e.questions_asked or 0) + len(nxt.get("asks") or [])
        e.extra = {**(e.extra or {}), "script_step": step + 1}
        session.flush()
        return "next_question"
    reason = "a_script_complete" if step >= len(script) else "b_outbound_limit"
    _close_with_line(session, e, reason, now + delay, clock=clock, cfg=cfg)
    return reason


def _close_with_line(
    session: Session, e: Any, reason: str, due: datetime, *, clock: Any, cfg: Config
) -> None:
    e.pending = [p for p in (e.pending or []) if p.get("kind") == "bot_answer"]
    if _planned_outbound(e) < cfg.max_outbound:
        _queue(e, "closing", str(e.snapshot.get("closing_line") or cfg.closing_en), due)
    e.stop_reason = reason
    e.status = CLOSED
    e.closed_at = clock.now()
    session.flush()
    finalize(session, e, clock=clock, cfg=cfg)


def _hand_over(session: Session, e: Any, *, clock: Any) -> None:
    from paralax.db.models import HumanTask

    session.add(
        HumanTask(
            kind="escalation_reply",
            campaign_id=e.campaign_id,
            reason=(
                f"Mystery-shop enquiry {e.id}: the company asked whether it is talking to a bot or a person. "
                "We answered truthfully (AI assistant). A person takes over this chat on the mystery-shop "
                "number; measuring has stopped (PR-028). Never pay, book, negotiate or visit."
            ),
            due_at=clock.now() + timedelta(hours=4),
        )
    )
    session.flush()
    _event(session, e, "research.enquiry_handed_over", {"reason": "bot_question"}, clock)
    # the company now knows an AI assistant wrote to it: flag it so the first outreach message says that
    # enquiry was ours instead of ignoring it (Copywriter CW-065; domain.mystery_shop.disclosure_for_company)
    record_event(
        session,
        entity_type="company",
        entity_id=e.company_id,
        type="research.disclosure_flagged",
        actor_type="agent",
        actor_id=f"{AGENT}.{METHOD}",
        campaign_id=e.campaign_id,
        payload={"enquiry_id": e.id, "channel": "whatsapp"},
        clock=clock,
    )


def tick_enquiry(
    session: Session, e: Any, account: Any, *, clock: Any, cfg: Config, sender: Any = None
) -> dict[str, int]:
    """Send this enquiry's due lines (only when sending is allowed), and close it when its window ended."""
    out = {"sent": 0, "held": 0, "closed": 0}
    now = clock.now()
    if e.status == OPEN and e.window_ends_at is not None and now >= _aware(e.window_ends_at):
        # PR-022 / PR-026 (d): the observation window ended; no closing line to a silent chat
        e.status, e.stop_reason, e.closed_at = CLOSED, "d_observation_window_ended", now
        e.pending = []
        finalize(session, e, clock=clock, cfg=cfg)
        out["closed"] += 1
    keep: list[dict[str, Any]] = []
    for p in list(e.pending or []):
        due = datetime.fromisoformat(p["due_at"])
        if due > now:
            keep.append(p)
            continue
        bname, band = _enquiry_band(e, cfg)
        if not sending_allowed(cfg, now, band=band, band_name=bname):
            nxt = next_allowed(cfg, now, band=band, band_name=bname)  # L3: weekend lines wait for Monday
            keep.append({**p, "due_at": _iso(nxt or now + timedelta(days=1))})
            out["held"] += 1
            continue
        if int(e.outbound_count or 0) >= cfg.max_outbound and p.get("kind") != "bot_answer":
            continue  # PR-009: never above the outbound limit
        if p.get("kind") == "script" and screen_line(p["text"]):  # pragma: no cover - screened at start
            continue
        try:
            sent = _sender(account, sender).send_in_chat(
                e.provider_chat_id, p["text"], account_id=account.provider_account_ref or account.id
            )
        except Exception:  # noqa: BLE001 - retried on the next tick
            keep.append({**p, "due_at": _iso(now + timedelta(minutes=10))})
            continue
        e.transcript = [
            *list(e.transcript or []),
            {
                "dir": "out",
                "at_utc": _iso(now),
                "text": p["text"],
                "id": sent.message_id or "",
                "kind": p["kind"],
            },
        ]
        e.outbound_count = int(e.outbound_count or 0) + 1
        out["sent"] += 1
        _event(session, e, "research.line_sent", {"kind": p["kind"]}, clock)
    e.pending = keep
    session.flush()
    return out


def tick_account(
    session: Session, account: Any, *, clock: Any, sender: Any = None, defaults: Any = None
) -> dict[str, int]:
    from paralax.db.models import ResearchEnquiry

    totals = {"sent": 0, "held": 0, "closed": 0}
    rows = list(
        session.scalars(
            select(ResearchEnquiry).where(
                ResearchEnquiry.sending_account_id == account.id,
                ResearchEnquiry.status.in_((OPEN, HANDED_OVER, CLOSED)),
            )
        )
    )
    cfgs: dict[str, Config] = {}
    for e in rows:
        if e.status != OPEN and not e.pending:
            continue
        cfg = cfgs.get(e.campaign_id) or load_config(_defaults_for(session, e.campaign_id, defaults))
        cfgs[e.campaign_id] = cfg
        for k, v in tick_enquiry(session, e, account, clock=clock, cfg=cfg, sender=sender).items():
            totals[k] += v
    return totals


def poll_account(
    session: Session, account: Any, inbox: Any, *, clock: Any, job_id: str | None = None, defaults: Any = None
) -> dict[str, int]:
    """``chat_poll`` for the mystery-shop number: foreign snapshot first, then only OUR enquiry chats are read
    and routed here (no lead, no ``process_inbound``); then due lines go out."""
    from paralax.orchestrator.chat_poll import _list_all_chats, _parse, ensure_foreign_snapshot

    totals = {"chats": 0, "ours": 0, "ignored": 0, "stored": 0, "sent": 0, "held": 0, "closed": 0}
    if not is_mystery_shop_account(account):
        raise ValueError("poll_account here is only for the mystery-shop number")
    ref = account.provider_account_ref
    if not ref:
        return totals
    snap = ensure_foreign_snapshot(session, account, inbox, clock=clock, job_id=job_id, actor_id="research")
    if snap is not None:
        totals["snapshotted"] = snap
    from paralax.db.models import ForeignThread

    sender = inbox if hasattr(inbox, "send_in_chat") else None
    cfg_ = dict(account.config or {})
    cursors: dict[str, str] = dict(cfg_.get(CURSOR_KEY) or {})
    chats = [c for c in _list_all_chats(inbox, ref) if c.channel == "whatsapp"]
    totals["chats"] = len(chats)
    for chat in chats:
        foreign = session.scalars(
            select(ForeignThread.id).where(
                ForeignThread.channel == "whatsapp", ForeignThread.provider_thread_id == chat.chat_id
            )
        ).first()
        if chat.is_group or foreign is not None:
            totals["ignored"] += 1
            continue
        e = find_enquiry(session, account, chat.chat_id, chat.attendee_phone)
        if e is None:
            totals["ignored"] += 1
            continue
        totals["ours"] += 1
        since = _parse(cursors.get(chat.chat_id))
        messages = inbox.list_messages(chat.chat_id, since=since)
        if not messages:
            continue
        got = route_inbound(session, account, chat, messages, clock=clock, sender=sender, defaults=defaults)
        totals["stored"] += got["stored"]
        latest = max([m.sent_at for m in messages] + ([since] if since is not None else []))
        cursors[chat.chat_id] = latest.isoformat()
    cfg_[CURSOR_KEY] = cursors
    account.config = cfg_
    for k, v in tick_account(session, account, clock=clock, sender=sender, defaults=defaults).items():
        totals[k] += v
    session.flush()
    return totals


# ============================================================================================ findings


def _when(d: datetime, tz: Any) -> str:
    local = d.astimezone(tz)
    return f"{local.strftime('%a')} {local.day} {local.strftime('%b')}, {local.strftime('%H:%M')} Dubai time"


def build_findings(e: Any, company: Any, cfg: Config, *, now: datetime) -> ResearchResult:
    """The enquiry's findings (method ``whatsapp_enquiry``), with the redacted transcript as evidence."""
    msgs, wclock = _msgs(e, cfg)
    until = _aware(e.disclosed_at)
    # PR-028: nothing after the "are you a bot? / who is this?" question is measured (the question itself is
    # the company's own message and counts, as in enquiry.analyse)
    measured = [m for m in msgs if until is None or (m.at is not None and m.at <= until)]
    res = enq.analyse(measured, wclock, cfg=cfg.classification, window_days=cfg.window_days, max_outbound=99)
    asked = [
        a
        for m in (e.snapshot.get("messages") or [])[: int((e.extra or {}).get("script_step") or 1)]
        for a in m.get("asks") or []
    ]
    q = reply_quality(measured, res.classified.kinds, asked)
    result = ResearchResult()
    sent = _aware(e.sent_at) or now
    redacted = [
        {**r, "text": redact_for_evidence(r.get("text") or "")} if r.get("dir") != "out" else dict(r)
        for r in (e.transcript or [])
    ]
    snap = {
        "method": METHOD,
        "enquiry_id": e.id,
        "channel": "whatsapp",
        "archetype_id": e.archetype_id,
        "script": f"{e.script_id} {e.script_version}",
        "sent_at_utc": _iso(sent),
        "stop_reason": e.stop_reason,
        "disclosed_at_utc": _iso(until) if until else None,
        "clock": wclock.as_dict(),
        "transcript": redacted,
        "message_labels": q.labels,
        "redacted": ["staff_names", "personal_phone_numbers"],
    }
    sha = result.add_snapshot(snapshot_json(snap), kind="transcript", evidence_type="transcript")
    captured = max([m.at for m in msgs if m.at] + [sent])
    ev = [
        evidence_item(
            sha,
            evidence_type="transcript",
            captured_at=captured,
            ref=f"research_enquiry:{e.id}",
            redacted=["staff_names", "personal_phone_numbers"],
        )
    ]
    when = _when(sent, wclock.tz)
    band = str(e.snapshot.get("band") or "")
    bname, bband = _enquiry_band(e, cfg)
    comparable = bool(bband is None or sending_allowed(cfg, sent, first=True, band=bband, band_name=bname))
    extra = {
        "archetype_id": e.archetype_id,
        "script": f"{e.script_id} {e.script_version}",
        "script_version": e.script_version,
        "channel": "whatsapp",
        "time_band": band,
        "clock_id": wclock.id,
        "clock_source": wclock.source,
        "clock_assumptions": wclock.assumptions,
        "clock_plain": wclock.plain,
        "sent_at_utc": _iso(sent),
        "enquiry_id": e.id,
        "stop_reason": e.stop_reason,
        "reply_handler": res.classified.handler,
        "reply_labels": q.reply_labels,
        "price_in_first_reply": q.price_in_first_reply,
        "questions_answered_all": q.questions_total > 0 and q.questions_answered == q.questions_total,
        "measuring_stopped": until is not None,
    }
    common = dict(
        company_id=e.company_id,
        campaign_company_id=e.campaign_company_id,
        method=METHOD,
        kind="measured",
        source_url=e.target_source_url or f"whatsapp:{e.target}",
        observed_at=captured,
        evidence=ev,
        n=1,
        precision="second",
        comparable=comparable,
        extra=extra,
    )
    findings: list[dict[str, Any]] = []

    def add(**kw: Any) -> None:
        findings.append(make_finding(**{**common, **kw}))

    fr = res.first_response_wall_minutes
    if fr is not None:
        add(
            metric="first_response_wall_minutes",
            value=enq.latency_value(fr, censored=False, window=0),
            value_num=fr,
            unit="minutes",
            display=display_minutes(fr, clock_word=""),
            discriminator="first_response",
            rankable=False,
            text=f"Our enquiry on {when} got its first message of any kind after "
            f"{display_minutes(fr, clock_word='')}.",
        )
    window = res.window_minutes
    if res.censored:
        disp = enq.censored_display(window, cfg.window_days)
        add(
            metric="first_human_reply_working_minutes",
            value=f">{int(round(window))}",
            value_num=window,
            unit="working_minutes",
            censored=True,
            primary=True,
            display=disp,
            text=f"Our enquiry on {when} had {disp}.",
        )
    else:
        wm, wall = res.first_human_working_minutes or 0.0, res.first_human_wall_minutes or 0.0
        disp = display_minutes(wm)
        add(
            metric="first_human_reply_working_minutes",
            value=enq.latency_value(wm, censored=False, window=window),
            value_num=wm,
            unit="working_minutes",
            primary=True,
            display=disp,
            text=f"Our enquiry on {when} got its first human reply after {disp} ({wclock.plain}).",
            extra={**extra, "wall_minutes": round(wall, 1)},
        )
        add(
            metric="first_human_reply_wall_minutes",
            value=enq.latency_value(wall, censored=False, window=window),
            value_num=wall,
            unit="minutes",
            display=display_minutes(wall, clock_word=""),
            text=f"Our enquiry on {when} got its first human reply after "
            f"{display_minutes(wall, clock_word='')} of clock time.",
        )
    add(
        metric="reply_handler",
        value=res.classified.handler,
        unit="label",
        rankable=False,
        text=f"Our enquiry on {when}: reply handler {res.classified.handler.replace('_', ' ')}.",
    )
    if q.questions_total:
        add(
            metric="questions_answered",
            value=f"{q.questions_answered} of {q.questions_total}",
            value_num=float(q.questions_answered),
            unit="count",
            rankable=False,
            text=f"Our enquiry on {when}: {q.questions_answered} of {q.questions_total} of our questions "
            "were answered.",
        )
    add(
        metric="price_given",
        value=q.price_given,
        value_num=1.0 if q.price_given else 0.0,
        unit="bool",
        rankable=False,
        text=f"Our enquiry on {when}: "
        + ("a price was given in the replies." if q.price_given else "no price was given in the replies."),
    )
    add(
        metric="company_follow_up_question",
        value=q.company_asked_question,
        value_num=1.0 if q.company_asked_question else 0.0,
        unit="bool",
        rankable=False,
        text=f"Our enquiry on {when}: "
        + (
            "the reply asked us a follow-up question."
            if q.company_asked_question
            else "the replies asked us no follow-up question."
        ),
    )
    if str(e.snapshot.get("language")) == "ar":
        handled = enq.arabic_handled([{"dir": r["dir"], "text": r["text"]} for r in e.transcript or []])
        if handled is not None:
            add(
                metric="arabic_language_handled",
                value=handled,
                value_num=1.0 if handled is True else 0.0,
                unit="bool",
                rankable=False,
                text=f"Our Arabic enquiry on {when}: "
                + ("answered in Arabic." if handled is True else "not answered in Arabic."),
            )
    result.output = {
        "agent": AGENT,
        "method": METHOD,
        "campaign_id": e.campaign_id,
        "campaign_company_id": e.campaign_company_id,
        "company_id": e.company_id,
        "findings": findings,
        "reply_handler": res.classified.handler,
        "message_kinds": res.classified.kinds,
        "message_labels": q.labels,
        "reply_labels": q.reply_labels,
        "stop_reason": e.stop_reason,
        "method_description": f"we enquired as a customer on {sent.astimezone(wclock.tz):%d %b %Y}",
    }
    return result


def finalize(session: Session, e: Any, *, clock: Any, cfg: Config) -> list[str]:
    """Write the enquiry's findings once (idempotent: ``persist`` dedupes by fingerprint)."""
    from paralax.agents.proxy_researcher.persist import persist
    from paralax.db.models import Company

    if (e.extra or {}).get("finalized_at"):
        return list(e.finding_ids or [])
    company = session.get_one(Company, e.company_id)
    result = build_findings(e, company, cfg, now=clock.now())
    stored = persist(session, result, campaign_id=e.campaign_id, clock=clock)
    e.finding_ids = list(stored["finding_ids"])
    e.extra = {
        **(e.extra or {}),
        "finalized_at": _iso(clock.now()),
        "reply_handler": result.output["reply_handler"],
    }
    session.flush()
    _event(session, e, "research.enquiry_findings", {"findings": len(e.finding_ids)}, clock)
    # the company now has its measured result: the pipeline scores it and runs the report check again
    from paralax.orchestrator.pipeline import enquiry_finished

    enquiry_finished(session, e, clock)
    return list(e.finding_ids)
