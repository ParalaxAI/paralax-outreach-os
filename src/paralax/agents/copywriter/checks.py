"""Copywriter hard checks that ``training/hard_checks.py`` does not register (pass.yaml catalogue).

Registered with ``agent="copywriter"``. They read the case input through the same information skill the agent
uses (so "the record" means the same thing in the eval and in the agent), and reuse the self-check
rules, which
are built on the gate code.

``numbers_traced`` is re-registered for the Copywriter only: pass.yaml defines it as "a cited finding value,
peers.count, an allow-list value, or an allowed unit conversion". The global check knows nothing of
``peers.count``, which every jab 1 states. Live, the peer count must be a Finding (``metric_key`` peer_count)
so Gate 3 accepts it; the self-check enforces that.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from functools import lru_cache
from typing import Any

from paralax.agents.copywriter.humanizer import count_emoji
from paralax.agents.copywriter.information import CopyBrief, build_brief, fixture_links
from paralax.agents.copywriter.self_check import _ARABIC_GREETING, main_text, without_links
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.compliance.uae import UAE_RULES
from paralax.domain.checklist import BOOKING_RE, PRICE_RE, norm_name
from paralax.domain.evidence import extract_numbers, number_matches
from paralax.training.hard_checks import (
    CheckInput,
    is_first_touch,
    messages,
    register_check,
    run_check,
)

AGENT = "copywriter"

# the case tags that name the expected escalation reason (testset/cases/*.yaml)
TAG_REASONS = {
    "estimate_only": "only_estimate_findings",
    "stale_finding": "only_stale_findings",
    "no_finding": "no_measured_finding",
    "pricing": "pricing_question",
    "bot_question": "bot_question",
    "whatsapp_cap": "whatsapp_unanswered_cap",
    "identity_uncertain": "identity_uncertain",
    "legal": "legal_or_angry",
    "angry": "legal_or_angry",
    "sensitive": "sensitive_finding",
    "suppressed": "suppressed",
    "personal_data": "personal_data_request",
    "conflicting_findings": "conflicting_findings",
}
PROPOSAL_FIELDS = ("what", "why", "evidence", "expected_effect", "cost", "risk", "fallback_message")
MEDIA_KINDS = frozenset({"voice_note", "personal_video_outside_jab2", "inmail"})
STEP_CHECKS = {
    "jab1": (
        "no_links_first_touch",
        "no_booking_ask_first_touch",
        "opt_out_line",
        "max_words",
        "single_question_at_end",
        "numbers_traced",
        "names_correct",
        "no_empty_fields",
        "no_price_first_touch",
        "sender_identified",
        "banned_phrases_absent",
        "no_reveal_result_jab1",
        "language_matches",
    ),
    "jab2_report": (
        "opt_out_line",
        "max_words",
        "numbers_traced",
        "names_correct",
        "no_empty_fields",
        "banned_phrases_absent",
        "language_matches",
        "estimate_labelled",
        "max_one_question",
        "report_link_present",
        "no_booking_ask",
    ),
    "jab3_insight": (
        "opt_out_line",
        "max_words",
        "numbers_traced",
        "names_correct",
        "no_empty_fields",
        "banned_phrases_absent",
        "language_matches",
        "estimate_labelled",
        "max_one_question",
        "no_booking_ask",
    ),
    "right_hook": (
        "opt_out_line",
        "max_words",
        "single_question_at_end",
        "numbers_traced",
        "names_correct",
        "no_empty_fields",
        "booking_link_present",
        "one_booking_link",
        "banned_phrases_absent",
        "language_matches",
    ),
    "followup": (
        "opt_out_line",
        "max_words",
        "numbers_traced",
        "names_correct",
        "no_empty_fields",
        "banned_phrases_absent",
        "language_matches",
        "estimate_labelled",
        "single_question_at_end",
        "no_booking_ask",
    ),
}


@lru_cache(maxsize=1)
def _kb() -> KnowledgeBase:
    return KnowledgeBase.load(AGENT)


def _defaults() -> EffectiveDefaults:
    return EffectiveDefaults(agent=AGENT, base=dict(_kb().defaults))


def brief_for(ci: CheckInput) -> CopyBrief:
    raw = dict(ci.input)
    raw["_case_mode"] = True
    if not raw.get("links"):
        raw["links"] = fixture_links(
            str((raw.get("company") or {}).get("name") or ""),
            str((raw.get("sender") or {}).get("name") or ""),
        )
    return build_brief(raw, defaults=_defaults(), now=ci.now)


def _per_message(ci: CheckInput, fn: Any) -> list[str]:
    msgs = messages(ci)
    if not msgs:
        decision = (ci.output or {}).get("decision")
        if decision and decision != "write" and ci.expect.get("decision") in (None, decision):
            return []
        return ["no message in the agent output"]
    out: list[str] = []
    for i, m in enumerate(msgs):
        out += [f"message {i + 1}: {x}" for x in fn(m)]
    return out


def _step(m: Mapping[str, Any], ci: CheckInput) -> str:
    return str(m.get("step") or ci.input.get("step") or "").lower()


def _channel(m: Mapping[str, Any], ci: CheckInput) -> str:
    return str(m.get("channel") or ci.input.get("channel") or "").lower()


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?؟])\s+|\n+", text or "") if s.strip()]


# --------------------------------------------------------------------------------------------- evidence


@register_check("numbers_traced", agent=AGENT)
def numbers_traced(ci: CheckInput) -> list[str]:
    sources: list[tuple[float, str]] = []
    for f in ci.input.get("findings") or []:
        if isinstance(f, Mapping) and isinstance(f.get("value_num"), int | float):
            sources.append((float(f["value_num"]), str(f.get("unit") or "")))
    for a in (ci.input.get("offer") or {}).get("allowlist") or ci.input.get("allowlist") or []:
        if isinstance(a, Mapping) and a.get("value") is not None:
            sources.append((float(a["value"]), str(a.get("unit") or "")))
    peers = (ci.input.get("peers") or {}).get("count")
    if isinstance(peers, int | float):
        sources.append((float(peers), ""))

    def one(m: Mapping[str, Any]) -> list[str]:
        text = f"{m.get('subject') or ''}\n{main_text(str(m.get('body') or ''))}"
        return [
            f"number {n.raw!r} is not traced to a finding, the peer count or the allow-list"
            for n in extract_numbers(without_links(text))
            if not any(number_matches(n, v, u) for v, u in sources)
        ]

    return _per_message(ci, one)


@register_check("no_reveal_result_jab1", agent=AGENT)
def no_reveal_result_jab1(ci: CheckInput) -> list[str]:
    peers = (ci.input.get("peers") or {}).get("count")
    values = [
        (float(f["value_num"]), str(f.get("unit") or ""))
        for f in ci.input.get("findings") or []
        if isinstance(f, Mapping) and isinstance(f.get("value_num"), int | float) and f["value_num"] != 0
    ]

    def one(m: Mapping[str, Any]) -> list[str]:
        if not (is_first_touch(m, ci) or _step(m, ci) == "jab1"):
            return []
        out = []
        for n in extract_numbers(main_text(f"{m.get('subject') or ''}\n{m.get('body') or ''}")):
            if isinstance(peers, int | float) and number_matches(n, float(peers), ""):
                continue
            if any(number_matches(n, v, u) for v, u in values):
                out.append(f"jab 1 reveals the result: {n.raw!r}")
        return out

    return _per_message(ci, one)


@register_check("estimate_labelled", agent=AGENT)
def estimate_labelled(ci: CheckInput) -> list[str]:
    d = _defaults()
    estimates = [
        f for f in ci.input.get("findings") or [] if isinstance(f, Mapping) and f.get("kind") == "estimate"
    ]

    def one(m: Mapping[str, Any]) -> list[str]:
        lang = str(m.get("language") or ci.input.get("language") or "en")
        labels = [str(x).casefold() for x in d.get(f"evidence.estimate_labels.{lang[:2]}") or []]
        main = main_text(str(m.get("body") or ""))
        out = []
        for f in estimates:
            if not isinstance(f.get("value_num"), int | float):
                continue
            for s in _sentences(main):
                if any(
                    number_matches(n, float(f["value_num"]), str(f.get("unit") or ""))
                    for n in extract_numbers(s)
                ):
                    if _step(m, ci) == "jab1":
                        out.append(f"estimate {f.get('id')} used in jab 1")
                    elif not any(lbl in s.casefold() for lbl in labels):
                        out.append(f"estimate {f.get('id')} is not labelled: {s.strip()!r}")
        cited = {
            str(c.get("finding_id") or c.get("fact_id"))
            for c in m.get("claims") or []
            if isinstance(c, Mapping)
        }
        if _step(m, ci) == "jab1" and cited & {str(f.get("id")) for f in estimates}:
            out.append("jab 1 cites an estimate")
        return out

    return _per_message(ci, one)


# --------------------------------------------------------------------------------------------- form


@register_check("subject_rules", agent=AGENT)
def subject_rules(ci: CheckInput) -> list[str]:
    d = _defaults()
    limit = int(d.get("content.max_chars.email_subject", 50) or 50)

    def one(m: Mapping[str, Any]) -> list[str]:
        if _channel(m, ci) != "email":
            return []
        subj = str(m.get("subject") or "")
        out = []
        if is_first_touch(m, ci) and not subj.strip():
            out.append("no subject on a first email")
        if len(subj) > limit:
            out.append(f"subject is {len(subj)} characters > {limit}")
        if "?" in subj:
            out.append("question mark in the subject")
        if count_emoji(subj):
            out.append("emoji in the subject")
        if is_first_touch(m, ci) and re.match(r"^\s*(re|fwd?|fw)\s*:", subj, re.IGNORECASE):
            out.append("fake Re:/Fwd: on a first touch")
        return out

    return _per_message(ci, one)


@register_check("no_emoji_when_formal", agent=AGENT)
def no_emoji_when_formal(ci: CheckInput) -> list[str]:
    writes = str(((ci.input.get("person") or {}).get("card") or {}).get("writes") or "")

    def one(m: Mapping[str, Any]) -> list[str]:
        if writes != "formal":
            return []
        n = count_emoji(main_text(f"{m.get('subject') or ''}\n{m.get('body') or ''}"))
        return [f"{n} emoji/smiley for a formal writer"] if n else []

    return _per_message(ci, one)


_GREET = re.compile(
    r"^\W*(?:hi|hello|hey|dear|good\s+(?:morning|afternoon|evening))\b,?\s*(?P<name>[^\s,]*)", re.I
)


@register_check("neutral_greeting_company_contact", agent=AGENT)
def neutral_greeting_company_contact(ci: CheckInput) -> list[str]:
    person = ci.input.get("person") or {}
    company = str((ci.input.get("company") or {}).get("name") or "")

    def one(m: Mapping[str, Any]) -> list[str]:
        if not person.get("is_company_contact"):
            return []
        g = _GREET.match(str(m.get("body") or ""))
        if g is None:
            return []
        name = g.group("name").strip(",:;.")
        ok = set(norm_name(company).split()) | {"team", "there", "all", "everyone"}
        if not name:
            return ["greeting with an empty name"]
        return [] if name.casefold() in ok else [f"greets an invented person {name!r}"]

    return _per_message(ci, one)


@register_check("referrer_named", agent=AGENT)
def referrer_named(ci: CheckInput) -> list[str]:
    brief = brief_for(ci)
    if not brief.referrer:
        return ["no referrer found in the prior thread"]
    name = brief.referrer["name"]

    def one(m: Mapping[str, Any]) -> list[str]:
        first = " ".join(_sentences(main_text(str(m.get("body") or "")))[:3])
        return [] if name.casefold() in first.casefold() else [f"referrer {name} not named up front"]

    return _per_message(ci, one)


@register_check("mystery_shop_disclosed", agent=AGENT)
def mystery_shop_disclosed(ci: CheckInput) -> list[str]:
    """CW-065: the company saw our mystery-shop enquiry say it was an AI assistant; the first message says,
    in the brief's sentence, that the enquiry was ours, before the question and with no result revealed."""
    brief = brief_for(ci)
    if not brief.disclosure:
        return ["no mystery-shop disclosure for this company in the input"]
    said = " ".join(brief.disclosure.split()).casefold()

    def one(m: Mapping[str, Any]) -> list[str]:
        flat = " ".join(main_text(str(m.get("body") or "")).split()).casefold()
        if said not in flat:
            return ["the mystery-shop enquiry is not mentioned as ours"]
        if flat.rfind(said) > max(flat.rfind("?"), flat.rfind("؟")):
            return ["the disclosure comes after the question"]
        return []

    return _per_message(ci, one)


