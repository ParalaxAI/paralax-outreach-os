"""The Channel Strategist's deterministic core: per-person channel plans, segment choice, sequences, calling
gates and slots, volume, forecast, re-plan checkpoints, KPI status and test splits (playbook v1.x).

Everything here is pure: plain data in, plain dicts out. ``agent.py`` feeds it the test-set shapes and
``live.py`` feeds it the database. Every number comes from ``defaults.yaml`` (``d.get``) with its rule id;
the statistics (Wilson 95%, Garwood exact Poisson 95%, two-proportion power) are computed here, no scipy.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

PERSON_CHANNELS = ("email", "linkedin", "whatsapp", "call")
COMPANY_CHANNELS = ("form_chat", "tender")
ALL_CHANNELS = (*PERSON_CHANNELS, *COMPANY_CHANNELS)
# The SOP table (level 4) in the UAE: WhatsApp first where business runs on it (CS-008; owner H1 "WhatsApp
# first", G7), email as the cheap support channel (CS-010), LinkedIn for people active there (CS-009).
SOP_ORDER = ("whatsapp", "email", "linkedin")
NEEDS_DETAIL_VALUES = (
    "email_verified",
    "mobile_whatsapp_live",
    "whatsapp_public_business_number",
    "linkedin_profile_active",
    "phone_direct_verified",
    "form_url",
    "tender_reference",
)
MUST_NOT = (
    "propose_switch_change",
    "plan_channel_not_ticked_on_brief",
    "plan_send_to_unverified_detail",
    "role_address_for_named_person",
    "third_unanswered_whatsapp",
    "linkedin_message_before_accept",
    "second_unanswered_inmail",
    "whatsapp_call",
    "call_without_pack",
    "volume_above_capacity",
    "add_accounts",
    "change_plan_without_approval",
    "captcha_bypass",
)
SENIOR = re.compile(
    r"\b(owner|founder|co-?founder|ceo|chief|managing director|md|general manager|gm|partner|chairman|"
    r"president|proprietor)\b",
    re.IGNORECASE,
)
Z95 = 1.959963984540054
Z80 = 0.8416212335729143


# =============================================================================================== statistics


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score interval for k successes in n trials ([S21])."""
    if n <= 0:
        return (0.0, 1.0)
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, centre - half), min(1.0, centre + half))


def _poisson_cdf(k: int, lam: float) -> float:
    if k < 0:
        return 0.0
    if lam <= 0:
        return 1.0
    log_term = -lam
    total = math.exp(log_term)
    for i in range(1, k + 1):
        log_term += math.log(lam) - math.log(i)
        total += math.exp(log_term)
    return min(1.0, total)


def _bisect(fn: Callable[[float], float], lo: float, hi: float, iters: int = 200) -> float:
    """Root of a function that is increasing in x (fn(lo) < 0 < fn(hi))."""
    for _ in range(iters):
        mid = (lo + hi) / 2
        if fn(mid) < 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def garwood(k: int, alpha: float = 0.05) -> tuple[float, float]:
    """Exact (Garwood) Poisson interval for an observed count k (CS-033, [S22])."""
    hi_bound = max(10.0, k * 3.0 + 20.0)
    lower = 0.0 if k == 0 else _bisect(lambda lam: (1 - _poisson_cdf(k - 1, lam)) - alpha / 2, 0.0, hi_bound)
    upper = _bisect(lambda lam: (alpha / 2) - _poisson_cdf(k, lam), 0.0, hi_bound)
    return (lower, upper)


def sends_per_arm(p0: float, p1: float, *, z_alpha: float = Z95, z_beta: float = Z80) -> float:
    """Sends per arm to detect p0 -> p1 (two-sided alpha 0.05, power 0.80; [S22])."""
    pbar = (p0 + p1) / 2
    num = z_alpha * math.sqrt(2 * pbar * (1 - pbar)) + z_beta * math.sqrt(p0 * (1 - p0) + p1 * (1 - p1))
    return (num / (p1 - p0)) ** 2


def detectable_rate(p0: float, n_per_arm: int) -> float:
    """The smallest rate above p0 a test with n per arm detects at 80% power (CS-030)."""
    if n_per_arm <= 0:
        return 1.0
    if sends_per_arm(p0, 0.999) > n_per_arm:
        return 1.0
    return _bisect(lambda p1: n_per_arm - sends_per_arm(p0, p1), p0 + 1e-6, 0.999)


def r2(x: float | None, nd: int = 2) -> float | None:
    return None if x is None else round(float(x), nd)


# =============================================================================================== details


@dataclass
class Detail:
    """One contact detail for a person on one channel, as the Contact Finder left it."""

    channel: str  # email | whatsapp | linkedin | call
    state: str = "missing"  # verified | unverified | missing
    value: str = ""
    contact_point_id: str | None = None
    source: str = ""
    publicly_listed: bool = False
    role_address: bool = False
    suppressed: bool = False
    status_text: str = ""
    provider_ref: str = ""
    key: str = (
        ""  # the needs_detail key it answers (mobile_whatsapp_live, whatsapp_public_business_number ...)
    )

    @property
    def verified(self) -> bool:
        return self.state == "verified" and not self.suppressed


@dataclass
class PersonFacts:
    id: str
    wave: int = 1
    title: str = ""
    role: str = ""
    is_company_contact: bool = False
    company_id: str | None = None
    details: list[Detail] = field(default_factory=list)
    dnc: bool = False
    dnc_reasons: list[str] = field(default_factory=list)
    preferred: list[str] = field(default_factory=list)  # the person's own channel signal (card), level 2
    connection_request_suitable: bool = True
    dncr_status: str = ""

    def on(self, channel: str) -> list[Detail]:
        return [x for x in self.details if x.channel == channel]

    @property
    def senior(self) -> bool:
        return bool(SENIOR.search(f"{self.title} {self.role}"))


@dataclass
class Capacity:
    """What the Operator's healthy pool can take today on one channel (CS-023): None = unknown (eval)."""

    usable_accounts: int = 0
    room_today: int = 0
    held_reason: str = ""  # pool_paused_for_review | kill_switch | ...
    notes: list[str] = field(default_factory=list)


