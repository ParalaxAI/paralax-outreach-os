"""Self-check: the SAME checks the send gates run, before a message is handed over.

* Gate 6 content: ``domain.checklist.locked_content_blocks`` and ``default_content_blocks`` with the current
  approved policies (``ctx.defaults.policies``), exactly as ``orchestrator.gates.content`` builds them.
* Gate 3 evidence: ``domain.evidence.check_evidence`` over the claims, the cited findings and the allow-list.
* Gate 8 compliance (content part): the country pack's ``check_outbound`` (opt-out lines, sender
  identification, LinkedIn-note rules), minus the parts that belong to scheduling and accounts.
* The playbook's deterministic rules on top (``copy:*`` reasons): word and character limits from the effective
  defaults, questions per step, links per step, no result revealed in jab 1, estimates labelled, banned
  phrases
  and AI tells, emoji for formal writers, subject rules, language, greeting, referrer, "adds something new",
  and the stricter KB uniqueness rule (token Jaccard < 0.6 and a different opening line).

Every reason is a short code; ``explain`` turns it into the instruction the rewrite gets.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from types import SimpleNamespace
from typing import Any

from paralax.agents.copywriter.humanizer import banned_terms, count_emoji, find_banned, has_markup
from paralax.agents.copywriter.information import PEERS_ID, CopyBrief, Fact
from paralax.agents.defaults import EffectiveDefaults
from paralax.compliance.base import get_pack
from paralax.domain import checklist
from paralax.domain.checklist import BOOKING_RE, LINK_RE, ContentContext, norm_name, word_count
from paralax.domain.evidence import check_evidence, extract_numbers, number_matches
from paralax.domain.optout import has_arabic_text, strip_opt_out

JACCARD_MAX = 0.6
_ARABIC_GREETING = re.compile(r"^\s*(السلام عليكم|مرحب|أهلا|اهلا|أهلاً|صباح الخير|مساء الخير)")
_TIME_GREETING = re.compile(r"\bgood\s+(morning|afternoon|evening)\b", re.IGNORECASE)
_ARABIC_INDIC = re.compile("[٠-٩۰-۹]")
_EMPTY_MARKERS = re.compile(r"(?<!\w)(?:n/a|\[name\]|\[company\])(?!\w)|\s,\s|,\s*,", re.IGNORECASE)
_URL = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
# CW-069 (P8): two asks joined in the closing sentence ("... and should I send it?")
_DOUBLE_ASK = re.compile(
    r"\b(?:and|or)\s+(?:should|could|shall|would|can|may)\s+(?:i|we|you)\b", re.IGNORECASE
)
# P5: an absent feature told as a deficit
_CRITICISM = re.compile(
    r"\byou (?:don'?t|do not) (?:have|offer)\b|\byou have no\b|\b(?:lacks?|lacking|missing)\b"
    r"|\bthere(?:'s| is) no (?:live chat|chat|form|booking|way)\b",
    re.IGNORECASE,
)
# CW-069: everyday words that may repeat without sounding like a template
_COMMON = frozenset(
    {"their", "there", "which", "about", "would", "could", "where", "these", "those", "other", "today"}
)
_STOP_LINE = re.compile(r"\b(?:reply|text|send|type)\s+\"?stop\b|للإلغاء|أرسل\s+stop", re.IGNORECASE)
_PACK_REASONS = (
    "compliance:missing_opt_out",
    "compliance:missing_arabic_opt_out",
    "compliance:opt_out_not_text_only",
    "compliance:sender_not_identified",
    "compliance:whatsapp_first_touch_not_text_only",
    "compliance:linkedin_note_link",
    "compliance:linkedin_note_pitch",
    "compliance:linkedin_note_too_long",
    "compliance:channel_not_supported",
)
QUESTION_EXACTLY_ONE = ("jab1", "followup", "right_hook")


# --------------------------------------------------------------------------------------------- helpers


def _f(m: Mapping[str, Any], key: str, default: Any = "") -> Any:
    v = m.get(key)
    return default if v is None else v


def main_text(body: str) -> str:
    """The body without the opt-out lines."""
    return strip_opt_out(body or "")


def without_links(text: str) -> str:
    return _URL.sub(" ", text or "")


def is_reply_context(brief: CopyBrief) -> bool:
    """What the Copywriter flags as ``gate_results.is_reply`` for the gate: a message written after the
    person has replied (jab 2, jab 3, right hook, replied-then-quiet nudges)."""
    return brief.has_reply and brief.step != "jab1" and brief.channel != "linkedin_note"


def gate_claims(msg: Mapping[str, Any]) -> list[SimpleNamespace]:
    out = []
    for c in msg.get("claims") or []:
        out.append(
            SimpleNamespace(
                about=str(_f(c, "about", "prospect")),
                claim_text=str(_f(c, "claim_text")),
                finding_id=c.get("finding_id") or (PEERS_ID if c.get("fact_id") == PEERS_ID else None),
            )
        )
    return out


def cited_facts(msg: Mapping[str, Any], brief: CopyBrief) -> list[Fact]:
    out = []
    for c in msg.get("claims") or []:
        f = brief.fact(c.get("fact_id") or c.get("finding_id"))
        if f is not None and f not in out:
            out.append(f)
    return out


def content_context(msg: Mapping[str, Any], brief: CopyBrief, now: datetime) -> ContentContext:
    """Built like ``orchestrator.gates.content.build_content_context``."""
    from paralax.domain.evidence import finding_problems

    measured = 0
    for c in gate_claims(msg):
        if c.about == "offer" or not c.finding_id:
            continue
        f = brief.findings_by_id().get(c.finding_id)
        if f is None or f.kind != "measured" or not f.usable:
            continue
        if not finding_problems(f, company_id=brief.company_id, person_id=brief.person_id, now=now):
            measured += 1
    return ContentContext(
        body=str(_f(msg, "body")),
        subject=str(_f(msg, "subject")),
        channel=brief.gate_channel,
        is_first_touch=brief.is_first_touch,
        is_reply=is_reply_context(brief),
        recipient_first_name=brief.first_name or None,
        company_name=brief.company_name,
        other_company_names=list(brief.other_company_names),
        cited_measured_count=measured,
        prior_texts_same_company=list(brief.other_messages),
        attachments=list(msg.get("attachments") or []),
        offer_led=brief.offer_led,
    )


# --------------------------------------------------------------------------------------------- gates


def gate_content(
    msg: Mapping[str, Any], brief: CopyBrief, defaults: EffectiveDefaults, now: datetime
) -> list[str]:
    cc = content_context(msg, brief, now)
    return checklist.locked_content_blocks(cc) + checklist.default_content_blocks(cc, defaults.policies)


def gate_evidence(msg: Mapping[str, Any], brief: CopyBrief, now: datetime) -> list[str]:
    subject, body = str(_f(msg, "subject")), str(_f(msg, "body"))
    text = f"{subject}\n{body}" if subject else body
    allow = [SimpleNamespace(value=a["value"], unit=a["unit"]) for a in brief.allowlist]
    names = [brief.company_name, norm_name(brief.company_name)]
    if brief.first_name and not brief.is_company_contact:
        names.append(brief.first_name)
    out = check_evidence(
        text,
        gate_claims(msg),
        brief.findings_by_id(),
        allow,
        company_id=brief.company_id,
        person_id=brief.person_id,
        now=now,
        prospect_names=names,
    )
    for f in cited_facts(msg, brief):
        for p in f.problems:
            code = {
                "stale": "evidence:finding_stale",
                "superseded": "evidence:finding_superseded",
                "sensitive": "copy:sensitive_finding_used",
                "estimate_in_jab1": "copy:estimate_in_jab1",
                "unsourced": "evidence:finding_unsourced",
                "undated": "evidence:finding_no_observed_at",
                "future_dated": "evidence:finding_future_dated",
            }.get(p, f"copy:unusable_finding:{p}")
            if code not in out:
                out.append(code)
    return out


def gate_compliance(msg: Mapping[str, Any], brief: CopyBrief, now: datetime) -> list[str]:
    pack = get_pack(brief.country or "AE")
    if pack is None:
        return [f"compliance:no_pack:{brief.country}"]
    ctx = SimpleNamespace(
        message=SimpleNamespace(
            body=str(_f(msg, "body")), channel=brief.gate_channel, language=str(_f(msg, "language", "en"))
        ),
        contact_point=SimpleNamespace(publicly_listed=True),  # verified by the Contact Finder, not here
        sending_account=SimpleNamespace(display_name="", config={}, platform_limit={}),
        now=now,
        is_first_touch=brief.is_first_touch,
        is_reply=is_reply_context(brief),
        attachments=list(msg.get("attachments") or []),
        recipients=[],
        prior_outbound_to_lead=[],
        last_inbound_at=None,
        linkedin_connected=True,
        linkedin_kind="connection_note" if brief.channel == "linkedin_note" else "message",
        linkedin_invites_today=None,
        linkedin_invites_week=None,
        policies={},
    )
    return [r for r in pack.check_outbound(ctx) if r in _PACK_REASONS]


# --------------------------------------------------------------------------------------------- playbook rules


def _questions(text: str) -> list[int]:
    return [m.start() for m in re.finditer(r"[?؟]", without_links(text))]


def _first_sentence_after_greeting(body: str, names: Sequence[str]) -> str:
    text = main_text(body)
    sents = [s.strip() for s in re.split(r"(?<=[.!?؟])\s+|\n+", text) if s.strip()]
    for s in sents:
        low = s.casefold()
        if (
            re.match(r"^(hi|hello|hey|dear|good\s+\w+|salam|marhaba|السلام|مرحب|أهلا)\b", low)
            and word_count(s) <= 9
        ):
            continue
        if re.match(r"^\w+\s+from\s+paralax\b", low) or word_count(s) <= 2:
            continue
        for n in names:
            if n:
                low = low.replace(n.casefold(), " ")
        return re.sub(r"[^\w؀-ۿ]+", " ", low).strip()
    return ""


def tokens(text: str) -> set[str]:
    return set(re.findall(r"[\w؀-ۿ]+", main_text(text).casefold()))


def jaccard(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def kb_rules(msg: Mapping[str, Any], brief: CopyBrief, defaults: EffectiveDefaults) -> list[str]:
    out: list[str] = []
    body, subject = str(_f(msg, "body")), str(_f(msg, "subject"))
    lang = str(_f(msg, "language", "en"))
    main = main_text(body)
    lim = brief.limits
    pack = get_pack(brief.country or "AE")

    # CW-024: the opt-out line(s), exactly, last, when the pack requires one; when the owner has switched
    # it off (16 Nov 2026), a message must not carry one either
    if pack is not None:
        lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
        en, ar = pack.opt_out_line("en"), pack.opt_out_line("ar")
        if pack.opt_out_required():
            want_last = ar if lang.startswith("ar") else en
            if not lines or lines[-1] != want_last:
                out.append("copy:opt_out_not_last_line")
            if not lang.startswith("ar") and en not in lines:
                out.append("copy:opt_out_missing_en")
        elif any(ln in (en, ar) or _STOP_LINE.search(ln) for ln in lines):
            out.append("copy:opt_out_line_present")

    # CW-051 / HU-002..HU-004 / CW-032
    for p in find_banned(f"{subject}\n{main}", banned_terms(defaults)):
        out.append(f"copy:banned_phrase:{p}")
    if main.count("—") > int(defaults.get("humanizer.max_em_dashes", 0) or 0):
        out.append("copy:em_dash")
    if main.count("!") > int(defaults.get("humanizer.max_exclamations", 1) or 0):
        out.append("copy:too_many_exclamations")
    if brief.writes == "formal" and count_emoji(f"{subject}\n{main}"):
        out.append("copy:emoji_for_formal_writer")
    elif count_emoji(main) > int(defaults.get("humanizer.max_emoji", 1) or 0):
        out.append("copy:too_many_emoji")
    if has_markup(main) and not defaults.get("content.allow_lists_or_markup", False):
        out.append("copy:list_or_markup")

    # CW-069 (P8, owner 30 Nov 2026): what makes a message read as a system, not a person, beyond vocabulary
    robotic = [str(x) for x in defaults.get("humanizer.robotic_phrases") or []]
    for p in find_banned(f"{subject}\n{main}", robotic):
        out.append(f"copy:robotic_phrase:{p}")
    sentences = [x for x in re.split(r"(?<=[.?!])\s+", main.strip()) if x.strip()]
    if sentences and _DOUBLE_ASK.search(sentences[-1]):
        out.append("copy:double_ask")
    names = tokens(
        " ".join(
            [
                brief.company_name,
                brief.peer_label,
                brief.sender_name,
                brief.sender_company,
                brief.sender_signature,
                brief.first_name,
                "paralax",
            ]
        )
    )
    counts: dict[str, int] = {}
    for w in re.findall(r"[A-Za-z]{5,}", without_links(main).lower()):
        if w not in names and w not in _COMMON:
            counts[w] = counts.get(w, 0) + 1
    if brief.is_first_touch and any(n >= 4 for n in counts.values()):  # a template-like loop, not a word
        out.append("copy:repeated_word")
    # P5: an absent feature may be told only as "the only way we found", never as a deficit
    if brief.is_first_touch and _CRITICISM.search(main):
        out.append("copy:reads_as_criticism")
    # CW-066: two people at one company never get the same shape
    structure = str(_f(msg, "structure", "") or "")
    if structure and structure in brief.structures_used:
        out.append("copy:same_structure_as_colleague")
    if _EMPTY_MARKERS.search(main):
        out.append("copy:empty_field")
    if _ARABIC_INDIC.search(main) and defaults.get("language.arabic_digits", "western") == "western":
        out.append("copy:arabic_indic_digits")

    # CW-027 / CW-054: limits
    if word_count(without_links(main)) >= lim["max_words"] and brief.channel != "linkedin_note":
        out.append("copy:too_many_words")
    if brief.channel == "linkedin_note" and len(body) > lim["max_chars_note"]:
        out.append("copy:note_too_long")

    # CW-026: subject
    if brief.channel == "email":
        if brief.is_first_touch and not subject.strip():
            out.append("copy:subject_missing")
        if len(subject) > lim["max_chars_subject"]:
            out.append("copy:subject_too_long")
        if "?" in subject and not defaults.get("subject.allow_question_mark", False):
            out.append("copy:subject_question_mark")
        if count_emoji(subject) and not defaults.get("subject.allow_emoji", False):
            out.append("copy:subject_emoji")
        if brief.is_first_touch and re.match(r"^\s*(re|fwd?|fw)\s*:", subject, re.IGNORECASE):
            out.append("copy:subject_fake_reply")
    elif subject.strip():
        out.append("copy:subject_on_chat")

    # CW-023: questions per step
    qs = _questions(main)
    exactly_one = brief.step in QUESTION_EXACTLY_ONE and brief.channel != "linkedin_note"
    if exactly_one and lim["single_question"] and not (brief.offer_led and not qs):
        # CW-070: an offer-led first message may end without a question ('Happy to demo.')
        if len(qs) != 1:
            out.append("copy:not_exactly_one_question")
        else:
            after = without_links(main)[qs[0] + 1 :]
            if word_count(after) > 5:
                out.append("copy:question_not_at_end")
    elif len(qs) > 1:
        out.append("copy:more_than_one_question")

    # CW-021 / CW-013 / CW-015 / CW-043: links and asks per step
    links_known = brief.links
    if (brief.step == "jab1" or not brief.has_reply) and LINK_RE.search(f"{subject}\n{main}"):
        out.append("copy:link_before_reply")
    if brief.step == "jab2_report":
        if links_known.get("report") and links_known["report"] not in main:
            out.append("copy:report_link_missing")
        if lim["include_video"] and links_known.get("video") and links_known["video"] not in main:
            out.append("copy:video_link_missing")
    booking = links_known.get("booking") or ""
    if brief.step == "right_hook":
        n = main.count(booking) if booking else 0
        if n < 1:
            out.append("copy:booking_link_missing")
        elif n > lim["booking_links"]:
            out.append("copy:too_many_booking_links")
    elif BOOKING_RE.search(main) or (booking and booking in main):
        out.append("copy:booking_ask_before_right_hook")

    # CW-012: tease the result in jab 1
    if brief.step == "jab1" and not lim["reveal_result_in_jab1"]:
        valued = [f for f in brief.facts if f.value not in (None, 0)]
        for n in extract_numbers(f"{subject}\n{main}"):
            if brief.peers is not None and number_matches(n, brief.peers.value, ""):
                continue
            if any(number_matches(n, f.value, f.unit) for f in valued):
                out.append("copy:result_revealed_jab1")
                break

    # CW-006: a later-wave first touch must address this person's own area, even when the measured
    # proof is a different finding. Citing only the proof loses the role-specific reason to write.
    if (
        brief.step == "jab1"
        and not brief.offer_led
        and brief.wave >= 2
        and brief.headline is not None
        and brief.proof is not None
        and brief.headline.id != brief.proof.id
        and brief.headline.id not in {f.id for f in cited_facts(msg, brief)}
    ):
        out.append("copy:headline_not_cited")

    # CW-047: estimates labelled in the claim's sentence; never in jab 1
    labels = defaults.get(f"evidence.estimate_labels.{'ar' if lang.startswith('ar') else 'en'}") or []
    for c in msg.get("claims") or []:
        f = brief.fact(c.get("fact_id") or c.get("finding_id"))
        if f is None:
            if c.get("fact_id") or c.get("finding_id"):
                out.append(f"copy:claim_unknown_fact:{c.get('fact_id') or c.get('finding_id')}")
            continue
        if f.kind == "estimate":
            if brief.step == "jab1" and not lim["allow_estimates_in_jab1"]:
                out.append("copy:estimate_in_jab1")
            sentence = _sentence_with(main, str(_f(c, "claim_text")))
            if not any(str(lbl).casefold() in sentence.casefold() for lbl in labels):
                out.append("copy:estimate_unlabelled")

    # CW-057 / CW-058 / CW-025: greeting and sender
    if lang.startswith("ar") and brief.channel != "linkedin_note" and not _ARABIC_GREETING.search(main):
        out.append("copy:arabic_greeting_missing")
    if _TIME_GREETING.search(main):
        out.append("copy:time_of_day_greeting")
    if (
        brief.sender_name
        and not lang.startswith("ar")
        and brief.channel != "linkedin_note"
        and not re.search(rf"(?<!\w){re.escape(brief.sender_name)}(?!\w)", main)
    ):
        out.append("copy:sender_name_missing")

    # CW-018 / CW-056: language
    if lang != brief.language:
        out.append("copy:language_mismatch")
    elif lang.startswith("ar") and not has_arabic_text(main):
        out.append("copy:language_mismatch")
    elif lang.startswith("en") and has_arabic_text(main):
        out.append("copy:language_mismatch")

    # CW-009: referrer first
    if brief.referrer and brief.referrer.get("name"):
        first_two = " ".join(re.split(r"(?<=[.!?؟])\s+|\n+", main)[:3])
        if brief.referrer["name"].casefold() not in first_two.casefold():
            out.append("copy:referrer_not_named")

    # CW-065: the mystery-shop disclosure sentence, verbatim, before the closing question
    if brief.disclosure:
        said = " ".join(brief.disclosure.split()).casefold()
        flat = " ".join(main.split()).casefold()
        if said not in flat:
            out.append("copy:disclosure_missing")
        elif flat.rfind(said) > max(flat.rfind("?"), flat.rfind("؟")):
            out.append("copy:disclosure_after_question")

    # CW-016: every follow-up adds something new (unless it is the close-out)
    if brief.step == "followup" and not brief.closeout:
        new_ids = {f.id for f in brief.new_facts}
        if not {f.id for f in cited_facts(msg, brief)} & new_ids:
            out.append("copy:nothing_new")

    # CW-005 / CW-008: one sourced hook from the card, none for a company inbox
    hook_used = msg.get("hook_used")
    if hook_used:
        if brief.is_company_contact:
            out.append("copy:hook_for_company_contact")
        elif hook_used not in {h.source_url for h in brief.hooks if h.usable}:
            out.append("copy:hook_not_on_card")
        elif brief.hook_fact is not None and hook_used == brief.hook.source_url:
            # a personal line is a claim about the prospect: it must cite the hook's backing record
            cited = {c.get("finding_id") for c in msg.get("claims") or [] if c.get("about") != "offer"}
            if brief.hook_fact.finding_id not in cited:
                out.append("copy:hook_not_cited")

    # CW-061 / CW-062: a wave 2 or 3 first message is visibly about the person's own area (never the owner's)
    if role_angle_missing(main, brief, lang):
        out.append("copy:role_angle_missing")

    # CW-063: no personal line when the brief has no usable talking point
    if brief.hook is None and hook_used and not brief.is_company_contact:
        out.append("copy:personal_line_without_talking_point")

    # CW-007 (KB form): different from every colleague's message
    names = [brief.first_name, brief.company_name]
    mine = _first_sentence_after_greeting(body, names)
    for other in brief.other_messages:
        if jaccard(body, other) >= JACCARD_MAX:
            out.append("copy:too_similar_to_colleague")
            break
        theirs = _first_sentence_after_greeting(other, names)
        if mine and mine == theirs:
            out.append("copy:same_opening_as_colleague")
            break
    return list(dict.fromkeys(out))


def role_angle_missing(main: str, brief: CopyBrief, lang: str) -> bool:
    """CW-061 / CW-062: an English wave 2/3 jab 1 names at least one of the role angle's area terms."""
    a = brief.angle
    if (
        a is None
        or a.wave < 2
        or brief.step != "jab1"
        or brief.is_company_contact
        or lang.startswith("ar")
        or not a.area_terms
    ):
        return False
    low = main.casefold()
    return not any(
        re.search(rf"(?<![\w]){re.escape(t.casefold())}(?![\w])", low) for t in a.area_terms if t.strip()
    )