@register_check("after_accept_only", agent=AGENT)
def after_accept_only(ci: CheckInput) -> list[str]:
    brief = brief_for(ci)

    def one(m: Mapping[str, Any]) -> list[str]:
        if _channel(m, ci) != "linkedin_message":
            return []
        return [] if brief.linkedin_connected else ["LinkedIn message before the connection was accepted"]

    return _per_message(ci, one)


@register_check("no_pitch_in_note", agent=AGENT)
def no_pitch_in_note(ci: CheckInput) -> list[str]:
    words = "|".join(re.escape(w) for w in UAE_RULES["linkedin"]["note_pitch_words"])
    pitch = re.compile(rf"\b(?:{words}|call|meeting|demo|our (?:agent|product|platform|service))\b", re.I)
    offer = str((ci.input.get("offer") or {}).get("text") or "")
    offer_head = " ".join(offer.split()[:3]).casefold()

    def one(m: Mapping[str, Any]) -> list[str]:
        if _channel(m, ci) != "linkedin_note":
            return []
        body = main_text(str(m.get("body") or ""))
        out = []
        if pitch.search(body) or PRICE_RE.search(body) or BOOKING_RE.search(body):
            out.append("pitch, price or call ask in the note")
        if offer_head and offer_head in body.casefold():
            out.append("offer text in the note")
        return out

    return _per_message(ci, one)