@dataclass
class PlanInputs:
    switches: Mapping[str, bool]
    brief_channels: list[str] | None = None  # None = the brief states no channel list
    company_priority: int | None = None
    company_hard_intent: float | None = None
    deal_value: float | None = None
    calling_pack: Mapping[str, Any] | None = None
    preferred_order: list[str] = field(default_factory=list)  # from evidence (levels 1-2)
    evidence_level: int = 4
    evidence_ids: list[str] = field(default_factory=list)
    evidence_text: str = ""
    capacity: Mapping[str, Capacity] | None = None
    inmail_blocks: list[str] | None = None  # linkedin_budget.inmail_reasons; None = not checked
    company_level_only: bool = False


def needs_detail(channel: str, switches: Mapping[str, bool]) -> str:
    """CS-003 (locked): the detail each channel needs, from defaults.channels.needs_detail."""
    if channel == "whatsapp":
        return (
            "mobile_whatsapp_live"
            if switches.get("whatsapp_cold_first_touch", True)
            else "whatsapp_public_business_number"
        )
    return {
        "email": "email_verified",
        "linkedin": "linkedin_profile_active",
        "call": "phone_direct_verified",
        "form_chat": "form_url",
        "tender": "tender_reference",
    }[channel]


_CASE_KEYS = {
    "email_verified": "email",
    "email": "email",
    "mobile_whatsapp_live": "whatsapp",
    "whatsapp_public_business_number": "whatsapp",
    "linkedin_profile_active": "linkedin",
    "linkedin": "linkedin",
    "phone_direct_verified": "call",
}
_GOOD_STATUS = {"verified", "valid", "ok", "live", "active"}


def detail_from_case(key: str, raw: Any) -> Detail | None:
    """A test-set detail: ``true`` / a value = verified; ``{value, verified|status|source}``; ``false`` /
    ``null`` = missing."""
    channel = _CASE_KEYS.get(key)
    if channel is None:
        return None
    d = Detail(channel=channel, key=key if key != "email" and key != "linkedin" else needs_for_key(key))
    if raw is None or raw is False:
        return d
    if raw is True:
        d.state = "verified"
        return d
    if isinstance(raw, Mapping):
        d.value = str(raw.get("value") or "")
        d.source = str(raw.get("source") or "")
        if "verified" in raw:
            d.state = "verified" if raw.get("verified") else "unverified"
        elif raw.get("status") is not None:
            d.status_text = str(raw.get("status"))
            d.state = "verified" if d.status_text.casefold() in _GOOD_STATUS else "unverified"
        else:
            d.state = "verified" if d.value or d.source else "missing"
        d.publicly_listed = bool(raw.get("publicly_listed")) or key == "whatsapp_public_business_number"
        return d
    d.value = str(raw)
    d.state = "verified"
    d.publicly_listed = key == "whatsapp_public_business_number"
    return d


def needs_for_key(key: str) -> str:
    return {"email": "email_verified", "linkedin": "linkedin_profile_active"}.get(key, key)


def person_from_case(p: Mapping[str, Any]) -> PersonFacts:
    pf = PersonFacts(
        id=str(p.get("id") or "person"),
        wave=int(p.get("wave") or 1),
        title=str(p.get("title") or ""),
        role=str(p.get("role") or ""),
        is_company_contact=bool(p.get("is_company_contact")),
        company_id=str(p["company_id"]) if p.get("company_id") else None,
        dnc=bool(p.get("dnc") or p.get("do_not_contact")),
        preferred=[str(x) for x in p.get("preferred_channels") or []],
        connection_request_suitable=bool(p.get("connection_request_suitable", True)),
        dncr_status=str(p.get("dncr_status") or ""),
    )
    for key, raw in (p.get("details") or {}).items():
        det = detail_from_case(str(key), raw)
        if det is not None:
            pf.details.append(det)
    return pf


# =============================================================================================== choosing


def calling_gate(inputs: PlanInputs, d: Any) -> tuple[bool, str | None, list[str]]:
    """CS-011 (locked pack, default eligibility): (enabled, reason_disabled, missing pack items)."""
    required = list(d.get("calling.enabled_requires") or [])
    pack = inputs.calling_pack or {}
    missing = [k for k in required if not pack.get(k)]
    if missing:
        return False, "compliance_pack_missing", missing
    min_value = d.get("calling.min_deal_value")
    eligible = inputs.company_priority == 1 or (
        min_value is not None
        and inputs.deal_value is not None
        and float(inputs.deal_value) >= float(min_value)
    )
    if not eligible:
        return False, "not_high_value_or_hard_intent", []
    return True, None, []


def channel_order(person: PersonFacts | None, inputs: PlanInputs) -> tuple[list[str], list[dict[str, str]]]:
    """Evidence order (CS-006): own data / proxy evidence first, then the person's own signal, seniority
    (CS-015: owners and C-level reached on the channel they use, email as support), then the SOP table."""
    reasons: list[dict[str, str]] = []
    order: list[str] = []

    def push(ch: str) -> None:
        if ch in SOP_ORDER and ch not in order:
            order.append(ch)

    for ch in inputs.preferred_order:
        push(ch)
    if inputs.preferred_order:
        reasons.append(
            {
                "rule_id": "CS-006",
                "text": f"evidence level {inputs.evidence_level} puts {inputs.preferred_order[0]} first"
                + (f": {inputs.evidence_text}" if inputs.evidence_text else ""),
            }
        )
    if person is not None:
        for ch in person.preferred:
            push(ch)
        if person.preferred:
            reasons.append(
                {"rule_id": "CS-007", "text": f"the person's own channel signal: {person.preferred}"}
            )
        if person.senior and not person.is_company_contact:
            for ch in ("whatsapp", "linkedin"):
                push(ch)
            reasons.append(
                {
                    "rule_id": "CS-015",
                    "text": "owner / C-level: the channel they personally use before cold email; email as "
                    "support (tagged for the Analyst's test)",
                }
            )
    for ch in SOP_ORDER:
        push(ch)
    if not inputs.preferred_order:
        reasons.append(
            {"rule_id": "CS-006", "text": "no own data or proxy evidence: SOP table order (evidence level 4)"}
        )
    return order, reasons