def _sentence_with(text: str, fragment: str) -> str:
    frag = re.sub(r"\s+", " ", fragment).strip().casefold()
    for s in re.split(r"(?<=[.!?؟])\s+|\n+", text):
        if frag and frag[:30] in re.sub(r"\s+", " ", s).casefold():
            return s
    return fragment


# --------------------------------------------------------------------------------------------- entry points


def check(
    msg: Mapping[str, Any], brief: CopyBrief, *, defaults: EffectiveDefaults, now: datetime
) -> list[str]:
    """Every reason this message would be blocked or rejected (empty = hand it over)."""
    reasons = (
        gate_content(msg, brief, defaults, now)
        + gate_evidence(msg, brief, now)
        + gate_compliance(msg, brief, now)
        + kb_rules(msg, brief, defaults)
    )
    return list(dict.fromkeys(reasons))


_EXPLAIN = {
    "content:link_in_first_message": "Message 1 has no link, URL or domain, not even in a signature.",
    "compliance:sender_name_missing": "Sign off with the sender's first name from the brief.",
    "content:booking_ask_in_first_message": "Message 1 must not ask for a call, meeting or time slot.",
    "content:no_measured_finding": "Cite the proof fact (a measured finding) in a claim.",
    "content:recipient_name_missing": "Use the person's first name exactly as on the card.",
    "content:wrong_recipient_name": "Put the first name (or '<company> team') right after the greeting.",
    "content:company_name_missing": "Name the company exactly as the record has it (full name).",
    "content:other_company_named": "Do not name any other company.",
    "content:too_similar_to_company_message": "Rewrite: too close to a colleague's message.",
    "content:empty_template_field": "Remove placeholders such as <...>, {...} or [name].",
    "content:not_exactly_one_question": "Ask exactly one question.",
    "content:question_not_at_end": "The question must be the last sentence (before the sign-off).",
    "copy:not_exactly_one_question": "Ask exactly one question.",
    "copy:question_not_at_end": "The question must be the last sentence (before the sign-off).",
    "copy:more_than_one_question": "At most one question in this step.",
    "copy:result_revealed_jab1": "Jab 1 teases: no finding value (time, count, rank), peer count only.",
    "copy:headline_not_cited": (
        "Mention the role-specific headline topic and cite its finding id; "
        "also keep the measured proof claim."
    ),
    "copy:link_before_reply": "No links until the person has replied.",
    "copy:booking_ask_before_right_hook": "No booking link or meeting ask before the right hook.",
    "copy:booking_link_missing": "Include the booking link exactly once.",
    "copy:report_link_missing": "Include the report link.",
    "copy:video_link_missing": "Include the walkthrough video link.",
    "copy:too_many_words": "Shorten: stay under the word limit.",
    "copy:note_too_long": "Shorten the connection note to the character limit.",
    "copy:opt_out_line_present": "Remove the opt-out / STOP line: a message reads as a person writing.",
    "copy:estimate_unlabelled": "Label the estimate in the same sentence (e.g. 'by our estimate').",
    "copy:nothing_new": "A follow-up must cite a finding not used before.",
    "copy:referrer_not_named": "Open by naming who referred us, using only their words.",
    "copy:disclosure_missing": "Say the brief's disclosure sentence, as given, right after the greeting.",
    "copy:disclosure_after_question": "Move the disclosure sentence up, before the question.",
    "copy:sender_name_missing": "Say who is writing: the sender's first name and Paralax.",
    "copy:hook_not_cited": "Cite the personal line: a claim with fact_id 'hook' and its sentence verbatim.",
    "copy:too_similar_to_colleague": "Change the angle, hook and opening: a colleague got a similar message.",
    "copy:same_opening_as_colleague": "Use a different opening line from the colleague's message.",
    "copy:emoji_for_formal_writer": "No emoji or smiley for a formal writer.",
    "copy:time_of_day_greeting": "No time-of-day greeting (the send slot is not fixed): use 'Hi' or 'Hello'.",
    "copy:arabic_greeting_missing": "Open the Arabic message with السلام عليكم or مرحباً plus the title/name.",
    "copy:subject_missing": "Write a subject (company vs peer count).",
    "copy:subject_too_long": "Shorten the subject.",
    "copy:language_mismatch": "Write in the person's language only.",
    "copy:role_angle_missing": (
        "Write the angle for this person's role (see Angle): name their own area in plain words, not the "
        "owner's rank angle."
    ),
    "copy:personal_line_without_talking_point": (
        "There is no usable talking point: remove the personal line and set hook_used to null."
    ),
}