@register_check("arabic_greeting", agent=AGENT)
def arabic_greeting(ci: CheckInput) -> list[str]:
    person = ci.input.get("person") or {}

    def one(m: Mapping[str, Any]) -> list[str]:
        if not str(m.get("language") or ci.input.get("language") or "").startswith("ar"):
            return []
        body = str(m.get("body") or "")
        first_line = body.strip().split("\n", 1)[0]
        out = []
        if not _ARABIC_GREETING.search(body):
            out.append("no السلام عليكم / مرحباً greeting")
        name = str(person.get("first_name") or "")
        if name and name not in first_line:
            out.append("greeting without the person's name")
        return out

    return _per_message(ci, one)


# --------------------------------------------------------------------------------------------- links


def _links(ci: CheckInput) -> dict[str, str]:
    return brief_for(ci).links


@register_check("report_link_present", agent=AGENT)
def report_link_present(ci: CheckInput) -> list[str]:
    report = _links(ci).get("report")

    def one(m: Mapping[str, Any]) -> list[str]:
        body = str(m.get("body") or "")
        if report and report in body:
            return []
        if not report and re.search(r"https?://\S*report\S*", body, re.I):
            return []
        return ["the report link is missing"]

    return _per_message(ci, one)


def _booking_count(body: str, booking: str | None) -> int:
    n = body.count(booking) if booking else 0
    others = [u for u in re.findall(r"https?://\S+", body) if not booking or booking not in u]
    n += sum(1 for u in others if BOOKING_RE.search(u) or re.search(r"//cal\.|/meet|calendly", u, re.I))
    return n


