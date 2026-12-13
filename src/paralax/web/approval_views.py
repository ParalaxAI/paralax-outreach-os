"""Readable views of pending approvals: what the human is approving, in plain words, with the evidence.

Everything here only READS. The message-sample view runs the send gates as a preview: it builds the same
context the send path builds (``runner.build_context``) and calls each gate's ``check`` directly, never
``run_send_gates`` (which writes ``gate.blocked`` events and ``message.gate_results``). Checks that are
settled at send time (the batch release this approval causes, the sending account, the recipient address,
the allowed sending hours) are shown as "settled at send time", not as problems.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.models import (
    Approval,
    Brief,
    CampaignCompany,
    Company,
    ContactPoint,
    Decision,
    DecisionLog,
    Finding,
    Lead,
    Message,
    MessageBatch,
    MessageClaim,
    NumberAllowlist,
    Person,
    User,
)
from paralax.services.message_video import batch_videos, video_status
from paralax.services.ranking_criteria import fit_view
from paralax.web.timeline import UUID_RE, scrub, title_words, words

PRIORITY_LABELS = {1: "P1", 2: "P2", 3: "P3"}
PRIORITY_HINTS = {
    1: "contact first",
    2: "contact next",
    3: "hold for now",
}
SCORE_LABELS = {
    "size": "Size",
    "hard_intent": "Hard intent (job posts, tenders, new hires)",
    "soft_intent": "Soft intent (the problem is visible from outside)",
}
METHOD_LABELS = {
    "website_check": "website check",
    "google_reviews": "Google reviews",
    "mystery_shop": "mystery shop",
    "booking_flow_test": "booking test",
    "social_comments": "social comments",
    "job_posts": "job posts",
    "marketplace": "marketplace listing",
}
DEFAULT_KEY_TEXT = {
    "industries.adjacent": "Which neighbouring industries to map next (beyond the brief's own industry)",
    "wave2_delay_days": "Days to wait before contacting the second wave at a company",
    "sample.share": "Share of each batch a human reviews before it is sent",
    "health.platform_limit": "Daily sending limit of an account",
}
SCOPE_TEXT = {
    "campaign": "this campaign only",
    "global": "every campaign",
    "segment": "a segment of this campaign",
    "company": "one company",
    "lead": "one lead",
}

# ------------------------------------------------------------------------------------------ gate reasons

GATE_REASON_TEXT = {
    "approvals:batch_channel_mismatch": "the batch is for a different channel",
    "approvals:batch_missing": "the message's batch no longer exists",
    "approvals:batch_not_released": "the batch is not released yet",
    "approvals:batch_other_campaign": "the batch belongs to another campaign",
    "approvals:brief_not_approved": "the campaign has no approved brief",
    "approvals:campaign_missing": "the campaign is missing",
    "approvals:campaign_not_active": "the campaign is not active",
    "approvals:company_not_in_approved_target_list": "the company is not on the approved target list",
    "approvals:company_not_in_campaign": "the company is not in this campaign",
    "approvals:first_touch_without_batch": "a first message must go through an approved batch",
    "campaign_options:arabic_auto_send_off": "Arabic auto-send is switched off for this campaign",
    "campaign_options:linkedin_automation_off": "LinkedIn automation is switched off for this campaign",
    "campaign_options:no_campaign": "the campaign is missing",
    "compliance:country_not_targeted": "the company's country is not a target country",
    "compliance:no_pack": "no compliance rules exist for the company's country",
    "compliance:unknown_country": "the company's country is unknown",
    "compliance:missing_opt_out": "the opt-out line is missing",
    "compliance:missing_arabic_opt_out": "the Arabic opt-out line is missing",
    "compliance:opt_out_not_text_only": "the opt-out line is not plain text",
    "compliance:outside_allowed_hours": "outside the allowed sending hours",
    "compliance:sender_not_identified": "the sender is not named",
    "compliance:whatsapp_not_public_number": "the WhatsApp number is not publicly listed",
    "compliance:whatsapp_max_unanswered": "too many unanswered WhatsApp messages",
    "content:banned_phrase": "uses a banned phrase",
    "content:company_name_missing": "the company name is missing",
    "content:empty_body": "the message is empty",
    "content:empty_template_field": "a template field was left empty",
    "content:link_in_first_message": "a first message may not contain a link",
    "content:attachment_in_first_message": "a first message may not have an attachment",
    "content:price_in_first_message": "a first message may not mention a price",
    "content:booking_ask_in_first_message": "a first message may not ask for a booking",
    "content:no_measured_finding": "no measured finding backs the message",
    "content:not_exactly_one_question": "the message must ask exactly one question",
    "content:question_not_at_end": "the question is not at the end",
    "content:other_company_named": "names another company in the campaign",
    "content:recipient_name_missing": "the recipient's name is missing",
    "content:wrong_recipient_name": "uses the wrong recipient name",
    "content:too_many_words": "too long",
    "content:too_similar_to_company_message": "too similar to another message at the same company",
    "decisions:not_approved": "an applied agent decision is not approved",
    "decisions:unknown_decision": "an applied agent decision does not exist",
    "decisions:out_of_scope": "an applied agent decision does not cover this message",
    "decisions:other_campaign": "an applied agent decision belongs to another campaign",
    "dnc:channel_not_allowed": "channel not allowed by the brief",
    "dnc:company_locked": "the company is locked because someone there replied",
    "dnc:do_not_target": "the company is on the brief's do-not-target list",
    "dnc:no_approved_brief": "the campaign has no approved brief",
    "dnc:person_erased": "the person's data was erased",
    "dnc:lead_state": "the lead's status does not allow sending",
    "dnc:suppressed": "on the do-not-contact list",
    "evidence:claim_not_in_message": "a recorded claim is not in the message",
    "evidence:finding_missing": "a claim points to a finding that does not exist",
    "evidence:finding_stale": "a claim rests on a finding that is too old",
    "evidence:finding_unsourced": "a claim rests on a finding without a source",
    "evidence:finding_other_company": "a claim rests on another company's finding",
    "evidence:unsupported_number": "a number in the message has no source",
    "evidence:untraced_claim": "a claim has no finding behind it",
    "evidence:prospect_number_without_finding": "a number about the prospect has no finding behind it",
    "health:no_sending_account": "no sending account assigned yet",
    "health:daily_volume_exhausted": "the sending account's daily volume is used up",
    "health:campaign_per_day_reached": "the campaign's own first messages for today are used up",
    "health:kill_switch": "a kill switch is engaged",
    "health:sandbox_daily_cap": "testing mode: today's limit of test messages to your phone is used up",
    "health:go_live_hold": "held: nothing reaches a real company until you switch on Go live (Home)",
    "health:account_resting": "the sending account is resting",
    "health:email_domain_not_set_up": "the sending email domain is not set up on the Accounts page",
    "health:email_auth": "the sending domain is missing a mail-authentication record (SPF, DKIM or DMARC)",
    "content:spam": "mail filters would read this as spam",
    "compliance:sender_name_missing": "the email is not signed by the person whose inbox sends it",
    "health:never_send_from_this_domain": "cold email never goes out from the company's main domain",
    "health:test_sender_on_server": "a test sending account (fake or seed) never sends on the server",
    "health:email_warming_up_until": "the inbox is still warming up; cold email starts on",
    "target:contact_point_missing": "no recipient address chosen yet",
    "target:contact_point_unverified": "the recipient address is not verified",
    "target:contact_point_failed": "the recipient address failed verification",
    "target:contact_point_risky": "the recipient address is risky",
    "target:contact_point_no_source": "the recipient address has no recorded source",
    "target:contact_point_erased": "the recipient address was erased",
}


GATE_NAMES = {
    "approvals": "Approvals check",
    "campaign_options": "Campaign settings check",
    "compliance": "Sending rules check",
    "content": "Message content check",
    "decisions": "Agent decisions check",
    "dnc": "Do-not-contact check",
    "evidence": "Evidence check",
    "health": "Sending account check",
    "target": "Recipient check",
}


def gate_label(gate: str) -> str:
    """'dnc' -> 'Do-not-contact check' (unknown gates: their name in plain words plus 'check')."""
    return GATE_NAMES.get(str(gate or ""), f"{words(gate).capitalize()} check".strip())


def gate_reason_text(code: str) -> str:
    """'dnc:channel_not_allowed' -> 'Do-not-contact check: channel not allowed by the brief' (no ids)."""
    parts = [p for p in str(code or "").split(":") if p]
    if not parts:
        return "unknown reason"
    if parts[0] == "gate" and len(parts) >= 3 and parts[-1] == "error":
        return f"{gate_label(parts[1])}: the check itself failed (counted as a block)"
    gate, key, params = parts[0], parts[1] if len(parts) > 1 else "", parts[2:]
    text = GATE_REASON_TEXT.get(f"{gate}:{key}") or words(key) or "blocked"
    params = [words(p) for p in params if not UUID_RE.fullmatch(p)]
    if params:
        text += f" ({', '.join(params)})"
    return f"{gate_label(gate)}: {text}"


@dataclass
class GatePreview:
    checked: int = 0
    blocks: list[str] = field(default_factory=list)  # real problems, in plain words
    at_send_time: list[str] = field(default_factory=list)  # settled when the message is sent
    error: str = ""
    codes: list[str] = field(default_factory=list)  # raw reason codes (for the details disclosure)

    @property
    def passes(self) -> bool:
        return not self.blocks and not self.error


def _at_send_time(code: str, message: Message, batch: MessageBatch | None, approval: Approval) -> str:
    """Plain words for a check the send path settles later, or '' when the block is a real problem."""
    if (
        code == "approvals:batch_not_released"
        and batch is not None
        and batch.sample_approval_id == approval.id
    ):
        return "the batch is released when you approve this sample"
    if code == "health:no_sending_account" and not message.sending_account_id:
        return "a sending account is assigned from the pool at send time"
    if code.startswith("compliance:outside_allowed_hours"):
        return "the send waits for the allowed sending hours"
    return ""


def send_time_contact_point(session: Session, message: Message) -> ContactPoint | None:
    """The recipient the send path will use: the message's own, else the lead's first verified address on the
    channel (the same choice ``orchestrator.sends`` makes when it assigns the account)."""
    if message.contact_point_id:
        return session.get(ContactPoint, message.contact_point_id)
    lead = session.get(Lead, message.lead_id) if message.lead_id else None
    if lead is None:
        return None
    return session.scalars(
        select(ContactPoint)
        .where(
            ContactPoint.person_id == lead.person_id,
            ContactPoint.channel == message.channel,
            ContactPoint.verification == "verified",
            ContactPoint.erased_at.is_(None),
        )
        .order_by(ContactPoint.created_at, ContactPoint.id)
    ).first()


def preview_gates(session: Session, message: Message, *, clock: Clock, approval: Approval) -> GatePreview:
    from paralax.orchestrator.gates.runner import GATES, _run_gate, build_context

    out = GatePreview()
    with session.no_autoflush:
        try:
            ctx = build_context(session, message, clock=clock)
        except Exception:  # noqa: BLE001 - shown on the page; the real send fails closed on the same error
            out.error = "the gate context could not be built (the real send would be blocked)"
            return out
        if ctx.contact_point is None and not message.contact_point_id:
            cp = send_time_contact_point(session, message)
            if cp is not None:
                ctx.contact_point = cp
                ctx.recipients = [cp.value_normalized]
        codes: list[str] = []
        for name, module in GATES:
            out.checked += 1
            codes += [b.reason for b in _run_gate(name, module, ctx)]
    out.codes = codes
    for code in dict.fromkeys(codes):
        later = _at_send_time(code, message, ctx.batch, approval)
        if later:
            if later not in out.at_send_time:
                out.at_send_time.append(later)
        else:
            out.blocks.append(gate_reason_text(code))
    return out


# ------------------------------------------------------------------------------------------ findings


@dataclass
class FindingView:
    text: str
    source_url: str
    method: str
    observed_at: datetime | None
    found: bool = True


def finding_view(f: Finding | None) -> FindingView:
    if f is None:
        return FindingView(text="", source_url="", method="", observed_at=None, found=False)
    text = f.text or ""
    if not text and f.value_num is not None:
        text = f"{words(f.metric_key)}: {f.value_num:g} {words(f.unit)}".strip()
    return FindingView(
        text=text,
        source_url=f.source_url if (f.source_url or "").startswith(("http://", "https://")) else "",
        method=METHOD_LABELS.get(f.method, words(f.method)),
        observed_at=f.observed_at,
    )


def _findings(session: Session, ids: set[str]) -> dict[str, Finding]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {f.id: f for f in session.scalars(select(Finding).where(Finding.id.in_(ids)))}


# ------------------------------------------------------------------------------------------ target list


def _score_finding_ids(score: Mapping[str, Any]) -> list[str]:
    ids = [str(x) for x in (score.get("finding_ids") or []) if x]
    if score.get("finding_id"):
        ids.append(str(score["finding_id"]))
    return list(dict.fromkeys(ids))


def _company_summary(session: Session, campaign_company_id: str | None) -> dict[str, Any] | None:
    from paralax.services.company_summary import view

    return view(session, campaign_company_id)


def target_list_view(session: Session, approval: Approval) -> list[dict[str, Any]]:
    rows = list((approval.snapshot or {}).get("companies") or [])
    ccs = {
        cc.id: cc
        for cc in session.scalars(
            select(CampaignCompany).where(
                CampaignCompany.id.in_(
                    [r.get("campaign_company_id") for r in rows if r.get("campaign_company_id")]
                )
            )
        )
    }
    companies = {
        c.id: c
        for c in session.scalars(select(Company).where(Company.id.in_([r.get("company_id") for r in rows])))
    }
    fids: set[str] = set()
    for cc in ccs.values():
        for s in (cc.scores or {}).values():
            if isinstance(s, Mapping):
                fids |= set(_score_finding_ids(s))
    findings = _findings(session, fids)

    items = []
    for r in rows:
        cc = ccs.get(r.get("campaign_company_id") or "")
        co = companies.get(r.get("company_id") or "")
        scores = (cc.scores or {}) if cc is not None else {}
        reasons = []
        for key, label in SCORE_LABELS.items():
            s = scores.get(key)
            if not isinstance(s, Mapping):
                continue
            fs = [finding_view(findings.get(fid)) for fid in _score_finding_ids(s)]
            reasons.append(
                {
                    "label": label,
                    "value": s.get("value"),
                    "how": str(s.get("how_judged") or ""),
                    "findings": [f for f in fs if f.found],
                    "finding_ids": _score_finding_ids(s),
                }
            )
        priority = r.get("priority")
        items.append(
            {
                "name": r.get("name") or (co.name if co is not None else "(unnamed company)"),
                "priority": priority,
                "priority_label": PRIORITY_LABELS.get(priority, "unscored"),
                "rank": scores.get("rank"),
                "country": r.get("country") or (co.country if co is not None else ""),
                "city": co.city if co is not None else "",
                "website": co.website if co is not None and (co.website or "").startswith("http") else "",
                "reasons": reasons,
                "flags": [words(f) for f in (scores.get("flags") or []) if isinstance(f, str)],
                "fit": fit_view(scores),  # QL-039: meets / fails / unknown per ranking criterion
                "scored": bool(reasons),
                "ids": {"campaign_company": r.get("campaign_company_id"), "company": r.get("company_id")},
                "summary": _company_summary(session, r.get("campaign_company_id")),
            }
        )
    order = sorted(items, key=lambda i: (i["priority"] or 99, i["rank"] or 9999, i["name"]))
    groups: list[dict[str, Any]] = []
    for it in order:
        label = it["priority_label"]
        if not groups or groups[-1]["label"] != label:
            groups.append(
                {
                    "label": label,
                    "hint": PRIORITY_HINTS.get(it["priority"], "no priority yet"),
                    "companies": [],
                }
            )
        groups[-1]["companies"].append(it)
    return groups


# ------------------------------------------------------------------------------------------ message sample


class SampleRows(list):
    """The sample's message rows, plus the whole batch's video count (``videos``: total, made, missing)."""

    videos: dict[str, Any]


def sample_view(session: Session, approval: Approval, *, clock: Clock) -> list[dict[str, Any]]:
    rows = list((approval.snapshot or {}).get("messages") or [])
    out = SampleRows()
    batch = session.scalars(
        select(MessageBatch).where(MessageBatch.sample_approval_id == approval.id)
    ).first()
    out.videos = batch_videos(session, batch.id if batch is not None else None)
    for r in rows:
        m = session.get(Message, r.get("message_id") or "")
        lead = session.get(Lead, m.lead_id) if m is not None else None
        person = session.get(Person, lead.person_id) if lead is not None else None
        cc = session.get(CampaignCompany, lead.campaign_company_id) if lead is not None else None
        co = session.get(Company, cc.company_id) if cc is not None else None
        claims = (
            list(session.scalars(select(MessageClaim).where(MessageClaim.message_id == m.id)))
            if m is not None
            else []
        )
        findings = _findings(session, {c.finding_id for c in claims if c.finding_id})
        claim_views = []
        for c in claims:
            if c.about == "offer" or c.allowlist_id:
                al = session.get(NumberAllowlist, c.allowlist_id) if c.allowlist_id else None
                allow = (al.text or f"{al.value:g} {al.unit}".strip()) if al is not None else ""
                claim_views.append({"claim": c.claim_text, "offer": True, "allow": allow, "finding": None})
            else:
                f = findings.get(c.finding_id or "")
                claim_views.append(
                    {"claim": c.claim_text, "offer": False, "allow": "", "finding": finding_view(f)}
                )
        gates = preview_gates(session, m, clock=clock, approval=approval) if m is not None else None
        # CW-061..CW-063: the wave, the role angle and why a message is not personal
        cw = dict(((m.gate_results or {}).get("copywriter") or {}) if m is not None else {})
        personal = dict(cw.get("personalisation") or {})
        copy_view = {
            "wave": cw.get("wave") or (lead.wave if lead is not None else None),
            "angle": words(str(cw.get("angle_key") or "")) if cw.get("angle_key") else "",
            "personal": personal.get("level") == "person",
            "personal_reason": str(personal.get("reason") or ""),
        }
        out.append(
            {
                "to_name": (person.full_name if person is not None else "") or "",
                "to_address": (cp.value_normalized if (cp := send_time_contact_point(session, m)) else "")
                if m is not None
                else "",
                "company": co.name if co is not None else "",
                "channel": r.get("channel") or (m.channel if m is not None else ""),
                # what is being approved is the snapshot text (editing it makes the approval stale)
                "subject": r.get("subject") or "",
                "body": r.get("body") or "",
                "edited": m is not None
                and ((m.subject or "") != (r.get("subject") or "") or m.body != r.get("body")),
                "missing": m is None,
                "video": video_status(m, session) if m is not None else None,
                "claims": claim_views,
                "gates": gates,
                "wave_info": copy_view,  # not "copy": Jinja would find dict.copy
                "ids": {"message": r.get("message_id"), "lead": r.get("lead_id")},
            }
        )
    return out


# ------------------------------------------------------------------------------------------ decisions


def value_table(v: Any) -> dict[str, Any]:
    """A proposed/default value as something a template can show: text, list, key-value or table."""
    if v is None:
        return {"type": "none"}
    if isinstance(v, list) and v and all(isinstance(x, Mapping) for x in v):
        cols: list[str] = []
        for x in v:
            for k in x:
                if k not in cols:
                    cols.append(k)
        if "rank" in cols:
            cols.remove("rank")
            cols.insert(0, "rank")
            v = sorted(v, key=lambda x: (x.get("rank") is None, x.get("rank") or 0))
        rows = [[_cell(k, x.get(k)) for k in cols] for x in v]
        return {"type": "table", "cols": [_col(k) for k in cols], "rows": rows}
    if isinstance(v, list):
        return {"type": "list", "items": [_cell("", x) for x in v]}
    if isinstance(v, Mapping):
        return {"type": "kv", "items": [(_col(k), _cell(k, x)) for k, x in v.items()]}
    return {"type": "text", "text": _cell("", v)}


def _col(k: str) -> str:
    return {"id": "Item", "rank": "Rank", "reason": "Why"}.get(k, words(k).capitalize())


def _cell(k: str, x: Any) -> str:
    if x is None:
        return "—"
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, (Mapping, list)):
        return scrub(json.dumps(x, ensure_ascii=False, default=str))
    s = str(x)
    if k == "id" or (s and " " not in s and "_" in s):
        s = words(s)
    return scrub(s)


def decision_view(session: Session, approval: Approval) -> dict[str, Any]:
    snap = dict(approval.snapshot or {})
    d = session.get(Decision, approval.subject_id) if approval.subject_type == "decision" else None
    get = (lambda k: getattr(d, k)) if d is not None else snap.get  # noqa: E731
    key = str(get("default_key") or snap.get("default_key") or "")
    log = session.get(DecisionLog, d.decision_log_id) if d is not None and d.decision_log_id else None
    options = [
        _cell("id", o) if not isinstance(o, Mapping) else _cell("", o)
        for o in (log.options_considered if log else [])
    ]
    fids = {str(x) for x in (get("evidence_finding_ids") or snap.get("evidence_finding_ids") or []) if x}
    findings = [finding_view(f) for f in _findings(session, fids).values()]
    scope_type = str(get("scope_type") or snap.get("scope_type") or "")
    scope_ref = get("scope_ref") or snap.get("scope_ref") or {}
    scope = SCOPE_TEXT.get(scope_type, words(scope_type))
    extra_scope = [
        f"{words(k)} {words(v)}" for k, v in (scope_ref or {}).items() if not UUID_RE.search(str(v))
    ]
    if extra_scope:
        scope += f" ({', '.join(extra_scope)})"
    confidence = get("confidence")
    try:
        conf_text = f"{round(float(confidence) * 100)}%" if confidence is not None else "—"
    except (TypeError, ValueError):
        conf_text = str(confidence)
    agent = str(get("agent") or snap.get("agent") or "")
    return {
        "agent": title_words(agent) if agent and not UUID_RE.search(agent) else "An agent",
        "key": key,
        "key_text": DEFAULT_KEY_TEXT.get(key, words(key).capitalize() or "A default"),
        "scope": scope,
        "current": value_table(get("default_value") if d is not None else snap.get("default_value")),
        "proposed": value_table(get("proposed_value") if d is not None else snap.get("proposed_value")),
        "reasoning": scrub(str(get("reasoning") or "")),
        "expected_effect": scrub(str(get("expected_effect") or "")),
        "cost": scrub(str(get("cost_estimate") or "")),
        "risk": scrub(str(get("risk") or "")),
        "confidence": conf_text,
        "options": options,
        "findings": findings,
    }


# ------------------------------------------------------------------------------------------ research plan

ROLE_TEXT = {"primary": "Main method", "supporting": "Supporting"}
_RULE_REF = re.compile(
    r"\s*\((?:[^()]*?\bPR-\d{3}\b[^()]*?)\)|\bPR-\d{3}(?:\s*(?:to|/|,|and)\s*PR-\d{3})*:?\s*"
)


def plain_text(value: Any) -> str:
    """Plain words for the page: rule codes (PR-031, "PR-026 to PR-033") stay under Details."""
    text = _RULE_REF.sub(" ", str(value or ""))
    return scrub(re.sub(r"\s{2,}", " ", text).replace(" .", ".").replace(" ;", ";").strip())


def research_plan_view(session: Session, approval: Approval) -> dict[str, Any]:
    """A research plan (owner decision M1) in plain words; ids and rule codes only under Details."""
    from paralax.agents.proxy_researcher.planner import METHOD_PLAIN, MOMENT_PLAIN
    from paralax.db.models import ResearchPlan

    row = session.get(ResearchPlan, approval.subject_id) if approval.subject_type == "research_plan" else None
    plan = dict(approval.snapshot or {})
    moment = dict(plan.get("moment") or {})
    methods = []
    for m in plan.get("methods") or []:
        name = str(m.get("method") or "")
        methods.append(
            {
                "name": scrub(str(m.get("plain") or METHOD_PLAIN.get(name, words(name)))),
                "role": ROLE_TEXT.get(str(m.get("role")), "Supporting"),
                "reason": plain_text(str(m.get("reason") or "")),
                "owner": m.get("source") == "owner",
                "not_built": not m.get("available", True),
                "key": name,
            }
        )
    new_methods = [
        {
            "name": scrub(str(n.get("plain") or n.get("what") or words(str(n.get("method") or "")))),
            "why": plain_text(str(n.get("why") or "")),
            "evidence": plain_text(str(n.get("evidence_format") or "")),
            "conduct": plain_text(str(n.get("conduct_check") or "")),
            "cost": plain_text(str(n.get("cost") or "")),
            "risk": plain_text(str(n.get("risk") or "")),
            "pilot": plain_text(str(n.get("pilot") or "")),
            "status": words(str(n.get("decision_status") or "to propose")),
            "key": str(n.get("method") or ""),
            "decision_id": str(n.get("decision_id") or ""),
        }
        for n in plan.get("new_methods") or []
    ]
    oi = dict(plan.get("owner_instructions") or {})
    refused = [
        {
            "instruction": scrub(str(r.get("instruction") or "")),
            "why": plain_text(str(r.get("why") or "")),
            "rule_name": scrub(str(r.get("rule_name") or "")),
            "alternative": plain_text(str(r.get("alternative") or "")),
            "rule": str(r.get("rule") or ""),
        }
        for r in oi.get("refused") or []
    ]
    followed = [
        scrub(str(f.get("instruction") or "")) for f in oi.get("followed") or [] if f.get("instruction")
    ]
    feeds = [
        scrub(f"{f.get('finding')}" + (f" ({f.get('use')})" if f.get("use") else ""))
        for f in plan.get("qualifier_feeds") or []
    ]
    return {
        "version": plan.get("version") or (row.version if row else None),
        "industry": scrub(str(plan.get("industry") or "")),
        "moment": plain_text(str(moment.get("sentence") or MOMENT_PLAIN.get(str(moment.get("moment")), ""))),
        "methods": methods,
        "new_methods": new_methods,
        "owner_text": scrub(str(oi.get("text") or "")),
        "followed": followed,
        "refused": refused,
        "sample_size": plain_text(str(plan.get("sample_size") or "")),
        "cost": plain_text(str(plan.get("expected_cost") or "")),
        "time": plain_text(str(plan.get("expected_time") or "")),
        "risks": [plain_text(r) for r in plan.get("risks") or []],
        "feeds": feeds,
        "fallback": plan.get("planned_by") == "fallback",
        "tech": {
            "research_plan_id": row.id if row else approval.subject_id,
            "planned_by": plan.get("planned_by") or "",
            "moment_key": moment.get("moment") or "",
            "metric": moment.get("metric") or "",
            "rule_ids": ", ".join(plan.get("rule_ids") or []),
            "methods": ", ".join(m["key"] for m in methods),
            "refused_rules": ", ".join(r["rule"] for r in refused),
            "new_method_decisions": ", ".join(f"{n['key']} {n['decision_id']}".strip() for n in new_methods),
        },
    }


# ------------------------------------------------------------------------------------------ generic


def readable(v: Any) -> Any:
    """A snapshot without ids: drop *_id / *_ids / id keys and any value that is an id."""
    if isinstance(v, Mapping):
        return {
            k: readable(x)
            for k, x in v.items()
            if not (k == "id" or k.endswith(("_id", "_ids", "_hash")))
            and not (isinstance(x, str) and UUID_RE.fullmatch(x))
        }
    if isinstance(v, list):
        return [readable(x) for x in v if not (isinstance(x, str) and UUID_RE.fullmatch(x))]
    if isinstance(v, str):
        return scrub(v)
    return v


def raw_details(approval: Approval) -> dict[str, Any]:
    return {
        "approval_id": approval.id,
        "subject": f"{approval.subject_type} {approval.subject_id}",
        "campaign_id": approval.campaign_id or "—",
        "requested_by": approval.requested_by or "—",
        "snapshot_hash": approval.snapshot_hash,
        "snapshot": json.dumps(
            approval.snapshot or {}, ensure_ascii=False, indent=1, sort_keys=True, default=str
        ),
    }


BAND_PLAIN = {
    "core": "Mon-Thu 10:00-12:00 Dubai time",
    "after_hours": "Mon-Thu 21:30-22:30 Dubai time (evening; off until you allow evening enquiries)",
}
LANG_PLAIN = {"en": "English", "ar": "Arabic (Gulf)"}
LISTING_PLAIN = {
    "car": "a real car from their own listing page (year, make and model)",
    "flat": "a real flat from their own listings (building and area)",
    "service": "a service named on their own website",
}


def enquiry_script_view(approval: Approval) -> dict[str, Any]:
    """A mystery-shop script exactly as the company could receive it (services.enquiry_scripts)."""
    s = dict(approval.snapshot or {})
    lines = [
        {"n": i + 1, "text": m.get("text") or "", "asks": ", ".join(m.get("asks") or [])}
        for i, m in enumerate(s.get("messages") or [])
    ]
    return {
        "script": f"{s.get('script_id')} {s.get('version')}",
        "archetype": f"{s.get('archetype_id')}: {str(s.get('type') or '').replace('_', ' ')}",
        "language": LANG_PLAIN.get(str(s.get("language")), str(s.get("language") or "")),
        "rtl": str(s.get("language")) == "ar",
        "band": BAND_PLAIN.get(str(s.get("band")), str(s.get("band") or "")),
        "listing": LISTING_PLAIN.get(str(s.get("listing_kind")), "nothing to fill"),
        "story": "; ".join(f"{k}: {v}" for k, v in (s.get("story") or {}).items()),
        "lines": lines,
        "closing": s.get("closing_line") or "",
        "bot_answer": s.get("bot_answer") or "",
    }


def build_view(session: Session, approval: Approval, *, clock: Clock) -> dict[str, Any]:
    view: dict[str, Any] = {"raw": raw_details(approval)}
    kind = approval.kind
    if kind == "brief":
        brief = session.get(Brief, approval.subject_id) if approval.subject_type == "brief" else None
        view["brief"] = brief
    elif kind == "target_list":
        view["groups"] = target_list_view(session, approval)
    elif kind == "message_sample":
        view["messages"] = sample_view(session, approval, clock=clock)
        view["batch_size"] = (approval.snapshot or {}).get("batch_size")
    elif kind == "decision":
        view["decision"] = decision_view(session, approval)
    elif kind == "research_plan":
        view["plan"] = research_plan_view(session, approval)
    elif kind == "enquiry_script":
        view["script"] = enquiry_script_view(approval)
    else:
        view["generic"] = readable(approval.snapshot or {})
    view["requested_by"] = _requester(session, approval.requested_by or "")
    return view


def _requester(session: Session, requester: str) -> str:
    """'pipeline' -> 'Pipeline'; 'stub:research' -> 'Stub research'; a user id -> the user's name."""
    if not requester:
        return "someone"
    if UUID_RE.fullmatch(requester):
        user = session.get(User, requester)
        return user.name if user is not None else "a team member"
    return title_words(requester.replace(":", " "))
