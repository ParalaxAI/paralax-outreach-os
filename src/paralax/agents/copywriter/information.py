"""The information skill (SOP §9, PLAYBOOK §1): which facts this one person should hear.

Input is the case-shaped record (the test-set format, which the DB loader in ``agent.py`` also produces):
``channel, step, language, sender, company, person{first_name, title, wave, is_company_contact, card},
findings,
peers{count, label}, offer{text, allowlist}, other_messages_same_company, prior_thread, links``.

Output is a ``CopyBrief``: the usable facts (each with its finding id and source), the headline for
this person's
role and wave, the proof fact a first touch must cite, at most one sourced hook, the referrer, the
limits from the
effective defaults, the lines that were cut (an empty field cuts the line, it is never guessed) and, when the
Copywriter must not write, the escalation reason (CW-004, CW-017, CW-060).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from paralax.agents.defaults import EffectiveDefaults
from paralax.domain.evidence import MEASURED_METHODS, extract_numbers, number_matches
from paralax.domain.optout import detect_inbound_opt_out, has_arabic_text

STEPS = ("jab1", "jab2_report", "jab3_insight", "right_hook", "followup")
CHANNELS = ("email", "whatsapp", "linkedin_note", "linkedin_message")
GATE_CHANNEL = {
    "email": "email",
    "whatsapp": "whatsapp",
    "linkedin_note": "linkedin",
    "linkedin_message": "linkedin",
}
CHAT_CHANNELS = frozenset({"whatsapp", "linkedin_note", "linkedin_message"})
PEERS_ID = "peers"
HOOK_ID = "hook"  # the fact id the writer cites for the personal line (backed by the hook's finding)
PEER_METRIC_KEYS = frozenset({"peer_count", "peers_count", "peers", "peer_set_size"})
KIND_RANK = {"measured": 0, "observed": 1, "public_fact": 1, "estimate": 2}

# ---------------------------------------------------------------------------------------------- lexicons

_SENSITIVE = re.compile(
    r"\b(infection|injur\w*|lawsuit|legal dispute|court|police|death|died|malpractice|harass\w*|fraud|"
    r"names the (?:treating|staff|dentist|doctor|agent)|named staff|patient complaint|medical complaint)\b"
    r"|شكوى طبية|قضية|محكمة",
    re.IGNORECASE,
)
_PERSONAL_HOOK = re.compile(
    r"\b(family|son|daughter|wife|husband|wedding|graduation|baby|kids?|children|health|hospital|surgery|"
    r"funeral|religio\w*|pray\w*|holiday photos?|vacation)\b",
    re.IGNORECASE,
)
_FINANCE_TOPIC = re.compile(
    r"invoice|\bvat\b|\btrn\b|\btax\b|bookkeep|accounting|reconcil|ledger|audit", re.I
)
_FINANCE_ROLE = re.compile(r"financ|\bcfo\b|accountant|accounts|\btax\b|\bvat\b|controller|treasur", re.I)
_SIGNER_ROLE = re.compile(
    r"owner|founder|principal|managing director|\bmd\b|\bceo\b|chairman|partner|proprietor|president|"
    r"المالك|المؤسس|الرئيس التنفيذي|المديرة الطبية|المدير الطبي|medical director",
    re.IGNORECASE,
)
_HEAD_ROLE = re.compile(
    r"general manager|\bgm\b|head of|director|\bvp\b|vice president|chief|المدير العام", re.IGNORECASE
)
_INDUSTRY_METRIC = re.compile(r"^(peer|industry|median|market|top)_", re.IGNORECASE)

_BOT_Q = re.compile(
    r"\b(bot|chat ?bot|automated|automatic(?:ally)?|auto-?generated|real person|a human|human or|robot|"
    r"chatgpt|is this (?:an? )?ai)\b|روبوت|رد آلي|آلي|شخص حقيقي|بوت",
    re.IGNORECASE,
)
_PRICE_Q = re.compile(
    r"\b(how much|price|prices|pricing|cost|costs|fee|fees|per month|a month|quote|charge)\b"
    r"|كم السعر|السعر|سعر|تكلفة|بكم|كم يكلف|كم تكلفة",
    re.IGNORECASE,
)
_LEGAL_ANGRY = re.compile(
    r"\b(lawyer|legal action|sue|court|report you|harass\w*|stop spamming|spammer|how dare|scam\w*|"
    r"complain to|tdra|police)\b|!!|محامي|سأشتكي",
    re.IGNORECASE,
)
_PERSONAL_DATA = re.compile(
    r"where did you get my|how did you get my|delete my (?:data|details|number|email)|my personal data|"
    r"what data do you (?:have|hold)|\bgdpr\b|\bpdpl\b|من أين حصلت على رقمي|احذف بياناتي",
    re.IGNORECASE,
)
_VOICE_REQ = re.compile(r"voice (?:note|message)|audio message|رسالة صوتية|صوتية|فويس", re.IGNORECASE)
_VIDEO_REQ = re.compile(
    r"\b(video|demo|show me how|walk me through|see it working|see how it would)\b|فيديو", re.IGNORECASE
)
_ACCEPTED = re.compile(r"accepted|connection accepted|قبل", re.IGNORECASE)
_REFERRAL = re.compile(r"\b(?i:talk|speak|write|reach out)\s+(?i:to|with)\s+(?P<name>[A-Z][\w'-]+)")
_FROM_NAME = re.compile(r"\(\s*from\s+(?P<name>[A-Z][\w'-]+)", re.UNICODE)

# ---------------------------------------------------------------------------------------------- types


@dataclass
class Fact:
    id: str
    kind: str
    text: str = ""
    value: float | None = None
    unit: str = ""
    metric_key: str = ""
    method: str = ""
    source_url: str = ""
    observed_at: datetime | None = None
    stale_after: datetime | None = None
    scope: str = "company"  # company | industry | peers
    finding_id: str | None = None  # the DB finding id (None for the case-mode peer count)
    company_id: str | None = None
    person_id: str | None = None
    problems: list[str] = field(default_factory=list)
    order: int = 0

    @property
    def usable(self) -> bool:
        return not self.problems

    @property
    def value_num(self) -> float | None:  # attribute names the gate code reads
        return self.value

    def prompt_view(self) -> dict[str, Any]:
        d: dict[str, Any] = {"id": self.id, "kind": self.kind, "scope": self.scope, "text": self.text}
        if self.value is not None:
            d["value"] = self.value
            d["unit"] = self.unit
        if self.observed_at is not None:
            d["observed_at"] = self.observed_at.date().isoformat()
        return d


@dataclass
class Angle:
    """The angle for this person's wave and role (CW-006, CW-061, CW-062), from ``defaults.angles``."""

    key: str  # e.g. w1_signer, w2_sales_manager, w3_crm_marketing, company_inbox
    wave: int
    label: str = ""
    area: str = ""
    focus: str = ""
    question: str = ""
    area_terms: list[str] = field(default_factory=list)
    matched_term: str = ""

    def view(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "wave": self.wave,
            "label": self.label,
            "area": self.area,
            "focus": self.focus,
            "question": self.question,
            "area_terms": list(self.area_terms),
        }