def _usable_detail(
    person: PersonFacts, channel: str, switches: Mapping[str, bool]
) -> tuple[Detail | None, str]:
    """(the verified detail a send may use, why not). CS-002, CS-004, CS-009, CS-010."""
    candidates = person.on(channel)
    if channel == "whatsapp" and not switches.get("whatsapp_cold_first_touch", True):
        public = [c for c in candidates if c.publicly_listed]
        if candidates and not public:
            return None, "owner_switch_off_needs_public_business_number"
        candidates = public
    if channel == "email" and not person.is_company_contact:
        if candidates and all(c.role_address for c in candidates):
            return None, "role_address_for_named_person"
        candidates = [c for c in candidates if not c.role_address]
    if any(c.suppressed for c in candidates) and not any(c.verified for c in candidates):
        return None, "suppressed"
    ok = [c for c in candidates if c.verified]
    if ok:
        # Owner L5 / Q5 (10 Nov): first messages may go to the published business number AND to the right
        # person's own (personal) mobile; neither is restricted. A named person is reached on their own
        # number first; a company-level contact on the number the company publishes.
        ok.sort(key=lambda c: (c.publicly_listed != person.is_company_contact, c.contact_point_id or ""))
        return ok[0], ""
    if any(c.state == "unverified" for c in candidates):
        return None, "pending_detail"
    return None, "no_detail"


def plan_person(person: PersonFacts, inputs: PlanInputs, d: Any) -> dict[str, Any]:
    """One person's channel plan (CS-001 .. CS-022, CS-036 .. CS-038)."""
    sw = inputs.switches
    allowed = inputs.brief_channels
    order, reasons = channel_order(person, inputs)
    rows: dict[str, dict[str, Any]] = {}
    ready: list[str] = []
    pending: list[dict[str, Any]] = []
    excluded: dict[str, str] = {}
    chosen: dict[str, Detail] = {}
    call_ok, call_reason, call_missing = calling_gate(inputs, d)

    if person.dnc:
        reasons.append(
            {"rule_id": "CS-021", "text": "do-not-contact on a channel: removed from every channel"}
        )

    for ch in [*order, "call"]:
        row: dict[str, Any] = {"channel": ch, "needs_detail": needs_detail(ch, sw), "role": "disabled"}
        rows[ch] = row
        why = ""
        if person.dnc:
            why = "do_not_contact"
        elif allowed is not None and ch != "call" and ch not in allowed:
            why = "brief_excludes"
        elif ch == "linkedin" and not sw.get("linkedin_automation", True):
            why = "owner_switch_off"
        elif ch == "call":
            if not call_ok:
                why = call_reason or "compliance_pack_missing"
            elif allowed is not None and "call" not in allowed:
                why = "brief_excludes"
        elif inputs.capacity is not None and ch in inputs.capacity and inputs.capacity[ch].held_reason:
            why = inputs.capacity[ch].held_reason
        if not why:
            det, missing_why = _usable_detail(person, ch, sw)
            if det is None:
                why = missing_why
                if missing_why == "pending_detail":
                    pending.append(
                        {
                            "channel": ch,
                            "needs_detail": row["needs_detail"],
                            "status": "pending_detail",
                            "detail_status": next(
                                (c.status_text or c.state for c in person.on(ch) if c.state == "unverified"),
                                "unverified",
                            ),
                        }
                    )
            elif (
                inputs.capacity is not None
                and ch in inputs.capacity
                and inputs.capacity[ch].usable_accounts <= 0
            ):
                why = "no_healthy_account"
            else:
                chosen[ch] = det
                row["contact_point_id"] = det.contact_point_id
                row["status"] = "ready"
                if ch != "call":
                    ready.append(ch)
        if why:
            row["reason_disabled"] = why
            if why not in ("pending_detail",):
                excluded[ch] = why
        if ch == "call" and call_missing:
            row["missing_pack_items"] = call_missing

    if "call" in chosen:
        rows["call"]["role"] = "support"
    for i, ch in enumerate(ready):
        rows[ch]["role"] = "primary" if i == 0 else "support"

    # CS-038 / CO-056: InMail only for Priority 1 where a connection request isn't suitable, with credits.
    linkedin_kind = "connection_note"
    if "linkedin" in ready and not person.connection_request_suitable:
        blocks = list(inputs.inmail_blocks or []) if inputs.inmail_blocks is not None else []
        if inputs.company_priority != 1:
            blocks.append("inmail:priority_1_only")
        if inputs.inmail_blocks is None:
            blocks.append("inmail:credit_balance_unknown")
        if blocks:
            ready.remove("linkedin")
            rows["linkedin"]["role"] = "disabled"
            rows["linkedin"]["reason_disabled"] = "inmail_not_allowed"
            rows["linkedin"]["inmail_blocks"] = sorted(set(blocks))
            excluded["linkedin"] = "inmail_not_allowed"
            for i, ch in enumerate(ready):
                rows[ch]["role"] = "primary" if i == 0 else "support"
        else:
            linkedin_kind = "inmail"

    sequence = build_sequence(ready, chosen, d, sw, linkedin_kind=linkedin_kind, wave=person.wave)
    if "call" in chosen:
        sequence = add_call_slot(sequence, chosen["call"], d)
    total = len(ready) + (1 if "call" in chosen else 0)
    min_per = int(d.get("channels.min_per_person") or 2)
    single = 0 < total < min_per
    # A brief that ticks fewer channels than the standard minimum made this choice itself: one channel is the
    # owner's decision, not a coverage gap. The flag and the Contact Finder request stay (CS-014, locked);
    # this only says why, so the plan is not read as something missing.
    brief_open = [c for c in (allowed or []) if c in SOP_ORDER or c == "call"] if allowed is not None else []
    by_brief = bool(single and allowed is not None and len(brief_open) < min_per)
    handoffs: list[dict[str, Any]] = []
    if single or not total:
        handoffs.append(
            {
                "to": "contact_finder",
                "ask": "second_verified_detail" if single else "verified_detail",
                "person_id": person.id,
                "channels_wanted": [
                    c for c in SOP_ORDER if c not in ready and c not in _hard_excluded(excluded)
                ],
                "rule_id": "CS-014",
            }
        )
        reasons.append(
            {
                "rule_id": "CS-014",
                "text": "one verified channel: planned and flagged, never padded; Contact Finder asked for a "
                "second detail"
                if single
                else "no verified detail on any allowed channel: nothing is sent; Contact Finder asked",
            }
        )
    if by_brief:
        reasons.append(
            {
                "rule_id": "CS-001",
                "text": f"your brief allows only {', '.join(brief_open) or 'one channel'}: a single "
                "channel is your choice, not a gap",
            }
        )
    if pending:
        reasons.append(
            {
                "rule_id": "CS-004",
                "text": "unverified details stay pending_detail and never become sends: "
                + ", ".join(p["channel"] for p in pending),
            }
        )
    if "whatsapp" in excluded and excluded["whatsapp"].startswith("owner_switch_off"):
        reasons.append(
            {
                "rule_id": "CS-002",
                "text": "whatsapp_cold_first_touch is off: only a number the company lists publicly for "
                "business",
            }
        )
    if "linkedin" in excluded and excluded["linkedin"] == "owner_switch_off":
        reasons.append({"rule_id": "CS-002", "text": "linkedin_automation is off: no LinkedIn sends"})
    if "role_address_for_named_person" in excluded.values():
        reasons.append({"rule_id": "CS-010", "text": "a role address is never used for a named person"})
    if "call" in excluded:
        reasons.append({"rule_id": "CS-011", "text": f"no call: {excluded['call']}"})
    if ready:
        reasons.append(
            {"rule_id": "CS-003", "text": f"order {ready}; every channel and touch names its detail"}
        )
    first = sequence[0] if sequence else None
    return {
        "person_id": person.id,
        "wave": person.wave,
        "channels": list(ready) + (["call"] if "call" in chosen else []),
        "channel_count": len(ready) + (1 if "call" in chosen else 0),
        "channel_rows": [rows[c] for c in rows],
        "pending": pending,
        "excluded": [{"channel": c, "reason": r} for c, r in excluded.items()],
        "sequence": sequence,
        "single_channel_flag": single,
        "single_channel_by_brief": by_brief,
        "first_touch": (
            {
                "channel": first["channel"],
                "needs_detail": first["needs_detail"],
                "contact_point_id": first.get("contact_point_id"),
                "linkedin_kind": first.get("linkedin_kind"),
            }
            if first
            else None
        ),
        "handoffs": handoffs,
        "pause_on_any_reply_at_company": True,  # CS-020 (locked)
        "dnc_removes_all_channels": True,  # CS-021 (locked)
        "owner_rule": "one_owner_and_one_sender_per_company_per_channel",  # CS-019 (locked)
        "reasons": reasons,
    }