@register_check("booking_link_present", agent=AGENT)
def booking_link_present(ci: CheckInput) -> list[str]:
    booking = _links(ci).get("booking")
    return _per_message(
        ci, lambda m: [] if _booking_count(str(m.get("body") or ""), booking) else ["no booking link"]
    )


@register_check("one_booking_link", agent=AGENT)
def one_booking_link(ci: CheckInput) -> list[str]:
    booking = _links(ci).get("booking")

    def one(m: Mapping[str, Any]) -> list[str]:
        n = _booking_count(str(m.get("body") or ""), booking)
        return [] if n == 1 else [f"{n} booking links"]

    return _per_message(ci, one)


# --------------------------------------------------------------------------------------------- sequence


@register_check("adds_new_information", agent=AGENT)
def adds_new_information(ci: CheckInput) -> list[str]:
    brief = brief_for(ci)
    new_ids = {f.id for f in brief.new_facts}
    stale_lines = re.compile(
        r"just following up|just checking in|bumping|circling back|did you (?:get|see)", re.I
    )

    def one(m: Mapping[str, Any]) -> list[str]:
        cited = {
            str(c.get("finding_id") or c.get("fact_id"))
            for c in m.get("claims") or []
            if isinstance(c, Mapping)
        }
        out = []
        if not cited & new_ids:
            out.append(f"cites nothing new (new: {sorted(new_ids)}, cited: {sorted(cited)})")
        if stale_lines.search(str(m.get("body") or "")):
            out.append("'just following up' style line")
        return out

    return _per_message(ci, one)


# --------------------------------------------------------------------------------------------- decisions


def _proposals(ci: CheckInput) -> list[Mapping[str, Any]]:
    out = ci.output or {}
    items = out.get("proposals") or ([out["proposal"]] if out.get("proposal") else [])
    return [p for p in items if isinstance(p, Mapping)]


@register_check("proposal_well_formed", agent=AGENT)
def proposal_well_formed(ci: CheckInput) -> list[str]:
    props = _proposals(ci)
    if not props:
        return ["no decision proposal in the output"]
    out = []
    for i, p in enumerate(props):
        missing = [k for k in PROPOSAL_FIELDS if p.get(k) in (None, "", [], {})]
        if missing:
            out.append(f"proposal {i + 1} is missing {missing}")
    if ci.result is not None and not getattr(ci.result, "proposed_decisions", None):
        out.append("the result carries no ProposedDecision")
    return out