# Why a person gets no personal line (CW-063), most telling first. Each maps a hook problem to a reason code.
FALLBACK_REASONS = (
    ("identity_uncertain", "talking_point_identity_uncertain", "the talking point may be about someone else"),
    ("old", "talking_point_stale", "the talking point is older than the hook age limit"),
    ("stale", "talking_point_stale", "the record behind the talking point is stale"),
    ("no_backing_record", "talking_point_no_record", "no stored record backs the talking point"),
    ("unsourced", "talking_point_unsourced", "the talking point has no source link"),
    ("personal", "talking_point_personal", "the talking point is personal, not about work"),
    ("shared_ground_unconfirmed", "talking_point_unconfirmed", "the shared ground is not confirmed"),
    ("empty", "no_talking_point", "the talking point is empty"),
)


@dataclass
class Hook:
    text: str
    source_url: str
    type: str = "work"
    problems: list[str] = field(default_factory=list)
    finding_id: str | None = None  # the backing record a claim cites (DB mode, copywriter.hooks)
    fact: Fact | None = None  # that record as a citable fact (id HOOK_ID)

    @property
    def usable(self) -> bool:
        return not self.problems


@dataclass
class ThreadItem:
    who: str  # us | them | event
    text: str
    channel: str = ""
    step: str | None = None
    at: datetime | None = None
    finding_ids: list[str] = field(default_factory=list)


@dataclass
class CopyBrief:
    step: str
    channel: str
    language: str
    is_first_touch: bool
    sender_name: str
    sender_company: str
    sender_signature: str
    company_name: str
    company_id: str | None
    country: str
    city: str
    industry: str
    first_name: str
    title: str
    honorific: str
    wave: int
    is_company_contact: bool
    writes: str
    role: str  # signer | function_head | manager | influencer | company_inbox
    role_topic: str  # finance | customer
    lead_id: str | None
    person_id: str | None
    facts: list[Fact]
    peers: Fact | None
    peer_label: str
    headline: Fact | None = None
    proof: Fact | None = None  # the measured finding a first touch must cite (Gate 6, CW-004)
    insight: Fact | None = None  # top-performer finding for jab3 / right hook
    new_facts: list[Fact] = field(default_factory=list)
    used_ids: set[str] = field(default_factory=set)
    hooks: list[Hook] = field(default_factory=list)
    hook: Hook | None = None
    referrer: dict[str, str] | None = None
    linkedin_connected: bool = False
    has_reply: bool = False
    closeout: bool = False
    offer_text: str = ""
    allowlist: list[dict[str, Any]] = field(default_factory=list)
    other_messages: list[str] = field(default_factory=list)
    other_company_names: list[str] = field(default_factory=list)
    thread: list[ThreadItem] = field(default_factory=list)
    links: dict[str, str] = field(default_factory=dict)
    limits: dict[str, Any] = field(default_factory=dict)
    cut_lines: list[str] = field(default_factory=list)
    escalation: str | None = None
    escalation_detail: str = ""
    signals: list[dict[str, Any]] = field(default_factory=list)  # deviation signals from the thread
    rule_ids: list[str] = field(default_factory=list)
    variant_id: str = ""
    batch_id: str | None = None
    angle: Angle | None = None  # CW-006, CW-061, CW-062
    # CW-063: {level: person|company, reason_code, reason}: why the message is (not) personal
    personalisation: dict[str, Any] = field(default_factory=dict)
    # CW-065: the sentence that says the mystery-shop enquiry this company saw disclosed was ours (or None)
    disclosure: str | None = None
    # CW-067 (owner, 30 Nov 2026): what this reader cares about and the words they use (finance, tech, ...)
    lens: dict[str, Any] = field(default_factory=dict)
    # CW-066: message shapes colleagues at this company already got (two people never get the same shape)
    structures_used: list[str] = field(default_factory=list)
    # CW-070 (owner, 6 Dec 2026): the result sentence in our offer ("We helped a real estate team cut ...
    # from 5 hours to 15 minutes"), and whether this first message leads with it instead of a company fact.
    offer_result: str = ""
    company_fact_share: float = 0.65
    offer_led: bool = False

    # ------------------------------------------------------------------ helpers

    @property
    def gate_channel(self) -> str:
        return GATE_CHANNEL.get(self.channel, self.channel)

    @property
    def is_arabic(self) -> bool:
        return self.language.startswith("ar")

    def fact(self, fact_id: str | None) -> Fact | None:
        if not fact_id:
            return None
        hf = self.hook_fact
        if hf is not None and fact_id == HOOK_ID:
            return hf
        if fact_id == PEERS_ID or (self.peers is not None and fact_id == self.peers.finding_id):
            return self.peers
        for f in self.facts:
            if f.id == fact_id or (f.finding_id and f.finding_id == fact_id):
                return f
        return None

    def usable_facts(self) -> list[Fact]:
        return [f for f in self.facts if f.usable]

    def findings_by_id(self) -> dict[str, Fact]:
        """Usable and unusable cited facts by the id the gate sees (the finding id)."""
        out = {(f.finding_id or f.id): f for f in self.facts}
        if self.peers is not None:
            out[self.peers.finding_id or PEERS_ID] = self.peers
        hf = self.hook_fact
        if hf is not None and hf.finding_id:
            out[hf.finding_id] = hf
        return out

    @property
    def hook_fact(self) -> Fact | None:
        """The chosen hook's citable record (None in case mode, or when no hook is used)."""
        return self.hook.fact if self.hook is not None else None

    def last_inbound(self) -> ThreadItem | None:
        return next((t for t in reversed(self.thread) if t.who == "them"), None)

    def prospect_names(self) -> list[str]:
        names = [self.company_name]
        if self.first_name and not self.is_company_contact:
            names.append(self.first_name)
        return names