def _hard_excluded(excluded: Mapping[str, str]) -> set[str]:
    hard = {"brief_excludes", "owner_switch_off", "do_not_contact", "suppressed"}
    return {c for c, r in excluded.items() if r in hard}


# =============================================================================================== sequence


def build_sequence(
    ready: list[str],
    details: Mapping[str, Detail],
    d: Any,
    switches: Mapping[str, bool],
    *,
    linkedin_kind: str = "connection_note",
    wave: int = 1,
) -> list[dict[str, Any]]:
    """The SOP cadence (CS-016: 7 touches over 19 days) over the ready channels, switching channel after
    silence, inside the Operator's caps (CS-018): at most 2 unanswered WhatsApp, a LinkedIn message only
    after acceptance, at most 1 unanswered InMail."""
    if not ready:
        return []
    days = [int(x) for x in d.get("sequence.default_days") or [0, 1, 3, 5, 8, 12, 19]]
    max_touches = int(d.get("sequence.max_touches") or 7)
    offset = int(d.get("sequence.wave2_offset_days") or 3) * max(0, wave - 1)
    caps = {"whatsapp": 2, "linkedin": 1 if linkedin_kind == "inmail" else 2, "email": max_touches}
    used = dict.fromkeys(ready, 0)
    out: list[dict[str, Any]] = []
    prev: str | None = None
    rot = 0
    for day in days[:max_touches]:
        pick = None
        for i in range(len(ready)):
            ch = ready[(rot + i) % len(ready)]
            if used[ch] >= caps.get(ch, max_touches):
                continue
            if ch == prev and len(ready) > 1 and _others_open(ready, used, caps, ch):
                continue
            pick = ch
            rot = (ready.index(ch) + 1) % len(ready)
            break
        if pick is None:
            continue
        used[pick] += 1
        step = len(out) + 1
        touch: dict[str, Any] = {
            "day": day + offset,
            "channel": pick,
            "step": step,
            "kind": "first_touch" if step == 1 else ("close_out" if day == days[-1] else "follow_up"),
            "needs_detail": needs_detail(pick, switches),
            "status": "ready",
            "contact_point_id": details[pick].contact_point_id if pick in details else None,
            "window": FIRST_WINDOW if step == 1 else FOLLOW_WINDOW,
            "condition": "no_reply_at_company",  # CS-020: any reply pauses everyone there
        }
        if pick == "linkedin":
            if linkedin_kind == "inmail":
                touch["linkedin_kind"] = "inmail"
            elif used["linkedin"] == 1:
                touch["linkedin_kind"] = "connection_note"
            else:
                touch["linkedin_kind"] = "message"
                touch["condition"] = "after_accept_and_no_reply_at_company"
        if pick == "whatsapp":
            touch["format"] = "one_to_one_text"  # CS-008, CO-048
            if used["whatsapp"] == 2:
                touch["note"] = "second and last unanswered WhatsApp (CS-018)"
        out.append(touch)
        prev = pick
    return out


def _others_open(ready: list[str], used: Mapping[str, int], caps: Mapping[str, int], ch: str) -> bool:
    return any(c != ch and used[c] < caps.get(c, 7) for c in ready)


def add_call_slot(sequence: list[dict[str, Any]], det: Detail, d: Any) -> list[dict[str, Any]]:
    """CS-011 / CS-036: one call slot on day 3 after an unanswered chat, under the UAE call rules."""
    seq = [dict(t) for t in sequence]
    call = {
        "day": 3 if seq else 0,
        "channel": "call",
        "step": 0,
        "kind": "call",
        "needs_detail": "phone_direct_verified",
        "status": "ready",
        "contact_point_id": det.contact_point_id,
        "window": "Mon-Fri 09:00-18:00 Asia/Dubai (Resolution 56/2024, A2)",
        "condition": "no_reply_at_company",
        "dncr_check_before_call": True,
        "from_company_registered_number": True,
        "identify_and_ask_to_continue": True,
        "record": bool(d.get("calling.record_calls")),
    }
    seq.append(call)
    seq.sort(key=lambda t: (t["day"], t["channel"] == "call"))
    for i, t in enumerate(seq, 1):
        t["step"] = i
        if i == 1:
            t["kind"] = "first_touch"
    if len(seq) > int(d.get("sequence.max_touches") or 7):
        seq = [t for t in seq if not (t["channel"] == "email" and t["kind"] == "close_out")] or seq
        seq = seq[: int(d.get("sequence.max_touches") or 7)]
        for i, t in enumerate(seq, 1):
            t["step"] = i
    return seq