def _number_source(reason: str, brief: Any) -> str:
    """For a number the checker could not trace: where in THIS brief that number actually lives, so the
    rewrite cites it instead of guessing again (live eval cw-036: the peer count "40" was written three
    times in a claim
    that cited another finding)."""
    if brief is None:
        return ""
    import re as _re

    m = _re.search(r"(\d+(?:\.\d+)?)", reason.rsplit(":", 1)[-1])
    if not m:
        return ""
    n = float(m.group(1))
    peers = getattr(brief, "peers", None)
    if peers is not None and getattr(peers, "value", None) and float(peers.value) == n:
        return (
            f" The number {m.group(1)} is the PEER COUNT: the sentence that contains it needs its own claim "
            "with fact_id 'peers' (claim_text copied from that sentence). If you cannot add that claim, "
            "write the sentence without the number."
        )
    for f in brief.usable_facts():
        if f.value is not None and float(f.value) == n:
            return (
                f" The number {m.group(1)} belongs to finding '{f.id}': the sentence that contains it "
                "needs a "
                f"claim with fact_id '{f.id}' (claim_text copied from that sentence), and no other sentence "
                "may use it."
            )
    return f" The number {m.group(1)} is not in any fact you may cite: remove it."


def explain(reason: str, brief: Any = None) -> str:
    if reason in _EXPLAIN:
        return f"{reason}: {_EXPLAIN[reason]}"
    if reason.startswith("evidence:unsupported_number:") or reason.startswith("evidence:prospect_number"):
        where = _number_source(reason, brief)
        if where:
            return f"{reason}: every number must equal a cited fact's value or the peer count.{where}"
        return (
            f"{reason}: every number must equal a cited fact's value (or an exact unit conversion), the peer "
            "count, or, in a sentence about what WE offer ('we can ...'), an allow-listed offer value."
        )
    if reason.startswith("copy:banned_phrase:") or reason.startswith("content:banned_phrase:"):
        return f"{reason}: remove this phrase."
    if reason.startswith("content:spam:"):
        from paralax.domain.spam_signals import explain as spam_explain

        return f"{reason}: {spam_explain(reason) or 'mail filters treat this as spam; rewrite it plainly.'}"
    if reason.startswith("evidence:"):
        return f"{reason}: cite a fresh, sourced finding about this company; copy claim text verbatim."
    return reason