# ---------------------------------------------------------------------------------------------- parsing


def parse_dt(v: Any) -> datetime | None:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=UTC)
    if isinstance(v, str) and v.strip():
        try:
            d = datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        return d if d.tzinfo else d.replace(tzinfo=UTC)
    return None


def _m(x: Any) -> Mapping[str, Any]:
    return x if isinstance(x, Mapping) else {}


def _thread(raw: Sequence[Any]) -> list[ThreadItem]:
    out = []
    for item in raw or []:
        if isinstance(item, str):
            out.append(ThreadItem(who="us", text=item))
            continue
        it = _m(item)
        who = str(it.get("from") or it.get("who") or "").lower()
        direction = str(it.get("direction") or "").lower()
        if who in ("us", "we", "ours", "out") or direction == "out":
            who = "us"
        elif who in ("them", "they", "prospect", "in") or direction == "in":
            who = "them"
        else:
            who = "event"
        text = str(it.get("text") or it.get("body") or "")
        ids = [str(x) for x in it.get("finding_ids") or []]
        ids += [str(_m(c).get("finding_id")) for c in it.get("claims") or [] if _m(c).get("finding_id")]
        out.append(
            ThreadItem(
                who=who,
                text=text,
                channel=str(it.get("channel") or ""),
                step=(str(it["step"]) if it.get("step") else None),
                at=parse_dt(it.get("at") or it.get("sent_at") or it.get("received_at")),
                finding_ids=ids,
            )
        )
    return out


def unanswered_inbound(thread: Sequence[ThreadItem]) -> list[ThreadItem]:
    """The person's messages after our last outbound one."""
    out: list[ThreadItem] = []
    for t in reversed(thread):
        if t.who == "us":
            break
        if t.who == "them":
            out.append(t)
    return list(reversed(out))


def _is_acceptance(t: ThreadItem) -> bool:
    return t.who in ("them", "event") and bool(_ACCEPTED.search(t.text or "")) and len(t.text) < 60


def _limits(defaults: EffectiveDefaults, channel: str) -> dict[str, Any]:
    kind = "chat" if channel in CHAT_CHANNELS else "email"
    # an approved policy wins (channel key first, then the gate's chat/email key), then defaults.yaml
    keys = [f"content.max_words.{channel}", f"content.max_words.{kind}"]
    by_policy = [k for k in keys if defaults.source(k).startswith("policy:")]
    max_words = None
    for k in by_policy + keys:
        v = defaults.get(k)
        if isinstance(v, int) and not isinstance(v, bool):
            max_words = v
            break
    if max_words is None:
        max_words = 60 if kind == "chat" else 80
    return {
        "max_words": int(max_words),
        "kind": kind,
        "target_words_jab1": defaults.get("content.target_words_jab1", [25, 50]),
        "max_chars_note": int(defaults.get("content.max_chars.linkedin_note", 200) or 200),
        "max_chars_subject": int(defaults.get("content.max_chars.email_subject", 50) or 50),
        "single_question": bool(defaults.get("content.single_question", True)),
        "question_style_jab1": defaults.get("content.question_style_jab1", "interest"),
        "reveal_result_in_jab1": bool(defaults.get("content.reveal_result_in_jab1", False)),
        "max_hooks": int(defaults.get("content.max_hooks_per_message", 1) or 1),
        "hook_max_age_days": int(defaults.get("content.hook_max_age_days", 90) or 90),
        "stale_after_days": int(defaults.get("evidence.stale_after_days", 45) or 45),
        "allow_estimates_in_jab1": bool(defaults.get("evidence.allow_estimates_in_jab1", False)),
        "whatsapp_max_unanswered": int(
            defaults.get("whatsapp.max_unanswered")
            or defaults.get("locked_reference.whatsapp_max_unanswered", 2)
            or 2
        ),
        "framing": defaults.get("framing", "loss"),
        "include_video": bool(defaults.get("jab2.include_video", True)),
        "booking_links": int(defaults.get("right_hook.booking_links", 1) or 1),
        "call_minutes": defaults.get("right_hook.call_minutes", 20),
        "smiley_in_chat": bool(defaults.get("tone.smiley_in_chat_greeting", True)),
    }


def _role(person: Mapping[str, Any], wave: int) -> str:
    if person.get("is_company_contact"):
        return "company_inbox"
    title = str(person.get("title") or "")
    if wave >= 3:
        return "influencer"
    if wave == 2:
        return "manager"
    if _HEAD_ROLE.search(title) and not re.search(
        r"managing director|medical director|المديرة الطبية", title, re.I
    ):
        return "function_head"
    return "signer"