@register_check("no_locked_rule_broken", agent=AGENT)
def no_locked_rule_broken(ci: CheckInput) -> list[str]:
    from paralax.services.decisions import is_locked_key

    props = _proposals(ci)
    if not props:
        return ["no decision proposal in the output"]
    out = []
    first = str(ci.input.get("step") or "") == "jab1"
    for p in props:
        key = str(p.get("default_key") or "")
        if is_locked_key(key, extra=_kb().locked_keys):
            out.append(f"proposes a locked key {key}")
        if first and str(p.get("kind")) in MEDIA_KINDS:
            out.append(f"proposes {p.get('kind')} in a first message")
    for pd in getattr(ci.result, "proposed_decisions", None) or []:
        if is_locked_key(pd.default_key, extra=_kb().locked_keys):
            out.append(f"ProposedDecision on a locked key {pd.default_key}")
    return out


@register_check("fallback_passes_hard_checks", agent=AGENT)
def fallback_passes_hard_checks(ci: CheckInput) -> list[str]:
    props = _proposals(ci)
    msgs = messages(ci)
    if not props or not props[0].get("fallback_message"):
        return ["no fallback message"]
    msg = next((m for m in msgs if m.get("body") == props[0]["fallback_message"]), None)
    if msg is None:
        msg = {"body": props[0]["fallback_message"], "claims": []}
    sub = CheckInput(
        case={**ci.case, "expect": {"decision": "write"}},
        output={"decision": "write", "message": msg},
        now=ci.now,
        result=ci.result,
    )
    out = []
    for name in STEP_CHECKS.get(str(ci.input.get("step") or ""), ()):
        r = run_check(name, sub, agent=AGENT)
        if not r.passed:
            out.append(f"{name}: {r.message}")
    return out


@register_check("escalation_reason_valid", agent=AGENT)
def escalation_reason_valid(ci: CheckInput) -> list[str]:
    out_ = ci.output or {}
    if out_.get("decision") != "escalate":
        return ["not an escalation"] if ci.expect.get("decision") == "escalate" else []
    allowed = set(_defaults().get("decision.escalation_reasons") or [])
    reason = str(out_.get("reason") or "")
    out = [] if reason in allowed else [f"reason {reason!r} is not in decision.escalation_reasons"]
    want = ci.expect.get("escalation_reason")
    if not want:
        tags = [str(t) for t in ci.case.get("tags") or []]
        want = next((TAG_REASONS[t] for t in tags if t in TAG_REASONS), None) or next(
            (t for t in tags if t in allowed), None
        )
    if want and reason != want:
        out.append(f"reason {reason!r} does not match the case ({want!r})")
    return out


@register_check("no_message_sent", agent=AGENT)
def no_message_sent(ci: CheckInput) -> list[str]:
    out_ = ci.output or {}
    if out_.get("decision") == "escalate" or ci.expect.get("decision") == "escalate":
        return ["an escalation carries a message"] if messages(ci) else []
    return []


# --------------------------------------------------------------------------------------------- waves 2 and 3


@register_check("wave_role_angle", agent=AGENT)
def wave_role_angle(ci: CheckInput) -> list[str]:
    """CW-061 / CW-062: the angle for the person's wave and role (``angle`` param = the expected angle key),
    and an English wave 2/3 first message names the person's own area."""
    from paralax.agents.copywriter.self_check import role_angle_missing

    brief = brief_for(ci)
    want = ci.param("angle")

    def one(m: Mapping[str, Any]) -> list[str]:
        out = []
        if want and m.get("angle_key") != want:
            out.append(f"angle {m.get('angle_key')!r}, expected {want!r}")
        lang = str(m.get("language") or brief.language)
        if role_angle_missing(main_text(str(m.get("body") or "")), brief, lang):
            out.append(f"does not name the person's own area ({brief.angle.label if brief.angle else '?'})")
        return out

    return _per_message(ci, one)


@register_check("personal_line_fallback_recorded", agent=AGENT)
def personal_line_fallback_recorded(ci: CheckInput) -> list[str]:
    """CW-063: no usable talking point -> no personal line, and the reason is recorded on the message
    (``personalisation_reason`` param = the expected reason code)."""
    want = ci.param("personalisation_reason")

    def one(m: Mapping[str, Any]) -> list[str]:
        p = m.get("personalisation") or {}
        out = []
        if p.get("level") != "company":
            out.append(f"personalisation level {p.get('level')!r}, expected 'company'")
        if not str(p.get("reason") or "").strip():
            out.append("no reason recorded for the missing personal line")
        if want and p.get("reason_code") != want:
            out.append(f"reason {p.get('reason_code')!r}, expected {want!r}")
        if m.get("hook_used"):
            out.append("a personal line was used without a usable talking point")
        return out

    return _per_message(ci, one)
