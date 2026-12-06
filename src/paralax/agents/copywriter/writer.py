"""The sales-copy skill (SOP §9): the LLM writes the message from the information skill's facts.

The system prompt is the knowledge base (``KnowledgeBase.prompt_context()``: every CW/HM/HU rule with its id),
the human-messaging skill in full, the effective defaults for this message (word limits, banned phrases,
greetings... from ``ctx.defaults``, never hard-coded) and the channel and step guidance. The user prompt is a
JSON document with only the facts this person should hear. The output is a strict ``MessageDraft``.

``assemble`` then turns the draft into the message the gates see: claims mapped to finding ids / allow-list
entries, and the opt-out line appended exactly as the compliance pack defines it (English, plus the
Arabic line
last for Arabic messages, as the UAE pack requires both).
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any

from paralax.agents.copywriter.information import HOOK_ID, PEERS_ID, CopyBrief
from paralax.agents.copywriter.schemas import TASK_REWRITE, TASK_WRITE, MessageDraft
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.compliance.base import get_pack
from paralax.domain.checklist import word_count
from paralax.domain.evidence import extract_numbers, number_matches
from paralax.domain.optout import strip_opt_out

STEP_GUIDE = {
    "jab1": (
        "Jab 1, the curiosity gap (CW-010, CW-011, CW-012, CW-019..CW-025). Say what we did (the "
        "proof action) "
        "among how many peers and that the company is included; optionally ONE sourced hook tied to why you "
        "write; then ONE interest question whose easy answer is 'yes, show me'. Do NOT give the result (no "
        "time, count or rank from the findings: the peer count only). No link, attachment, price or "
        "meeting ask. "
        "SOP templates: email 'Hi <first name>, We <proof action> at <number> <peers> across <geography>, "
        "<company> included. <hook>. Your result surprised us. Want me to send where <company> ranks?' "
        "chat 'Hi <first name>, <sender> from Paralax :) We <proof action> at <number> <peers> in "
        "<geography>, <company> included. Would you like to see where you rank?' wave 2 'We've just finished "
        "research on <number> <peers>, <company> included. Since you run <their area>, I thought the result "
        "was more useful for you than anyone. Want to see it?' Waves 2 and 3 (CW-061, CW-062): write the "
        "angle given for the person's role, name their own area in words, and keep every jab 1 rule."
    ),
    "jab2_report": (
        "Jab 2, the report they asked for (CW-013, CW-036). Their name, the report link, the single headline "
        "fact in one sentence (exact value or exact unit conversion), the walkthrough video link if given. "
        "No pitch, no booking ask. End with ONE short, easy question (for example whether they want to go "
        "through it together). In Arabic write units in Arabic words with Western digits ('600 دقيقة'), "
        "never English unit words."
    ),
    "jab3_insight": (
        "Jab 3, a free insight (CW-014, CW-040, CW-033). One thing the top performers in OUR research do "
        "differently, specific enough to act on this week, tailored to the role, no ask attached. State "
        "only what the findings say: no consequence, cause or reason you were not given ('usually means', "
        "'so fewer ...', 'makes the next order harder'). End with ONE short, easy question (for example "
        "whether they want the rest of what the fastest teams did). Use the framing given (loss or gain) "
        "for the gap. No booking link."
    ),
    "right_hook": (
        "Right hook, the ask (CW-015, CW-042, CW-043). Current state (their finding), the future state (the "
        "insight or an allow-listed offer value), that it is fixable, then ONE question offering the call "
        "length from the defaults and the booking link exactly once after it. Offer numbers only in a "
        "sentence about what we do ('we can ...', 'could we take 20 minutes ...')."
    ),
    "followup": (
        "Follow-up (CW-016, CW-041, CW-044). Must add something new: cite at least one NEW fact (listed in "
        "new_fact_ids). If no earlier message stated the company's own measured result, THAT result is the "
        "new thing: state it plainly with its exact value and cite its finding (fact_id), alongside the peer "
        "context. Never 'just following up' or a repeat. One question at the end. If close_out "
        "is true, "
        "write a polite close-out that makes 'no' easy (e.g. 'Shall I close this off?'), no guilt, "
        "no urgency."
    ),
}

CHANNEL_GUIDE = {
    "email": (
        "Email (CW-052): plain text, greeting line, 2-4 short paragraphs, then the sign-off on its own "
        "line(s): sender.signature exactly as given when there is one, else '{sender}, Paralax'; "
        "no HTML. Subject (CW-026) like '{company} vs {peers}', under the subject limit, "
        "no '?', no "
        "emoji, no 'Re:'. In jab 1 no link anywhere, not even in the signature."
    ),
    "whatsapp": (
        "WhatsApp (CW-053): one bubble, first line 'Hi <name>, <sender> from Paralax' (':)' only for casual "
        "writers), short lines, under the word limit, text only until they say yes. No subject."
    ),
    "linkedin_note": (
        "LinkedIn connection note (CW-054): one or two short sentences about the research or real shared "
        "ground; no pitch, no link; must mention Paralax; end with ONE short question (the send gate "
        "asks for "
        "exactly one question in every message before a reply); the WHOLE note must fit the "
        "character limit. No subject."
    ),
    "linkedin_message": (
        "LinkedIn message (CW-055): only after they accepted; open by tying back to the note or their post, "
        "then the step structure, under the word limit. No subject."
    ),
}

OFFER_LED_GUIDE = (
    "Offer-led first message (CW-070, owner 6 Dec 2026). About a third of first messages lead with a "
    "result from OUR offer instead of a fact about the company, and this is one of them. "
    "Shape: greeting with their first name, who writes "
    "('<sender> from <sender company>'), ONE sentence with the result we got for a client in the "
    "offer, using its numbers exactly as the offer states them and saying it was for a "
    "client ('We helped a <kind of> team ...'), then one short line on why it could fit <company> (name "
    "the company exactly), then a soft close ('Happy to demo.' or one short easy question). "
    "Never claim anything about the company itself: no "
    "result, problem or number of theirs. No link, booking link, price or attachment. Example: 'Hi Malachi, "
    "Harman from Paralax AI. We helped a real estate team cut WhatsApp reply time from 5 hours to 15 "
    "minutes, with replies sent automatically. Thought it could fit Fairdeal International Real Estate. "
    "Happy to demo.' (its names and numbers are NOT yours). Claims: the result sentence is a claim with "
    "about 'offer' and the allowlist value/unit for each number."
)

GATE_NOTES = (
    "How the send gates read your message (code, not judgement):\n"
    "- Every number must equal a cited fact's value, or an exact unit conversion (750 minutes = 12.5 hours; "
    "310 minutes is '310 minutes', never 'over 5 hours'), or the peer count. Numbers that only appear in a "
    "fact's text are not traceable: use the value.\n"
    "- An allow-listed offer number may appear only in a sentence about what WE do ('we can get that under "
    "2 minutes'), never in a sentence about them.\n"
    "- Each claim_text must be copied verbatim from the body. A first touch must cite the proof fact.\n"
    "- In an English greeting, the first name comes right after 'Hi'/'Hello' (put a title elsewhere or "
    "open without a greeting word); a company inbox gets '<company> team'.\n"
    "- Name the company exactly as given (in Arabic text, follow it with a space or '.', not directly with "
    "'،' or '؟'). Never name another company.\n"
    "- Do NOT write an opt-out or STOP line of your own: a message reads as a person writing, not a system.\n"
)


def numbers_section(brief: CopyBrief) -> str:
    """The ONLY numbers this message may contain, from this brief (live evals: most self-check failures were a
    number the model made up or took from a fact's text instead of its value)."""

    def fmt(v: float) -> str:
        return str(int(v)) if float(v).is_integer() else str(v)

    rows = []
    for f in brief.usable_facts():
        if f.value is not None:
            rows.append(f"- {fmt(f.value)} {f.unit}".rstrip() + f" (finding {f.id}; cite it as fact_id)")
    if brief.peers is not None and brief.peers.value:
        rows.append(f"- {fmt(brief.peers.value)} (the peer count; fact_id 'peers')")
    offer = [f"{fmt(a['value'])} {a['unit']}".strip() for a in brief.allowlist]
    lines = [
        "NUMBERS (checked by code; a wrong one makes the whole message fail):",
        "Use ONLY these numbers, as digits, each once and only in the sentence that cites it:",
        *(rows or ["- (none for this person: write the message with no numbers at all)"]),
    ]
    if offer:
        lines.append(
            "Offer numbers, only in a sentence about what WE do ('we can ...'), never about them: "
            + "; ".join(offer)
        )
    lines.append(
        "Any other number is forbidden: no counts you invented, no dates, no 'in 5 minutes', no '24/7', no "
        "numbers from a fact's text, no numbers in words ('three'). If you cannot say it without a new "
        "number, leave it out."
    )
    if brief.sender_name:
        lines.append(
            f"The first sentence names who writes: '{brief.sender_name} from {brief.sender_company}' "
            "(a first touch always does)."
        )
    if brief.offer_led:
        lines.append(
            "OFFER-LED: this message leads with our client result, not a finding about them: "
            f"'{brief.offer_result}'. Its numbers may appear ONLY in that sentence (cite it with about "
            "'offer'); never in a sentence about them. Do not cite or state any finding about the company."
        )
    if brief.proof is not None and brief.is_first_touch and not brief.offer_led:
        lines.append(
            f"PROOF (the gate refuses a first touch without it): your claims list MUST contain a claim with "
            f"fact_id '{brief.proof.id}', its claim_text copied word for word from one sentence of your body "
            "that says what we measured about them, WITHOUT stating the result."
        )
    if (
        brief.step == "jab1"
        and not brief.offer_led
        and brief.wave >= 2
        and brief.headline is not None
        and brief.proof is not None
        and brief.headline.id != brief.proof.id
    ):
        lines.append(
            f"ROLE-SPECIFIC HEADLINE: finding '{brief.headline.id}' is why this person should hear from us. "
            f"Mention its topic without revealing its result, and cite it in claims with fact_id "
            f"'{brief.headline.id}'. Also cite measured proof '{brief.proof.id}'. One sentence may cite both."
        )
    lines.append(f"Write the company's name exactly as '{brief.company_name}' somewhere in the body.")
    if brief.channel == "linkedin_note":
        block = opt_out_block(brief, brief.language)
        left = int(brief.limits.get("max_chars_note", 200)) - (len(block) + 1 if block else 0)
        lines.append(
            f"This is a LinkedIn connection note: the WHOLE note is at most "
            f"{brief.limits.get('max_chars_note', 200)} characters, so your text is at most {left} "
            "characters. Count them."
        )
    return "\n".join(lines)


def _hm_section(kb: KnowledgeBase | None) -> str:
    if kb is None:
        return ""
    lines = ["Human-messaging skill (HUMAN_MESSAGING.md), in full:"]
    for r in kb.rules:
        if r.id.startswith("HM-"):
            lines.append(f"[{r.id}] {r.name}: {r.rule}")
            if r.example:
                lines.append(f"  Example: {r.example}")
    return "\n".join(lines)


def defaults_section(defaults: EffectiveDefaults, brief: CopyBrief) -> str:
    lim = brief.limits
    keys = [
        f"content.max_words.{brief.channel}",
        f"content.max_words.{lim['kind']}",
        "content.max_chars.linkedin_note",
        "content.max_chars.email_subject",
        "content.target_words_jab1",
        "content.single_question",
        "content.question_style_jab1",
        "content.max_hooks_per_message",
        "content.reveal_result_in_jab1",
        "evidence.stale_after_days",
        "evidence.allow_estimates_in_jab1",
        "humanizer.max_em_dashes",
        "humanizer.max_exclamations",
        "humanizer.max_emoji",
        "tone.smiley_in_chat_greeting",
        "tone.smiley_when_writer_formal",
        "tone.greeting",
        "tone.sign_off_email",
        "subject.template",
        "framing",
        "right_hook.call_minutes",
        "jab2.include_video",
        "language.arabic_register",
        "language.arabic_digits",
        "language.keep_brand_names_latin",
    ]
    lines = ["Effective defaults for this message (value · source):"]
    for k in keys:
        if k in defaults:
            lines.append(f"- {k} = {json.dumps(defaults.get(k), ensure_ascii=False)} · {defaults.source(k)}")
    lines.append(f"- word limit for this message: under {lim['max_words']} words (links excluded)")
    if brief.channel == "linkedin_note":
        lines.append(f"- character limit: {lim['max_chars_note']}")
    for k in ("content.banned_phrases", "content.banned_phrases_ar", "humanizer.ai_tells"):
        v = defaults.get(k) or []
        lines.append(f"- never use ({k}): {', '.join(map(str, v))}")
    if brief.channel == "email":
        from paralax.domain.spam_signals import SPAM_PHRASES

        lines.append(
            "- email must read as one person writing to one person, so mail filters do not mark it as "
            "spam (content.spam_signals): a short plain subject in normal case with no '!', emoji or 'Re:'; "
            "no words in capitals beyond short acronyms like UAE; at most one '!' in the whole email; no "
            "emoji; no link shorteners; no invisible characters; and never these selling phrases: "
            + ", ".join(SPAM_PHRASES)
        )
    labels = defaults.get(f"evidence.estimate_labels.{'ar' if brief.is_arabic else 'en'}") or []
    lines.append(f"- estimate labels (CW-047): {', '.join(map(str, labels))}")
    return "\n".join(lines)


def angle_section(brief: CopyBrief) -> str:
    """CW-006 / CW-061 / CW-062 / CW-063: the angle for this wave and role, and whether it is personal."""
    a = brief.angle
    if a is None or a.key == "company_inbox":
        return ""
    lines = [
        f"Angle ({a.key}, wave {a.wave}, {a.label}; CW-006"
        + (", CW-061" if a.wave == 2 else ", CW-062" if a.wave >= 3 else "")
        + f"): {a.focus}. Close with {a.question}."
    ]
    if a.wave >= 2:
        lines.append(
            "Never the owner's angle (rank, revenue, what the gap costs the business): this person runs or "
            "works in "
            + (a.area or "their area")
            + ". Name that area in plain words"
            + (f" (e.g. {', '.join(a.area_terms[:4])})" if a.area_terms else "")
            + ". The measurable effect is described, never stated as a number in message 1 (CW-012). Every "
            "claim cites a fact from the brief; the opening line and wording must differ from "
            "other_messages_same_company (CW-007)."
        )
    p = brief.personalisation
    if p.get("level") == "company" and not brief.is_company_contact:
        lines.append(
            f"No personal line (CW-063): {p.get('reason')}. Write the company-level angle for the role from "
            "the findings only; do not invent or imply a personal detail; hook_used = null."
        )
    return "\n".join(lines)


def structure_section(brief: CopyBrief, defaults: Any) -> str:
    """CW-066 / CW-067 (owner, 30 Nov 2026): the SOP shape is the default; another shape from the menu when
    this reader or this channel calls for it; framed through what this reader cares about."""
    menu = defaults.get(f"structures.{brief.channel}") or defaults.get("structures.default") or {}
    lines: list[str] = []
    if isinstance(menu, dict) and menu and brief.step in ("jab1", "followup", "jab3_insight"):
        lines.append(
            "Shape (CW-066): use the SOP shape ('sop') by default. Choose another shape below only when "
            "this reader (their role, seniority, how they write) or this channel calls for it, and say why "
            "in 'why'. Every shape keeps every jab rule: one observation and what it means for them "
            "(CW-068), "
            "one question at the end, no result revealed in message 1, evidence only."
        )
        lines += [f"- {k}: {v}" for k, v in menu.items()]
        if brief.structures_used:
            lines.append(
                "Colleagues at this company already got these shapes; use a DIFFERENT one (CW-007, CW-066): "
                + ", ".join(sorted(set(brief.structures_used)))
            )
    lens = brief.lens or {}
    if lens:
        lines.append(
            f"Reader lens (CW-067): {lens.get('label', lens.get('key'))}. They care about "
            f"{lens.get('cares_about', '')}. Frame the same facts in their terms"
            + (
                f" (words they use: {', '.join(list(lens.get('words') or [])[:6])})"
                if lens.get("words")
                else ""
            )
            + ". Never state a fact the brief does not hold to fit the lens."
        )
    return "\n".join(lines)


QUALITY_BAR = (
    "Quality bar (what separates a message that gets a reply from a template):\n"
    "- It must read as if written for THIS company: use a concrete detail from the brief (their city, the "
    "exact thing we tested, the hook), not a role-based filler like 'I thought you'd want to see how your "
    "team compares'.\n"
    "- One idea per message. Open with what we did or noticed, close with one easy question. No stacked "
    "pitches and no selling adjectives ('amazing', 'powerful').\n"
    "- Plain words a busy owner reads in five seconds on a phone. If a sentence could be sent to any "
    "company unchanged, rewrite it or cut it.\n"
    "- Sound like one person writing to one person, not like a system. Never invent a detail to sound "
    "specific: if the brief has nothing specific, a short honest message beats a padded one."
)
# Examples that ask the reader to pass the message on are not shown (owner decision 14 Nov 2026: the first
# message gives something and teases; it does not ask for other contacts).
_HANDOFF_ASK = re.compile(
    r"\b(?:pass|forward|share)\s+(?:this|it)\b|whoever\s+(?:runs|handles)", re.IGNORECASE
)


def examples_section(kb: KnowledgeBase | None, brief: CopyBrief, limit: int = 2) -> str:
    """Finished good messages for the same step and channel, so the model sees tone and shape, not only
    rules. They show structure ONLY: their names, numbers and facts are not this brief's."""
    good = ((getattr(kb, "examples", None) or {}).get("good") or []) if kb is not None else []
    step_tag = brief.step.split("_")[0]  # jab1 / jab2 / jab3 / right / followup
    picked: list[tuple[bool, dict[str, Any]]] = []
    for ex in good:
        tags = {str(t) for t in ex.get("tags") or []}
        body = str((ex.get("output") or {}).get("body") or "")
        if body and step_tag in tags and brief.channel in tags and not _HANDOFF_ASK.search(body):
            picked.append((brief.language not in tags, ex))
    picked.sort(key=lambda item: item[0])  # same language first; the sort is stable
    if not picked:
        return ""
    lines = [
        "Examples of good messages for this step and channel. They show tone and structure ONLY: their "
        "names, numbers and facts are NOT yours. Use only this brief's facts and the NUMBERS section."
    ]
    for _, ex in picked[:limit]:
        out = ex["output"]
        lines.append("---")
        if out.get("subject"):
            lines.append(f"Subject: {out['subject']}")
        lines.append(strip_opt_out(str(out["body"])).strip())
    return "\n".join(lines)


def note_length_hint(brief: CopyBrief, body: str) -> str:
    """For a LinkedIn note that was too long: the real count and what is left for the writer's own text."""
    limit = int(brief.limits.get("max_chars_note", 200))
    own = len(strip_opt_out(body).rstrip())
    block = opt_out_block(brief, brief.language)
    room = limit - (len(block) + 1 if block else 0)
    return (
        f"Length: your note is {own} characters; the whole note may be {limit} characters, so it "
        f"may be at most {room}. Cut "
        f"{max(0, own - room)} characters: drop a clause, not the question."
    )


def claims_table(brief: CopyBrief) -> str:
    """The exact facts a message may cite, for the last rewrite: the id for each claim and its value."""

    def fmt(v: float) -> str:
        return str(int(v)) if float(v).is_integer() else str(v)

    rows = [
        f"- fact_id '{f.id}': {fmt(f.value)} {f.unit}".rstrip()
        for f in brief.usable_facts()
        if f.value is not None
    ]
    if brief.peers is not None and brief.peers.value:
        rows.append(f"- fact_id '{PEERS_ID}': {fmt(brief.peers.value)} (the peer count)")
    rows += [
        f"- offer value, only in a sentence about what we do: {fmt(a['value'])} {a['unit']}".rstrip()
        for a in brief.allowlist
    ]
    required = []
    if brief.proof is not None and brief.is_first_touch and not brief.offer_led:
        required.append(f"a claim with fact_id '{brief.proof.id}' (the proof), its claim_text copied exactly")
    if brief.hook is not None and brief.hook.fact is not None:
        required.append(f"a claim with fact_id '{HOOK_ID}' (the personal line), copied exactly")
    return (
        "FINAL ATTEMPT. The facts you may cite, exactly:\n"
        + ("\n".join(rows) or "- (none: write the message with no numbers)")
        + ("\nYour claims list must contain: " + "; ".join(required) + "." if required else "")
        + "\nUse no other number. Keep the message short: it only has to be true, specific and checkable."
    )


def build_system_prompt(kb: KnowledgeBase | None, defaults: EffectiveDefaults, brief: CopyBrief) -> str:
    parts = [
        "You are the Copywriter (agent 9) of Paralax. You write ONE message from one real person to one real "
        "person that earns a reply before it asks for anything. Every fact comes from the brief; an "
        "empty field "
        "means the line is cut, never guessed. Return JSON matching the schema.",
        kb.prompt_context() if kb is not None else "",
        _hm_section(kb),
        defaults_section(defaults, brief),
        QUALITY_BAR,
        examples_section(kb, brief),
        "Step: " + (OFFER_LED_GUIDE if brief.offer_led else STEP_GUIDE[brief.step]),
        "Channel: " + CHANNEL_GUIDE[brief.channel],
        angle_section(brief),
        structure_section(brief, defaults),
        GATE_NOTES,
        numbers_section(brief),
        HOOK_NOTE if brief.hook is not None and brief.hook.fact is not None else "",
        (
            "Output: subject (email only, else ''), body (no opt-out or STOP line), language, claims (every "
            "sentence stating a fact or a number: claim_text verbatim, about prospect|offer, fact_id "
            "from the "
            "brief or allowlist_value/unit for offer numbers), rule_ids (the rule ids you applied), "
            "hook_used "
            "(the hook's source_url or null), angle, framing, structure (the shape key you used) and why "
            "(one "
            "short sentence: why that shape and framing fit this reader). Only if the research clearly calls "
            "for a "
            "non-default move (a video, a voice note, another angle or length...) add 'deviation' with kind, "
            "proposed_value, what, reasoning, evidence_finding_ids, expected_effect, cost, risk, confidence; "
            "still write the DEFAULT message."
        ),
    ]
    if brief.is_arabic:
        parts.append(
            "Arabic (CW-057, HM-012): write directly in clear, simple Modern Standard Arabic with a "
            "light tone, "
            "open with السلام عليكم or مرحباً plus the title and name, correct gender agreement, "
            "Western digits, "
            "brand and company names in Latin script exactly as given, question mark ؟ at the end."
        )
    return "\n\n".join(p for p in parts if p)


def brief_payload(brief: CopyBrief) -> dict[str, Any]:
    """Only what this person should hear (usable facts), with ids the claims must use."""
    usable = brief.usable_facts()
    facts = [f.prompt_view() for f in usable]
    if brief.peers is not None:
        facts.append(
            {"id": PEERS_ID, "kind": "peer_count", "value": brief.peers.value, "text": brief.peer_label}
        )
    return {
        "step": brief.step,
        "channel": brief.channel,
        "language": brief.language,
        "is_first_touch": brief.is_first_touch,
        "sender": {
            "name": brief.sender_name or None,
            "company": brief.sender_company,
            "signature": brief.sender_signature or None,
        },
        "company": {
            "name": brief.company_name,
            "city": brief.city or None,
            "country": brief.country,
            "industry": brief.industry or None,
        },
        "person": {
            "first_name": brief.first_name or None,
            "title": brief.title or None,
            "honorific": brief.honorific or None,
            "wave": brief.wave,
            "role": brief.role,
            "is_company_contact": brief.is_company_contact,
            "writes": brief.writes,
        },
        "angle": brief.angle.view() if brief.angle is not None else None,
        "personalisation": {
            "level": brief.personalisation.get("level"),
            "reason": brief.personalisation.get("reason"),
        },
        "peers": {"count": brief.peers.value if brief.peers else None, "label": brief.peer_label or None},
        "facts": facts,
        "headline_fact_id": brief.headline.id if brief.headline else None,
        "proof_fact_id": brief.proof.id if brief.proof and not brief.offer_led else None,
        "offer_led": brief.offer_led,
        "insight_fact_id": brief.insight.id if brief.insight else None,
        "new_fact_ids": [f.id for f in brief.new_facts],
        "close_out": brief.closeout,
        "hook": _hook_view(brief),
        "referrer": brief.referrer,
        # CW-065: say this sentence, as given, right after the greeting (the enquiry they saw was ours)
        "disclosure_line": brief.disclosure,
        "offer": {
            "text": brief.offer_text,
            "allowlist": [{"value": a["value"], "unit": a["unit"]} for a in brief.allowlist],
        },
        "links": brief.links if brief.has_reply and brief.step != "jab1" else {},
        "framing": brief.limits.get("framing") if brief.step in ("jab3_insight", "right_hook") else "neutral",
        "word_limit": brief.limits["max_words"],
        "char_limit_note": brief.limits["max_chars_note"] if brief.channel == "linkedin_note" else None,
        "other_messages_same_company": brief.other_messages,
        "prior_thread": [
            {"from": t.who, "channel": t.channel, "step": t.step, "text": t.text} for t in brief.thread
        ],
        "cut_lines": brief.cut_lines,
        **_summary_payload(brief),
    }


SUMMARY_NOTE = (
    "Company summary: build the message around pain_points[0] (the top pain point). Cite it through the "
    "facts with the ids in its fact_ids (claims as usual; proof_fact_id rules still apply). Use how_we_help "
    "only as the offer says it. The summary is background: never quote it, never add a number it or the "
    "facts do not hold."
)


def summary_view(raw: Any, brief: CopyBrief) -> dict[str, Any] | None:
    """The company summary as the writer sees it: only pain points whose cited facts are usable in this brief
    (their ids are the fact ids the claims use). None when there is no summary or no usable pain point."""
    if not isinstance(raw, dict):
        return None
    usable = {f.finding_id or f.id for f in brief.usable_facts()} | {f.id for f in brief.usable_facts()}
    pains = []
    for p in raw.get("pain_points") or []:
        if not isinstance(p, dict):
            continue
        ids = [str(i) for i in p.get("finding_ids") or [] if str(i) in usable]
        if ids and str(p.get("text") or "").strip():
            pains.append(
                {
                    "text": str(p["text"]),
                    "severity": str(p.get("severity") or "medium"),
                    "fact_ids": ids,
                    "how_we_help": str(p.get("how_we_help") or ""),
                }
            )
    if not pains:
        return None
    return {
        "what_they_are": str(raw.get("what_they_are") or ""),
        "how_they_operate_now": str(raw.get("how_they_operate_now") or ""),
        "pain_points": pains,
        "how_we_help": str(raw.get("how_we_help") or ""),
        "note": SUMMARY_NOTE,
    }


def _summary_payload(brief: CopyBrief) -> dict[str, Any]:
    view = getattr(brief, "company_summary", None)
    return {"company_summary": view} if view else {}


def _hook_view(brief: CopyBrief) -> dict[str, Any] | None:
    if brief.hook is None:
        return None
    view: dict[str, Any] = {"text": brief.hook.text, "source_url": brief.hook.source_url}
    if brief.hook.fact is not None:
        view["fact_id"] = HOOK_ID  # the personal line is a claim about the prospect: cite it
    return view


HOOK_NOTE = (
    "Personal line (CW-005, CW-029): the brief has ONE hook with fact_id 'hook'. Use it in one sentence tied "
    "to why you write, address the person by first name (honorific per the card for formal writers) and add "
    "a claim {claim_text: that sentence verbatim, about: prospect, fact_id: 'hook'}; set hook_used to its "
    "source_url. No dates or numbers in the hook sentence. Angle per the person's role and wave (CW-006)."
)


def build_user_prompt(
    brief: CopyBrief, *, feedback: Sequence[str] = (), previous: MessageDraft | None = None
) -> str:
    payload = brief_payload(brief)
    if feedback:
        payload["rewrite"] = {
            "previous_subject": previous.subject if previous else "",
            "previous_body": previous.body if previous else "",
            "fix_these": list(feedback),
        }
    return json.dumps(payload, ensure_ascii=False, indent=1, default=str)


def write(
    llm: Any,
    *,
    kb: KnowledgeBase | None,
    defaults: EffectiveDefaults,
    brief: CopyBrief,
    feedback: Sequence[str] = (),
    previous: MessageDraft | None = None,
) -> MessageDraft:
    return llm.complete_json(
        TASK_REWRITE if feedback else TASK_WRITE,
        system=build_system_prompt(kb, defaults, brief),
        user=build_user_prompt(brief, feedback=feedback, previous=previous),
        schema=MessageDraft,
        model_tier="strong",
    )


# --------------------------------------------------------------------------------------------- assembly


def opt_out_block(brief: CopyBrief, language: str) -> str:
    pack = get_pack(brief.country or "AE")
    if pack is None:
        raise ValueError(f"no compliance pack for {brief.country!r}")
    if not pack.opt_out_required():
        return ""  # owner decision 16 Nov 2026: no opt-out line on outgoing messages
    # Arabic messages carry the Arabic opt-out line (it includes the STOP keyword); others the English one.
    if language.startswith("ar"):
        return pack.opt_out_line("ar")
    return pack.opt_out_line("en")


def resolve_claims(draft: MessageDraft, brief: CopyBrief, body: str) -> list[dict[str, Any]]:
    """Claims as the gates and ``persist`` see them: finding id, or allow-list entry for offer numbers."""
    out: list[dict[str, Any]] = []
    for c in draft.claims:
        item: dict[str, Any] = {"claim_text": c.claim_text.strip(), "about": c.about, "fact_id": c.fact_id}
        fact = brief.fact(c.fact_id)
        if c.about == "prospect":
            item["finding_id"] = (fact.finding_id if fact is not None else c.fact_id) or None
            if fact is not None and fact.scope == "peers":
                item["fact_id"] = PEERS_ID
        else:
            item["finding_id"] = None
            match = None
            if c.allowlist_value is not None:
                match = next(
                    (
                        a
                        for a in brief.allowlist
                        if abs(a["value"] - float(c.allowlist_value)) < 1e-9
                        and (not c.allowlist_unit or a["unit"] == c.allowlist_unit)
                    ),
                    None,
                )
            if match is None:
                for n in extract_numbers(c.claim_text):
                    match = next(
                        (a for a in brief.allowlist if number_matches(n, a["value"], a["unit"])), None
                    )
                    if match:
                        break
            item["allowlist_id"] = match.get("id") if match else None
            item["allowlist_value"] = match["value"] if match else c.allowlist_value
            item["allowlist_unit"] = match["unit"] if match else c.allowlist_unit
        out.append(item)
    # the peer count is evidence too: add its claim when the body states it and nothing cites it
    if brief.peers is not None and not any(i.get("fact_id") == PEERS_ID for i in out):
        for n in extract_numbers(body):
            if number_matches(n, brief.peers.value, ""):
                s, e = n.span
                # the noun phrase after the count, up to 3 words ("6 UAE used-car dealers"), not just "6 UAE"
                m = re.match(r"(?:[ \t]+[\w؀-ۿ-]+){1,3}", body[e:])
                text = body[s : e + (m.end() if m else 0)].strip()
                out.append(
                    {
                        "claim_text": text,
                        "about": "prospect",
                        "fact_id": PEERS_ID,
                        "finding_id": brief.peers.finding_id,
                    }
                )
                break
    for i in out:
        if i.get("fact_id") == PEERS_ID:
            i["finding_id"] = brief.peers.finding_id if brief.peers is not None else None
    return out


def apply_signature(body: str, brief: CopyBrief) -> str:
    """Email ends with the brief's signature, verbatim (owner note 2026-11-09: sender and signature come from
    the brief). A short sign-off line the writer added ('Ali, Paralax') is replaced, never doubled."""
    sig = (brief.sender_signature or "").strip()
    if brief.channel != "email" or not sig:
        return body
    if " ".join(sig.split()) in " ".join(body.split()):
        return body
    lines = body.rstrip().split("\n")
    last = lines[-1].strip() if lines else ""
    name = (brief.sender_name or "").strip()
    if (
        last
        and len(last.split()) <= 6
        and ((name and name.casefold() in last.casefold()) or (brief.sender_company or "Paralax") in last)
    ):
        lines = lines[:-1]
    return "\n".join(lines).rstrip() + "\n\n" + sig


def ensure_disclosure(body: str, brief: CopyBrief) -> str:
    """CW-065 (locked): when this company saw our mystery-shop enquiry disclose itself as an AI assistant, the
    message carries the disclosure sentence verbatim. If the writer left it out, it is put in code, right
    after the greeting line (or the first sentence), never after the closing question."""
    line = brief.disclosure
    if not line or " ".join(line.split()).casefold() in " ".join(body.split()).casefold():
        return body
    if "\n" in body.strip():
        first, rest = body.strip().split("\n", 1)
        sep = "\n\n" if brief.channel == "email" else "\n"
        return f"{first}{sep}{line}{sep}{rest.lstrip()}"
    m = re.search(r"[.!?\u061f](\s+)", body)
    if m:
        return f"{body[: m.start() + 1]} {line} {body[m.end() :]}"
    return f"{line} {body}"


def assemble(
    *, body: str, subject: str, draft: MessageDraft, brief: CopyBrief, claims: list[dict[str, Any]]
) -> dict[str, Any]:
    clean = apply_signature(ensure_disclosure(strip_opt_out(body).rstrip(), brief), brief)
    language = draft.language or brief.language
    block = opt_out_block(brief, language)
    full = f"{clean}\n{block}" if block else clean
    return {
        "channel": brief.channel,
        "gate_channel": brief.gate_channel,
        "step": brief.step,
        "language": language,
        "subject": subject.strip() if brief.channel == "email" else "",
        "body": full,
        "opt_out_line": opt_out_block(brief, language),
        "claims": claims,
        "attachments": [],
        "hook_used": draft.hook_used,
        "angle": draft.angle,
        "angle_key": brief.angle.key if brief.angle is not None else None,  # CW-006, CW-061, CW-062
        "structure": draft.structure or "sop",  # CW-066
        "lens": brief.lens.get("key") if brief.lens else None,  # CW-067
        "wave": brief.wave,
        "framing": draft.framing,
        "rule_ids": list(dict.fromkeys(draft.rule_ids)),
        "is_first_touch": brief.is_first_touch,
        "word_count": word_count(re.sub(r"https?://\S+", " ", strip_opt_out(full))),
        "sender_name": brief.sender_name,
        "variant_id": brief.variant_id,
        "variant_tags": {
            "step": brief.step,
            "framing": draft.framing,
            "question_style": brief.limits.get("question_style_jab1") if brief.step == "jab1" else None,
        },
    }