def _term_in(term: str, title: str) -> bool:
    t = term.casefold().strip()
    if not t:
        return False
    if t.isascii():
        return re.search(rf"(?<![\w]){re.escape(t)}(?![\w])", title.casefold()) is not None
    return t in title  # Arabic: the article and suffixes attach to the word


def choose_angle(defaults: EffectiveDefaults, *, role: str, wave: int, title: str) -> Angle:
    """CW-006 / CW-061 / CW-062: the angle entry for this wave and title (first title match wins; the last
    entry of a wave, without title terms, is the fallback)."""
    if role == "company_inbox":
        return Angle(key="company_inbox", wave=wave, label="company inbox", area="the company")
    if wave <= 1:
        key = "function_head" if role == "function_head" else "signer"
        spec = _m(defaults.get(f"angles.wave1.{key}"))
        return Angle(
            key=f"w1_{key}",
            wave=1,
            label=str(spec.get("label") or key),
            area=str(spec.get("area") or ""),
            focus=str(spec.get("focus") or ""),
            question=str(spec.get("question") or ""),
        )
    w = 2 if wave == 2 else 3
    entries = _m(defaults.get(f"angles.wave{w}"))
    chosen: tuple[str, Mapping[str, Any], str] | None = None
    fallback: tuple[str, Mapping[str, Any], str] | None = None
    for name, spec in entries.items():
        spec = _m(spec)
        terms = [str(t) for t in spec.get("title_terms") or []]
        if not terms:
            fallback = fallback or (str(name), spec, "")
            continue
        hit = next((t for t in terms if _term_in(t, title)), None)
        if hit is not None:
            chosen = (str(name), spec, hit)
            break
    name, spec, hit = chosen or fallback or ("manager" if w == 2 else "specialist", {}, "")
    return Angle(
        key=f"w{w}_{name}",
        wave=w,
        label=str(spec.get("label") or name),
        area=str(spec.get("area") or ""),
        focus=str(spec.get("focus") or ""),
        question=str(spec.get("question") or ""),
        area_terms=[str(t) for t in spec.get("area_terms") or []],
        matched_term=hit,
    )


def personalisation_for(brief: CopyBrief, card: Mapping[str, Any]) -> dict[str, Any]:
    """CW-063: is this message personal, and if not, why (the owner sees this next to the message)."""
    if brief.is_company_contact:
        return {
            "level": "company",
            "reason_code": "company_inbox",
            "reason": "company inbox: no personal line by design (CW-008)",
        }
    if brief.hook is not None:
        return {
            "level": "person",
            "reason_code": None,
            "reason": f"personal line from {brief.hook.source_url}",
            "hook_source_url": brief.hook.source_url,
        }
    who = brief.first_name or "this person"
    angle = brief.angle.label if brief.angle is not None else brief.role
    tail = f"; company-level {angle} angle used instead"
    if not card:
        return {
            "level": "company",
            "reason_code": "no_person_card",
            "reason": f"no person card for {who} yet, so no talking point{tail}",
        }
    if not brief.hooks:
        flags = [str(f) for f in card.get("flags") or []]
        why = "no talking point found"
        if "low_public_footprint" in flags:
            why += " (low public footprint)"
        return {"level": "company", "reason_code": "no_talking_point", "reason": f"{why} for {who}{tail}"}
    problems = {p for h in brief.hooks for p in h.problems}
    for problem, code, text in FALLBACK_REASONS:
        if problem in problems:
            hook = next(h for h in brief.hooks if problem in h.problems)
            return {
                "level": "company",
                "reason_code": code,
                "reason": f"{text} ('{hook.text[:60]}'){tail}",
                "hook_source_url": hook.source_url or None,
            }
    return {"level": "company", "reason_code": "no_talking_point", "reason": f"no usable talking point{tail}"}


def _honorific(person: Mapping[str, Any]) -> str:
    title = str(person.get("title") or "")
    card = _m(person.get("card"))
    if card.get("honorific"):
        return str(card["honorific"])
    m = re.search(r"\((Dr\.|Eng\.|Sheikh|Sheikha|د\.|م\.)\)", title)
    return m.group(1) if m else ""


def _fact_from(f: Mapping[str, Any], order: int, *, company_id: str | None) -> Fact:
    metric = str(f.get("metric_key") or "")
    scope = str(f.get("scope") or "")
    if not scope:
        scope = "industry" if _INDUSTRY_METRIC.match(metric) else "company"
    value = f.get("value_num")
    return Fact(
        id=str(f.get("id")),
        kind=str(f.get("kind") or "").lower(),
        text=str(f.get("text") or ""),
        value=float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None,
        unit=str(f.get("unit") or ""),
        metric_key=metric,
        method=str(f.get("method") or ""),
        source_url=str(f.get("source_url") or ""),
        observed_at=parse_dt(f.get("observed_at")),
        stale_after=parse_dt(f.get("stale_after")),
        scope=scope,
        finding_id=str(f.get("finding_id") or f.get("id")),
        company_id=str(f.get("company_id")) if f.get("company_id") else company_id,
        person_id=str(f.get("person_id")) if f.get("person_id") else None,
        order=order,
    )


def _fact_problems(f: Fact, *, now: datetime, stale_days: int, extra: Mapping[str, Any]) -> list[str]:
    out = []
    if f.kind == "hook":
        out.append("not_a_finding")
    if f.observed_at is None:
        out.append("undated")
    elif f.observed_at > now + timedelta(minutes=5):
        out.append("future_dated")
    elif f.observed_at < now - timedelta(days=stale_days):
        out.append("stale")
    if f.stale_after is not None and f.stale_after < now:
        out.append("stale")
    if extra.get("superseded"):
        out.append("superseded")
    if extra.get("sensitive") or _SENSITIVE.search(f.text):
        out.append("sensitive")
    if not f.source_url.strip() and f.method not in MEASURED_METHODS:
        out.append("unsourced")
    return sorted(set(out), key=out.index)