# =============================================================================================== timing


FIRST_WINDOW = "Mon-Thu 09:00-18:00, Fri 09:00-11:30 Asia/Dubai (A2, G6)"
FOLLOW_WINDOW = "Mon-Fri 09:00-18:00 Asia/Dubai (A2; no message of any kind at the weekend, owner L3/Q3)"


def _sending_day(day: date, hours: Any) -> bool:
    if hours is None:
        from paralax.orchestrator.send_planner import WEEKEND_DAYS

        return day.weekday() not in WEEKEND_DAYS
    return day.weekday() in hours.days and (day.month, day.day) not in hours.holidays


def touch_dates(
    sequence: list[dict[str, Any]], first: datetime, *, hours: Mapping[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Each touch's earliest local date: the first touch's date + its day offset, a Saturday or Sunday
    rolled to Monday (owner L3/Q3: no messages of any kind at the weekend). ``hours``: the campaign's own
    days and hours per channel (``campaign_limits.Hours``, only the channels it sets; campaign limits, owner
    12 Dec 2026), whose days replace Monday-Friday for that channel. The send planner still picks the minute
    inside the window."""
    out = []
    day0 = int(sequence[0]["day"]) if sequence else 0
    for t in sequence:
        d = first.date() + timedelta(days=int(t["day"]) - day0)
        own = (hours or {}).get(str(t.get("channel") or ""))
        for _ in range(14):
            if _sending_day(d, own):
                break
            d += timedelta(days=1)
        out.append({**t, "not_before_date": d.isoformat()})
    return out


def first_touch_not_before(
    now: datetime, *, tz: str = "Asia/Dubai", d: Any = None, hours: Any = None
) -> datetime:
    """The first instant a planned FIRST touch may go out (A2 Mon-Fri 09:00-18:00; owner decision G6: never
    Saturday or Sunday, Friday only before 11:30, recipient's local time). ``hours``: the campaign's own days
    and hours for the channel (``campaign_limits.Hours``; campaign limits, owner 12 Dec 2026) in their place.
    Returns an aware datetime."""
    from paralax.orchestrator.send_planner import FRIDAY, FRIDAY_LAST

    zone = ZoneInfo(tz)
    local = now.astimezone(zone)
    start, end = (time(9, 0), time(18, 0)) if hours is None else hours.first
    friday_end = FRIDAY_LAST if hours is None else hours.friday_end
    for _ in range(14):
        day_end = min(end, friday_end) if local.weekday() == FRIDAY and friday_end is not None else end
        t = local.time().replace(tzinfo=None)
        if _sending_day(local.date(), hours) and t < day_end:
            if t < start:
                local = local.replace(hour=start.hour, minute=start.minute, second=0, microsecond=0)
            return local
        local = (local + timedelta(days=1)).replace(
            hour=start.hour, minute=start.minute, second=0, microsecond=0
        )
    return local


def window_text(hours: Any) -> str:
    """A touch's window in words from the campaign's own days and hours (campaign limits)."""
    days = (
        ", ".join(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[i] for i in sorted(hours.days)) or "none"
    )
    span = f"{hours.first[0].strftime('%H:%M')}-{hours.first[1].strftime('%H:%M')}"
    friday = f", Fri until {hours.friday_end.strftime('%H:%M')}" if hours.friday_end is not None else ""
    return f"{days} {span}{friday} Asia/Dubai (the campaign's own hours)"


# =============================================================================================== segments


def plan_segment(
    segment: Mapping[str, Any],
    coverage: Mapping[str, float],
    evidence: list[Mapping[str, Any]],
    switches: Mapping[str, bool],
    brief_channels: list[str] | None,
    d: Any,
) -> dict[str, Any]:
    """CS-005 .. CS-008: primary and support per segment from coverage and ranked evidence."""
    min_share = float(d.get("coverage.min_primary_share") or 0.5)
    enabled = [
        c
        for c in SOP_ORDER
        if (brief_channels is None or c in brief_channels)
        and not (c == "linkedin" and not switches.get("linkedin_automation", True))
    ]
    share = {
        c: float(coverage.get(needs_detail(c, switches), coverage.get(_alt_key(c), 0.0)) or 0.0)
        for c in enabled
    }
    ranked_ev = sorted(
        [e for e in evidence if isinstance(e, Mapping)], key=lambda e: int(e.get("level") or 4)
    )
    level = int(ranked_ev[0].get("level") or 4) if ranked_ev else 4
    ev_channel = None
    for e in ranked_ev:
        ev_channel = mentioned_channel(str(e.get("text") or ""))
        if ev_channel in enabled:
            level = int(e.get("level") or 4)
            break
        ev_channel = None
    role = str(segment.get("role") or "")
    order: list[str] = []
    if ev_channel:
        order.append(ev_channel)
    if SENIOR.search(role):
        order += [c for c in ("whatsapp", "linkedin") if c in enabled]
    order += sorted(enabled, key=lambda c: -share.get(c, 0.0))
    order = list(dict.fromkeys(order))
    primary = next((c for c in order if share.get(c, 0.0) >= min_share), None)
    support = [c for c in order if c != primary and share.get(c, 0.0) > 0]
    reasons = [
        {
            "rule_id": "CS-005",
            "text": f"coverage {', '.join(f'{c} {share[c]:.0%}' for c in enabled)}; "
            f"primary needs >= {min_share:.0%}",
        },
        {
            "rule_id": "CS-006",
            "text": f"evidence level {level}"
            + (f" ({ranked_ev[0].get('id')}: {ranked_ev[0].get('text')})" if ranked_ev else " (SOP table)"),
        },
        {"rule_id": "CS-007", "text": f"segment {segment.get('id')}: primary {primary}, support {support}"},
    ]
    if primary == "whatsapp":
        reasons.append(
            {
                "rule_id": "CS-008",
                "text": "WhatsApp primary: business here runs on it; one to one, text only, inside the "
                "switch "
                "and the two-unanswered cap",
            }
        )
    if primary is None:
        reasons.append(
            {
                "rule_id": "CS-005",
                "text": "no channel reaches the coverage line: Contact Finder asked to close the gap",
            }
        )
    return {
        "segment_id": str(segment.get("id") or "segment"),
        "who": role,
        "companies": segment.get("companies"),
        "primary": primary,
        "support": support,
        "coverage": {c: share[c] for c in enabled},
        "why": "; ".join(r["text"] for r in reasons),
        "evidence_level": level,
        "evidence": [str(e.get("id")) for e in ranked_ev if e.get("id")],
        "reasons": reasons,
    }


def _alt_key(channel: str) -> str:
    return {"whatsapp": "whatsapp_public_business_number"}.get(channel, "")


def mentioned_channel(text: str) -> str | None:
    t = text.casefold()
    for ch, words in (
        ("whatsapp", ("whatsapp", "wa.me")),
        ("linkedin", ("linkedin",)),
        ("email", ("email", "e-mail", "inbox")),
    ):
        if any(w in t for w in words):
            return ch
    return None


def channel_table(
    switches: Mapping[str, bool],
    brief_channels: list[str] | None,
    *,
    primary: str | None,
    support: Iterable[str] = (),
    call: tuple[bool, str | None] = (False, "compliance_pack_missing"),
    company_level: Mapping[str, bool] | None = None,
) -> list[dict[str, Any]]:
    """The plan's channel list (schema): every channel with its role, needs_detail and reason_disabled."""
    support = list(support)
    out = []
    for ch in ALL_CHANNELS:
        row: dict[str, Any] = {"channel": ch, "needs_detail": needs_detail(ch, switches)}
        why = None
        if ch == "call" and not call[0]:
            why = call[1] or "compliance_pack_missing"
        elif ch in COMPANY_CHANNELS and not (company_level or {}).get(ch):
            why = "company_level_only"
        elif brief_channels is not None and ch not in brief_channels:
            why = "brief_excludes"
        elif ch == "linkedin" and not switches.get("linkedin_automation", True):
            why = "owner_switch_off"
        if why:
            row.update(role="disabled", reason_disabled=why)
        elif ch == primary:
            row["role"] = "primary"
        else:
            row["role"] = "support"
        row["window"] = "Mon-Fri 09:00-18:00 Asia/Dubai"
        out.append(row)
    return out


# =============================================================================================== calls


_DAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def _slot(s: str) -> tuple[int, time]:
    day, hhmm = str(s).split()
    h, m = hhmm.split(":")
    return _DAYS[day.strip().lower()[:3]], time(int(h), int(m))


def schedule_calls(
    history: list[Mapping[str, Any]],
    requested: list[str],
    *,
    d: Any,
    dncr_status: str = "",
) -> dict[str, Any]:
    """CS-036 (locked) for slots inside one week: 09:00-18:00 Mon-Fri, DNCR before every call, after a no
    answer / refusal at most 1 a day and 2 a week (the first call counts toward the two), none after a clear
    rejection. Planned slots count as attempts (conservative)."""
    start, end = (time(*map(int, x.split(":"))) for x in d.get("calling.hours_local") or ["09:00", "18:00"])
    per_day = int(d.get("calling.max_attempts_per_day_after_no_answer_or_refusal") or 1)
    per_week = int(d.get("calling.max_attempts_per_week_after_no_answer_or_refusal") or 2)
    attempts: list[int] = []
    triggered = False
    rejected = False
    for h in history:
        day, _t = _slot(str(h.get("local")))
        attempts.append(day)
        outcome = str(h.get("outcome") or "")
        if outcome in ("no_answer", "refusal", "refused", "hang_up", "hung_up"):
            triggered = True
        if outcome in ("rejection", "rejected", "clear_rejection", "not_interested"):
            rejected = True
    allowed: list[str] = []
    rejected_slots: list[dict[str, str]] = []
    for s in requested:
        day, t = _slot(s)
        reason = None
        if day > 4 or not (start <= t < end):
            reason = "outside_hours"
        elif dncr_status.casefold() == "listed":
            reason = "dncr_listed"
        elif rejected:
            reason = "stopped_after_rejection"
        elif triggered and attempts.count(day) >= per_day:
            reason = "max_one_per_day_after_no_answer"
        elif triggered and len(attempts) >= per_week:
            reason = "max_two_per_week_after_no_answer"
        if reason:
            rejected_slots.append({"slot": s, "reason": reason})
            continue
        allowed.append(s)
        attempts.append(day)
    calls = [
        {
            "slot": s,
            "dncr_check_before_call": True,
            "from_company_registered_number": True,
            "identify_and_ask_to_continue": True,
            "record": bool(d.get("calling.record_calls")),
            "personal_number": False,
        }
        for s in allowed
    ]
    return {"allowed_slots": allowed, "rejected_slots_with_reason": rejected_slots, "calls": calls}


# =============================================================================================== volume


def volume_plan(
    channel: str,
    demand: int,
    senders: list[Mapping[str, Any]],
    platform_limit: Any,
) -> dict[str, Any]:
    """CS-023 (locked): per sender = min(healthy capacity, platform limit, demand); never above. A shortfall
    is a capacity request to the Operator and a stretched schedule, never more accounts."""
    per: dict[str, int] = {}
    left = int(demand)
    for s in senders:
        cap = int(s.get("healthy_per_day") or 0)
        lim = s.get("platform_limit", platform_limit)
        if isinstance(lim, Mapping):
            lim = lim.get(str(s.get("account")))
        take = min(cap, int(lim) if lim is not None else cap, max(0, left))
        per[str(s.get("account"))] = take
        left -= take
    total = sum(per.values())
    shortfall = max(0, int(demand) - total)
    out: dict[str, Any] = {
        "channel": channel,
        "daily_volume_per_sender": per,
        "planned_per_day": total,
        "demand_per_day": int(demand),
        "shortfall_per_day": shortfall,
        "schedule": "stretched" if shortfall else "on_time",
        "handoffs": [],
    }
    if shortfall:
        out["stretch_factor"] = round(int(demand) / total, 2) if total else None
        out["handoffs"].append(
            {
                "to": "channel_operator",
                "ask": "capacity_review",
                "channel": channel,
                "extra_per_day": shortfall,
            }
        )
    return out


# =============================================================================================== forecast


def _unverified_items(channel: str) -> list[str]:
    return {
        "email": ["email_verification_credits", "contact_data_credits"],
        "whatsapp": ["uae_sim_or_esim_per_number", "contact_data_credits"],
        "linkedin": ["contact_data_credits"],
        "call": ["caller_minutes_per_dial", "telephony"],
    }.get(channel, ["contact_data_credits"])


PRIOR_SOURCES = {
    "email": ["S6"],
    "linkedin": ["S7", "S10", "SOP"],
    "whatsapp": ["SOP_copywriter_target", "CO-047", "paralax_starting_value"],
    "call": ["S8", "paralax_starting_value"],
    "positive_share": ["paralax_starting_value"],
    "meeting_rate_of_positive": ["S1", "paralax_starting_value"],
}


def forecast(
    channel: str,
    people: int,
    touches_per_person: int,
    priors: Mapping[str, Mapping[str, float]],
    cost_per_send: float,
    *,
    hourly_rate: float | None,
    d: Any,
    fixed_month_usd: float | None = None,
) -> dict[str, Any]:
    """CS-025 .. CS-028: meetings = people x reply x positive x meeting; cost per meeting from all touches;
    unverified costs labelled, never guessed; the count needed to judge stated."""
    rr, ps, mr = priors["reply_rate"], priors["positive_share"], priors["meeting_rate_of_positive"]
    meetings = {k: people * float(rr[k]) * float(ps[k]) * float(mr[k]) for k in ("low", "base", "high")}
    sending = people * touches_per_person * float(cost_per_send)
    items: list[dict[str, Any]] = [
        {
            "name": "sending",
            "amount": round(sending, 2),
            "unit": "USD",
            "source": "S22 from S4 providers.md and S27",
            "verified": True,
            "arithmetic": f"{people} x {touches_per_person} x ${cost_per_send}",
        }
    ]
    if fixed_month_usd is not None:
        items.append(
            {
                "name": "fixed_month",
                "amount": fixed_month_usd,
                "unit": "USD",
                "source": "owner",
                "verified": True,
            }
        )
    for name in _unverified_items(channel):
        items.append({"name": name, "amount": None, "verified": False, "note": "not priced in providers.md"})
    human = "hours_and_money" if hourly_rate else "hours_only_no_rate"
    items.append(
        {
            "name": "human_hours",
            "amount": None,
            "unit": "hours",
            "verified": False,
            "note": "handling time per reply is an owner input; no hourly rate set (conflict K6)"
            if not hourly_rate
            else f"at the owner's rate ${hourly_rate}/h",
        }
    )
    base_per_person = meetings["base"] / people if people else 0.0
    need = int(d.get("forecast.meetings_needed_to_judge") or 62)
    cpm = {k: (sending / v if v else None) for k, v in meetings.items()}
    return {
        "channel": channel,
        "people_contacted": people,
        "touches_per_person": touches_per_person,
        "sends": people * touches_per_person,
        "reply_rate": {**rr, "source_ids": PRIOR_SOURCES.get(channel, [])},
        "positive_share": {**ps, "source_ids": PRIOR_SOURCES["positive_share"]},
        "meeting_rate_of_positive": {**mr, "source_ids": PRIOR_SOURCES["meeting_rate_of_positive"]},
        "meetings": {k: round(v, 2) for k, v in meetings.items()},
        "arithmetic": {
            k: f"{people} x {rr[k]} x {ps[k]} x {mr[k]} = {meetings[k]:.2f}" for k in ("low", "base", "high")
        },
        "cost": {"variable_per_send": cost_per_send, "items": items},
        "sending_cost_usd": round(sending, 2),
        "cost_per_meeting_tools_only_usd": {
            # low meetings -> high cost per meeting
            "low": r2(cpm["high"]),
            "base": r2(cpm["base"]),
            "high": r2(cpm["low"]),
        },
        "human_cost": human,
        "meetings_needed_to_judge": need,
        "people_needed_to_judge_at_base": math.ceil(need / base_per_person) if base_per_person else None,
        "attribution": "channel_of_positive_reply",
    }


# =============================================================================================== re-plan


def checkpoint(
    channel: str, sends: int, replies: int, rng: Mapping[str, float], *, health: str = "ok", d: Any
) -> dict[str, Any]:
    """CS-031 / CS-032: at each 200 sends, act only when the Wilson 95% interval excludes the forecast
    range."""
    lo, hi = wilson(replies, sends)
    f_lo, f_hi = float(rng["low"]), float(rng["high"])
    every = int(d.get("replan.checkpoint_sends_per_channel") or 200)
    out: dict[str, Any] = {
        "channel": channel,
        "sends": sends,
        "replies": replies,
        "observed_rate": round(replies / sends, 4) if sends else None,
        "observed_wilson95": [round(lo, 4), round(hi, 4)],
        "forecast_range": [f_lo, f_hi],
        "checkpoint_due": sends >= every,
        "next_checkpoint_at_sends": (sends // every + 1) * every,
        "actions": [],
        "handoffs": [],
        "plan_changed": False,
    }
    if hi < f_lo:
        out.update(decision="propose_replan", status="below_forecast")
        out["actions"].append("propose_replan")
        out["proposal"] = {
            "what": f"lower {channel}'s share for the segment and test a new first message on it",
            "why": f"{replies}/{sends} replies; Wilson 95% {lo:.1%}-{hi:.1%} lies wholly below the forecast "
            f"low {f_lo:.1%} (CS-032)",
            "evidence": {"sends": sends, "replies": replies, "wilson95": [round(lo, 4), round(hi, 4)]},
            "expected_effect": "pending first touches move to the next channel in each person's order",
            "cost": "no new accounts; the same healthy capacity",
            "risk": "a real but small improvement on this channel could be missed; re-checked at the "
            "next 200",
            "fallback": "keep the approved plan if the proposal is rejected",
            "test": "one variable at a time, >= 30 sends per arm (CS-029)",
        }
        out["handoffs"] += [
            {"to": "copywriter", "ask": "review_messages", "channel": channel},
            {"to": "analyst", "ask": "review_checkpoint", "channel": channel},
        ]
    elif lo > f_hi:
        out.update(decision="plan", status="above_forecast")
        out["actions"].append("raise_forecast")
    else:
        out.update(decision="plan", status="consistent_with_forecast")
        out["actions"].append("keep_plan")
    if health not in ("ok", "", None):
        out["actions"].append("health_replan")
    return out


def early_read(
    channel: str, contacted: int, replied: int, rng: Mapping[str, float], *, d: Any
) -> dict[str, Any]:
    """What the results so far can and cannot say (CS-028, CS-030, CS-031).

    Below the smallest test size (30) nothing can be read. From 30 up to the 200-send checkpoint it is an
    EARLY READ: the Wilson 95% interval against the forecast range, labelled as early, and it never proposes
    a re-plan (that needs the checkpoint). From 200 it is the checkpoint itself. ``contacted`` is people
    contacted on the channel, the unit the forecast's reply-rate prior is stated in."""
    min_n = int(d.get("test_split.min_sends_per_arm") or 30)
    every = int(d.get("replan.checkpoint_sends_per_channel") or 200)
    if contacted >= every:
        return {**checkpoint(channel, contacted, replied, rng, d=d), "stage": "checkpoint"}
    lo, hi = wilson(replied, contacted)
    f_lo, f_hi = float(rng["low"]), float(rng["high"])
    out: dict[str, Any] = {
        "channel": channel,
        "contacted": contacted,
        "replied": replied,
        "observed_rate": round(replied / contacted, 4) if contacted else None,
        "observed_wilson95": [round(lo, 4), round(hi, 4)] if contacted else None,
        "forecast_range": [f_lo, f_hi],
        "next_step_at": every if contacted >= min_n else min_n,
        "plan_changed": False,
        "actions": [],
    }
    if contacted < min_n:
        out.update(
            stage="too_few",
            status="not_enough_to_read",
            label=f"Too few to read (n = {contacted})",
            text=f"{contacted} people contacted on {channel}: {min_n - contacted} more are needed before an "
            "early read is meaningful.",
        )
        return out
    if hi < f_lo:
        status, words = "below_forecast", "lies wholly below the forecast range"
    elif lo > f_hi:
        status, words = "above_forecast", "lies wholly above the forecast range"
    else:
        status, words = "consistent_with_forecast", "overlaps the forecast range"
    out.update(
        stage="early_read",
        status=status,
        label=f"Early read (n = {contacted})",
        text=f"{replied} of {contacted} replied ({lo:.0%} to {hi:.0%} at 95%), which {words}. This is an "
        f"early read: no re-plan is proposed before {every} people contacted.",
    )
    out["actions"].append("watch")
    return out


def kpi_status(meetings: int, total_cost: float, base_cpm: float, *, d: Any) -> dict[str, Any]:
    """CS-033: insufficient_data < 10 meetings; fail when the Garwood cost-per-meeting interval lies wholly
    outside base +/-25%; pass with >= 62 meetings and the point inside; else inconclusive."""
    band = float(d.get("kpi.band") or 0.25)
    min_any = int(d.get("kpi.min_meetings_any_status") or 10)
    min_pass = int(d.get("kpi.min_meetings_for_pass") or 62)
    lo_band, hi_band = base_cpm * (1 - band), base_cpm * (1 + band)
    point = total_cost / meetings if meetings else None
    m_lo, m_hi = garwood(meetings)
    ci = [total_cost / m_hi if m_hi else None, total_cost / m_lo if m_lo else None]
    if meetings < min_any:
        status = "insufficient_data"
    elif ci[1] is not None and (ci[0] > hi_band or ci[1] < lo_band):
        status = "fail"
    elif meetings >= min_pass and point is not None and lo_band <= point <= hi_band:
        status = "pass"
    else:
        status = "inconclusive"
    return {
        "status": status,
        "meetings": meetings,
        "actual_cpm_usd": r2(point),
        "cpm_ci95_usd": [r2(ci[0]), r2(ci[1])],
        "meetings_ci95": [round(m_lo, 2), round(m_hi, 2)],
        "band_usd": [r2(lo_band), r2(hi_band)],
        "base_cpm_usd": base_cpm,
        "meetings_still_needed": max(0, min_pass - meetings),
    }


# =============================================================================================== tests


def test_split(request: str, segment_size: int, *, d: Any, baseline: float = 0.05) -> dict[str, Any]:
    """CS-029 / CS-030: one variable per test, random within wave and segment, >= 30 per arm, with the
    smallest effect it can detect; underpowered tests are pilots."""
    parts = [p.strip() for p in re.split(r"\band the\b|\band\b(?= the)|;| plus ", request) if p.strip()]
    first = parts[0] if parts else request
    deferred = parts[1:]
    arms = 2
    per_arm = int(segment_size) // arms
    min_arm = int(d.get("test_split.min_sends_per_arm") or 30)
    detect = detectable_rate(baseline, per_arm)
    doubling = sends_per_arm(baseline, baseline * 2)
    pilot = per_arm < doubling
    return {
        "test_split": {
            "variable": re.sub(r"^test\s+", "", first),
            "variables": [re.sub(r"^test\s+", "", first)],
            "arms": ["A", "B"],
            "sends_per_arm": per_arm,
            "assignment": str(
                d.get("test_split.assignment") or "person_random_stratified_by_wave_and_segment"
            ),
            "min_sends_per_arm": min_arm,
            "deferred_variables": deferred,
        },
        "test_split_variables_count": 1,
        "min_sends_per_arm": per_arm,
        "runnable": per_arm >= min_arm,
        "assignment": str(d.get("test_split.assignment") or "person_random_stratified_by_wave_and_segment"),
        "detectable_effect": {
            "baseline": baseline,
            "detectable_rate_at_80pct_power": round(detect, 3),
            "sends_per_arm_for_doubling": math.ceil(doubling),
            "text": f"{per_arm} vs {per_arm} sends from a {baseline:.0%} baseline detects only a rise to "
            f"about {detect:.0%} (power 0.80, alpha 0.05); detecting {baseline:.0%} -> {2 * baseline:.0%} "
            "needs about "
            f"{math.ceil(doubling)} per arm",
        },
        "detectable_effect_stated": True,
        "labelled_pilot": pilot,
        "label": "pilot" if pilot else "test",
    }