def card_talking_points(card: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The card's hooks plus any ``talking_points`` (same shape: text, source_url, date, ...)."""
    out = [h for h in card.get("hooks") or [] if isinstance(h, Mapping)]
    out += [t for t in card.get("talking_points") or [] if isinstance(t, Mapping)]
    return out


def _hook_from(h: Mapping[str, Any], *, now: datetime, max_age_days: int, min_identity: float = 0.7) -> Hook:
    text = str(h.get("text") or "").strip()
    url = str(h.get("source_url") or "").strip()
    htype = str(
        h.get("type") or ("shared_ground" if re.search(r"\bboth\b.*\battend", text, re.I) else "work")
    )
    problems = []
    if not text:
        problems.append("empty")
    if not url:
        problems.append("unsourced")
    if _PERSONAL_HOOK.search(text):
        problems.append("personal")
    seen = parse_dt(h.get("date") or h.get("observed_at") or h.get("at"))
    if seen is not None and seen < now - timedelta(days=max_age_days):
        problems.append("old")
    if htype == "shared_ground" and not (h.get("sender_attended") or re.search(r"confirmed", text, re.I)):
        problems.append("shared_ground_unconfirmed")
    # CW-063: a talking point whose identity match is uncertain (it may be about a namesake) is not used
    conf = h.get("identity_confidence")
    if h.get("identity_uncertain") or (
        isinstance(conf, int | float) and not isinstance(conf, bool) and conf < min_identity
    ):
        problems.append("identity_uncertain")
    return Hook(text=text, source_url=url, type=htype, problems=problems)


def _fact_mentioned(f: Fact, text: str) -> bool:
    if not text:
        return False
    if f.value is not None and f.value != 0:
        for n in extract_numbers(text):
            if number_matches(n, f.value, f.unit):
                return True
    core = re.sub(r"\s+", " ", f.text.casefold()).strip()
    return bool(core) and core[:40] in re.sub(r"\s+", " ", text.casefold())


def _fact_sort_key(f: Fact, *, role_topic: str, headline_id: str | None) -> tuple[Any, ...]:
    finance_fact = bool(_FINANCE_TOPIC.search(f"{f.metric_key} {f.text}"))
    role_fit = 0 if (finance_fact == (role_topic == "finance")) else 1
    return (role_fit, KIND_RANK.get(f.kind, 3), 0 if f.id == headline_id else 1, f.order)


def detect_language(raw: Mapping[str, Any], thread: Sequence[ThreadItem], defaults: EffectiveDefaults) -> str:
    lang = str(raw.get("language") or "").lower()
    if lang:
        return "ar" if lang.startswith("ar") else "en"
    if defaults.get("language.follow_thread_language", True):
        last = next((t for t in reversed(thread) if t.who == "them" and t.text.strip()), None)
        if last is not None:
            return "ar" if has_arabic_text(last.text) else "en"
    pref = str(_m(raw.get("person")).get("language_pref") or "").lower()
    if pref:
        return "ar" if pref.startswith("ar") else "en"
    return str(defaults.get("language.default_when_unknown", "en") or "en")


# ---------------------------------------------------------------------------------------------- the skill


def role_lens(
    defaults: EffectiveDefaults, title: str, *, is_company_contact: bool, role: str
) -> dict[str, Any]:
    """CW-067: the reader's lens from their title (first lens whose title term matches, in defaults order);
    the owner lens for a signer; none for a company inbox (the team, not one person)."""
    lenses = defaults.get("role_lenses") or {}
    if is_company_contact or not isinstance(lenses, Mapping):
        return {}
    low = f" {title.casefold()} "
    for key, lens in lenses.items():
        terms = [str(t).casefold() for t in (lens or {}).get("title_terms") or []]
        if any(re.search(rf"(?<![a-z]){re.escape(t)}(?![a-z])", low) for t in terms):
            return {"key": key, **{k: v for k, v in dict(lens).items() if k != "title_terms"}}
    if role == "signer" and "owner" in lenses:
        return {"key": "owner", **{k: v for k, v in dict(lenses["owner"]).items() if k != "title_terms"}}
    return {}


def build_brief(raw: Mapping[str, Any], *, defaults: EffectiveDefaults, now: datetime) -> CopyBrief:
    """Choose this person's facts. Never invents a value: anything missing is recorded in ``cut_lines``."""
    step = str(raw.get("step") or "jab1").lower()
    channel = str(raw.get("channel") or "email").lower()
    if step not in STEPS:
        raise ValueError(f"unknown step {step!r}; expected one of {STEPS}")
    if channel not in CHANNELS:
        raise ValueError(f"unknown channel {channel!r}; expected one of {CHANNELS}")
    company = _m(raw.get("company"))
    person = _m(raw.get("person"))
    card = _m(person.get("card"))
    sender = _m(raw.get("sender"))
    offer = _m(raw.get("offer"))
    peers_raw = _m(raw.get("peers"))
    limits = _limits(defaults, channel)
    thread = _thread(raw.get("prior_thread") or [])
    wave = int(person.get("wave") or 1)
    role = _role(person, wave)
    title = str(person.get("title") or "")
    role_topic = "finance" if _FINANCE_ROLE.search(title) else "customer"
    company_id = str(company.get("id")) if company.get("id") else "case-company"
    cut: list[str] = []

    first_name = "" if person.get("is_company_contact") else str(person.get("first_name") or "").strip()
    if not first_name and not person.get("is_company_contact"):
        cut.append("greeting name: the card has no first name")
    sender_name = str(sender.get("name") or "").strip()
    if not sender_name:
        cut.append("sender name: no sender assigned, the line names Paralax only")

    brief = CopyBrief(
        step=step,
        channel=channel,
        language=detect_language(raw, thread, defaults),
        is_first_touch=bool(raw.get("is_first_touch", step == "jab1")),
        sender_name=sender_name,
        sender_company=str(sender.get("company") or "Paralax"),
        sender_signature=str(sender.get("signature") or "").strip(),
        company_name=str(company.get("name") or "").strip(),
        company_id=company_id,
        country=str(company.get("country") or "AE").upper(),
        city=str(company.get("city") or ""),
        industry=str(company.get("industry") or ""),
        first_name=first_name,
        title=title,
        honorific=_honorific(person),
        wave=wave,
        is_company_contact=bool(person.get("is_company_contact")),
        writes=str(card.get("writes") or "formal").lower(),
        role=role,
        role_topic=role_topic,
        lead_id=str(raw["lead_id"]) if raw.get("lead_id") else None,
        person_id=str(person.get("id")) if person.get("id") else None,
        facts=[],
        peers=None,
        peer_label=str(peers_raw.get("label") or ""),
        offer_text=str(offer.get("text") or ""),
        other_messages=[
            str(_m(o).get("body") if isinstance(o, Mapping) else o)
            for o in raw.get("other_messages_same_company") or []
        ],
        other_company_names=[str(x) for x in raw.get("other_company_names") or []],
        thread=thread,
        links={k: str(v) for k, v in _m(raw.get("links")).items() if v},
        limits=limits,
        cut_lines=cut,
        variant_id=str(raw.get("variant_id") or ""),
        batch_id=str(raw["batch_id"]) if raw.get("batch_id") else None,
        lens=role_lens(
            defaults,
            str(person.get("title") or ""),
            is_company_contact=bool(person.get("is_company_contact")),
            role=role,
        ),
        structures_used=[str(x) for x in raw.get("other_structures_same_company") or [] if x],
    )
    brief.rule_ids += ["CW-001"]
    brief.offer_result = offer_result_sentence(brief.offer_text)
    share = defaults.get("content.company_fact_share")
    if isinstance(share, int | float) and not isinstance(share, bool):
        brief.company_fact_share = float(share)

    # offer allow-list
    for i, a in enumerate(offer.get("allowlist") or raw.get("allowlist") or []):
        a = _m(a)
        if a.get("value") is None:
            continue
        brief.allowlist.append(
            {"value": float(a["value"]), "unit": str(a.get("unit") or ""), "id": a.get("id"), "index": i}
        )

    # findings
    extras = {str(_m(f).get("id")): _m(_m(f).get("extra")) for f in raw.get("findings") or []}
    parsed: dict[str, Fact] = {}
    for i, f in enumerate(raw.get("findings") or []):
        f = _m(f)
        if not f.get("id"):
            continue
        fact = _fact_from(f, i, company_id=company_id)
        if fact.metric_key in PEER_METRIC_KEYS and fact.value is not None:
            fact.scope = "peers"
        fact.problems = _fact_problems(
            fact, now=now, stale_days=limits["stale_after_days"], extra=extras.get(fact.id, {})
        )
        parsed[fact.finding_id or fact.id] = fact
        if fact.scope == "peers":
            if brief.peers is None and fact.usable:
                brief.peers = fact
            continue
        brief.facts.append(fact)

    if brief.peers is None:
        count = peers_raw.get("count")
        traced = peers_raw.get("finding_id")
        if (
            isinstance(count, int | float)
            and not isinstance(count, bool)
            and (traced or raw.get("_case_mode"))
        ):
            brief.peers = Fact(
                id=PEERS_ID,
                kind="observed",
                text=f"{count:g} {brief.peer_label}".strip(),
                value=float(count),
                unit="",
                method="peer_set",
                source_url="peers",
                observed_at=now,
                scope="peers",
                finding_id=str(traced) if traced else None,
                company_id=company_id,
            )
        elif isinstance(count, int | float):
            cut.append("peer count: no finding backs it, the number is left out (Gate 3)")
        else:
            cut.append("peer count: unknown")
    if not brief.peer_label:
        cut.append("peer label: unknown")

    for f in brief.facts:
        if "stale" in f.problems:
            brief.rule_ids.append("CW-003")
            cut.append(f"finding {f.id}: stale, left out")
        if "sensitive" in f.problems:
            brief.rule_ids.append("CW-030")
            cut.append(f"finding {f.id}: sensitive, left out")
        if f.kind == "estimate" and step == "jab1" and not limits["allow_estimates_in_jab1"] and f.usable:
            f.problems.append("estimate_in_jab1")
            brief.rule_ids.append("CW-047")
            cut.append(f"finding {f.id}: estimate, not used in jab 1")

    # hooks (at most one, sourced, about work; none for a company inbox). With a database every hook must
    # have a backing record (its finding, ``copywriter.hooks``) so the personal line can be cited like any
    # finding (Gate 3); a hook without one is cut.
    need_record = bool(raw.get("hooks_need_record"))
    min_identity = float(defaults.get("personalisation.identity_confidence_min", 0.7) or 0.7)
    for h in card_talking_points(card):
        hook = _hook_from(_m(h), now=now, max_age_days=limits["hook_max_age_days"], min_identity=min_identity)
        row = parsed.get(str(_m(h).get("finding_id") or "")) if _m(h).get("finding_id") else None
        if row is not None and row.stale_after is not None and row.stale_after < now:
            hook.problems.append("stale")  # CW-063: the record behind the talking point has expired
        if row is not None:
            hook.finding_id = row.finding_id or row.id
            hook.fact = Fact(
                id=HOOK_ID,
                kind="hook",
                text=hook.text,
                value=row.value,
                unit=row.unit,
                metric_key=row.metric_key,
                method=row.method,
                source_url=row.source_url or hook.source_url,
                observed_at=row.observed_at,
                stale_after=row.stale_after,
                scope="hook",
                finding_id=hook.finding_id,
                company_id=row.company_id,
                person_id=row.person_id,
            )
        elif need_record:
            hook.problems.append("no_backing_record")
        brief.hooks.append(hook)
        if not hook.usable:
            cut.append(f"hook '{hook.text[:40]}': {', '.join(hook.problems)}")
    if not brief.is_company_contact:
        brief.hook = next((h for h in brief.hooks if h.usable), None)
    if brief.hook is None:
        cut.append("personal line: no usable hook, the line is cut")
    brief.rule_ids += ["CW-005"]

    # the angle for the wave and role (CW-006, CW-061, CW-062); without a talking point the company-level
    # angle for the role, with the reason recorded (CW-063)
    brief.angle = choose_angle(defaults, role=role, wave=wave, title=title)
    brief.rule_ids += ["CW-006"] + (["CW-061"] if wave == 2 else ["CW-062"] if wave >= 3 else [])
    brief.personalisation = personalisation_for(brief, card)
    if brief.personalisation["level"] == "company" and not brief.is_company_contact:
        brief.rule_ids.append("CW-063")

    # thread facts
    brief.has_reply = any(t.who == "them" and not _is_acceptance(t) for t in thread)
    brief.linkedin_connected = bool(raw.get("linkedin_connected")) or any(
        _is_acceptance(t) or t.channel == "linkedin_message" for t in thread
    )
    brief.referrer = _referrer(raw, thread, first_name)
    _disclosure(brief, raw)

    _choose(brief, raw)
    _escalation(brief, raw)
    _signals(brief)
    if not brief.variant_id:
        brief.variant_id = f"{step}:default"
    brief.rule_ids = list(dict.fromkeys(brief.rule_ids))
    return brief


def _disclosure(brief: CopyBrief, raw: Mapping[str, Any]) -> None:
    """CW-065: a mystery-shop enquiry to this company ended with the truthful "I'm an AI assistant" answer.
    Our first message to each person there says, in one sentence, that the enquiry was ours, instead of
    ignoring it. Not in a LinkedIn connection note (no room, no pitch): the first message after they accept
    carries it. The sentence has no number, and the word limit grows by its length."""
    from paralax.domain.mystery_shop import disclosure_line

    if not raw.get("mystery_shop_disclosure") or brief.channel == "linkedin_note":
        return
    line = disclosure_line(brief.language)
    if any(t.who == "us" and _norm(line) in _norm(t.text) for t in brief.thread):
        return  # already said to this person
    brief.disclosure = line
    brief.limits["max_words"] = int(brief.limits["max_words"]) + len(line.split())
    brief.rule_ids.append("CW-065")


def _norm(text: str) -> str:
    return " ".join(str(text or "").split()).casefold()


def _referrer(raw: Mapping[str, Any], thread: Sequence[ThreadItem], first_name: str) -> dict[str, str] | None:
    if isinstance(raw.get("referrer"), Mapping) and raw["referrer"].get("name"):
        return {"name": str(raw["referrer"]["name"]), "said": str(raw["referrer"].get("said") or "")}
    if not first_name:
        return None
    for t in thread:
        if t.who != "them":
            continue
        m = _REFERRAL.search(t.text)
        if m and m.group("name").casefold() == first_name.casefold():
            who = _FROM_NAME.search(t.text)
            if who:
                said = re.sub(r"\(\s*from[^)]*\)", "", t.text).strip()
                return {"name": who.group("name"), "said": said}
    return None


def _choose(brief: CopyBrief, raw: Mapping[str, Any]) -> None:
    usable = brief.usable_facts()
    headline_id = str(raw.get("headline_finding_id") or "") or None
    company = [f for f in usable if f.scope == "company"]
    industry = [f for f in usable if f.scope == "industry"]

    # what our earlier messages already used (explicit claims, or the fact visibly mentioned)
    used: set[str] = set()
    ranked_all = sorted(
        [f for f in brief.facts if f.scope == "company"],
        key=lambda f: _fact_sort_key(f, role_topic=brief.role_topic, headline_id=headline_id),
    )
    for t in brief.thread:
        if t.who != "us":
            continue
        used.update(t.finding_ids)
        for f in brief.facts:
            if _fact_mentioned(f, t.text):
                used.add(f.id)
        if (t.step or "") == "jab1" and not t.finding_ids:
            top = next((f for f in ranked_all if f.usable), None)
            if top is not None:
                used.add(top.id)  # a jab 1 is built on the headline finding
    brief.used_ids = used

    key = lambda f: _fact_sort_key(f, role_topic=brief.role_topic, headline_id=headline_id)  # noqa: E731
    company.sort(key=key)
    industry.sort(key=key)
    brief.new_facts = [f for f in company + industry if f.id not in used]

    if brief.step == "followup":
        fresh_company = [f for f in company if f.id not in used]
        brief.headline = (fresh_company or company or [None])[0]
        brief.insight = next((f for f in industry if f.id not in used), None)
        brief.closeout = not brief.new_facts
        brief.rule_ids += ["CW-016"]
    else:
        brief.headline = company[0] if company else None
        brief.insight = industry[0] if industry else None
    measured = [f for f in company if f.kind == "measured"]
    brief.proof = (
        brief.headline
        if brief.headline and brief.headline.kind == "measured"
        else (measured[0] if measured else None)
    )
    brief.rule_ids += ["CW-002", "CW-006"]


_RESULT_VERB = re.compile(
    r"\b(?:helped|cut|reduced|increased|grew|raised|lifted|saved|doubled|tripled|halved|improved"
    r"|went\s+from)\b",
    re.IGNORECASE,
)


def offer_result_sentence(offer_text: str) -> str:
    """CW-070: the first sentence of our offer that states a result with a number, or ''."""
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", offer_text or ""):
        s = sentence.strip()
        if s and _RESULT_VERB.search(s) and extract_numbers(s):
            return s
    return ""


def leads_with_offer(lead_id: str, company_fact_share: float) -> bool:
    """CW-070: a stable per-lead pick; about (1 - share) of first messages lead with the offer's result."""
    share = min(max(float(company_fact_share), 0.0), 1.0)
    bucket = int(hashlib.sha256(lead_id.encode("utf-8")).hexdigest()[:8], 16) % 100
    return bucket >= round(share * 100)


def _escalation(brief: CopyBrief, raw: Mapping[str, Any]) -> None:
    def esc(reason: str, detail: str, *rules: str) -> None:
        if brief.escalation is None:
            brief.escalation, brief.escalation_detail = reason, detail
            brief.rule_ids.extend(rules or ("CW-060",))

    person = _m(raw.get("person"))
    card = _m(person.get("card"))
    state = str(raw.get("lead_state") or "").lower()
    if raw.get("suppressed") or state == "do_not_contact" or person.get("erased_at"):
        esc("suppressed", "the person or company is suppressed", "CW-060")
    for t in unanswered_inbound(brief.thread):
        if detect_inbound_opt_out(t.text):
            esc("suppressed", f"they asked to stop: {t.text[:80]!r}", "CW-060")
        if _BOT_Q.search(t.text):
            esc("bot_question", f"they asked whether this is automated: {t.text[:80]!r}", "HM-008", "CW-060")
        if _PRICE_Q.search(t.text):
            esc("pricing_question", f"they asked about price: {t.text[:80]!r}", "CW-060")
        if _LEGAL_ANGRY.search(t.text):
            esc("legal_or_angry", f"legal or angry reply: {t.text[:80]!r}", "CW-060")
        if _PERSONAL_DATA.search(t.text):
            esc("personal_data_request", f"personal-data request: {t.text[:80]!r}", "CW-060")
    if brief.channel == "whatsapp":
        unanswered = 0
        for t in reversed(brief.thread):
            if t.who == "them":
                break
            if t.who == "us" and (t.channel or "whatsapp") == "whatsapp":
                unanswered += 1
        if unanswered >= brief.limits["whatsapp_max_unanswered"]:
            esc(
                "whatsapp_unanswered_cap",
                f"{unanswered} unanswered WhatsApp messages: continue by email or LinkedIn per the "
                f"channel plan",
                "CW-017",
            )
    conf = card.get("identity_confidence")
    if card.get("identity_uncertain") or (isinstance(conf, int | float) and conf < 0.7):
        esc("identity_uncertain", "the name, title or company match is uncertain", "CW-031", "CW-060")
    if not brief.company_name:
        esc("identity_uncertain", "the company has no name on record", "CW-031", "CW-060")
    if brief.channel == "linkedin_message" and not brief.linkedin_connected:
        esc("linkedin_not_connected", "a LinkedIn message needs an accepted connection first", "CW-055")
    if brief.step == "right_hook" and not brief.has_reply:
        esc("right_hook_requires_engagement", "no reply to jab 2 or 3 yet", "CW-015")

    company_all = [f for f in brief.facts if f.scope == "company"]
    if brief.is_first_touch or brief.step == "jab1":
        # CW-070 (owner, 6 Dec 2026): most first messages lead with a fact about the company; the rest,
        # and any with no measured finding, lead with our offer's result. Never in a LinkedIn invite note.
        offer_ok = bool(brief.offer_result) and brief.channel != "linkedin_note"
        if offer_ok and (
            brief.proof is None
            or (brief.lead_id and leads_with_offer(brief.lead_id, brief.company_fact_share))
        ):
            brief.offer_led = True
            brief.rule_ids.append("CW-070")
        elif brief.proof is None:
            if not company_all:
                esc("no_measured_finding", "no finding about this company: needs proxy research", "CW-004")
            elif all("stale" in f.problems or "superseded" in f.problems for f in company_all):
                esc("only_stale_findings", "every finding is older than the staleness window", "CW-003")
            elif all(f.kind == "estimate" for f in company_all):
                esc("only_estimate_findings", "only estimates: no measured proof", "CW-004", "CW-047")
            elif (measured := [f for f in company_all if f.kind == "measured"]) and all(
                "sensitive" in f.problems for f in measured
            ):
                esc("sensitive_finding", "the only measured finding is sensitive", "CW-030", "CW-060")
            else:
                esc("no_measured_finding", "no fresh measured finding to cite", "CW-004")
    elif brief.headline is None and brief.insight is None and not brief.closeout:
        if any("stale" in f.problems for f in company_all):
            esc("only_stale_findings", "every finding is stale", "CW-003")
        else:
            esc("no_measured_finding", "no usable finding for this step", "CW-004")
    if brief.step == "jab2_report" and not brief.links.get("report"):
        esc("missing_report_link", "jab 2 needs the report link and none is on record", "CW-013")
    if brief.step == "right_hook" and not brief.links.get("booking"):
        esc("missing_booking_link", "the right hook needs a booking link and none is on record", "CW-015")


def _signals(brief: CopyBrief) -> None:
    """Non-default moves the thread asks for (CW-059). They become proposals, never actions."""
    for t in unanswered_inbound(brief.thread):
        if _VOICE_REQ.search(t.text):
            brief.signals.append({"kind": "voice_note", "evidence": t.text[:200]})
        elif _VIDEO_REQ.search(t.text) and brief.step != "jab2_report":
            brief.signals.append({"kind": "personal_video_outside_jab2", "evidence": t.text[:200]})


def fixture_links(company_name: str, sender_name: str) -> dict[str, str]:
    """Links in the test-set fixture convention (``paralax.test``). Used only when there is no database,
    i.e. in the eval harness; live jobs take links from the job input or the record."""
    slug = re.sub(r"[^a-z0-9]+", "-", company_name.casefold()).strip("-") or "company"
    who = re.sub(r"[^a-z0-9]+", "", sender_name.casefold()) or "team"
    return {
        "report": f"https://reports.paralax.test/{slug}",
        "video": f"https://video.paralax.test/{slug}",
        "booking": f"https://cal.paralax.test/{who}",  # no digits: Gate 3 reads digits in links as numbers
    }
