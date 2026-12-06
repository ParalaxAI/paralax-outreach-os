"""Agent 9, the Copywriter: a different message for every person that earns a reply before it asks.

Input ``{lead_id, step: jab1|jab2_report|jab3_insight|right_hook|followup, channel: email|whatsapp|
linkedin_note|linkedin_message, batch_id?, variant_id?, sender?, links?, language?}``. With a database the
lead, person card, company, latest report, findings, approved brief + allow-list, colleagues' messages and the
prior thread are loaded; without one (the eval harness) the case-shaped record is the input itself.

Flow: information skill -> deviations (Gate 4) -> sales-copy skill (LLM) -> humanizer -> self-check with the
gate code -> one rewrite with the reasons -> hand over, or escalate. Every job ends in ``write``,
``propose_deviation`` (the default message is still written) or ``escalate`` (no message).
The agent never writes to the database: ``persist.persist`` stores the drafted message.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select

from paralax.agents.base import AgentContext, AgentResult, LoggedDecision, ProposedDecision
from paralax.agents.copywriter import checks as _checks  # noqa: F401  (registers the hard checks)
from paralax.agents.copywriter import humanizer, self_check, writer
from paralax.agents.copywriter.information import (
    GATE_CHANNEL,
    CopyBrief,
    build_brief,
    fixture_links,
)
from paralax.agents.copywriter.schemas import MessageDraft
from paralax.agents.registry import register_agent
from paralax.services.campaign_options import offer_led_first_touch

AGENT_NAME = "copywriter"
VERSION = "1.0"


# --------------------------------------------------------------------------------------------- loading


def _is_case_shaped(inp: Mapping[str, Any]) -> bool:
    return isinstance(inp.get("company"), Mapping) and isinstance(inp.get("person"), Mapping)


def load_input(ctx: AgentContext, inp: Mapping[str, Any]) -> dict[str, Any]:
    """The case-shaped record for this job (from the input itself, or from the database)."""
    if _is_case_shaped(inp):
        raw = dict(inp)
        if ctx.session is None:
            raw["_case_mode"] = True  # the peer count in the record is trusted (pass.yaml numbers_traced)
            if not raw.get("links"):
                raw["links"] = fixture_links(
                    str((raw.get("company") or {}).get("name") or ""),
                    str((raw.get("sender") or {}).get("name") or ""),
                )
        return raw
    if ctx.session is None:
        raise ValueError("copywriter: a lead_id job needs a database session")
    lead_id = inp.get("lead_id") or ctx.lead_id
    if not lead_id:
        raise ValueError("copywriter: input needs lead_id")
    return load_from_db(ctx, {**inp, "lead_id": lead_id})


def _linkedin_accepted(s: Any, lead: Any) -> bool:
    """Did this person accept our LinkedIn connection request? The acceptance is stored on the person's
    LinkedIn contact point (``ContactPoint.linkedin_connected_at`` and the ``linkedin.connection_accepted``
    event, recorded against the contact point by ``chat_sends.mark_linkedin_connected``), not on the lead."""
    from paralax.db.models import ContactPoint, Event

    cps = list(
        s.scalars(
            select(ContactPoint).where(
                ContactPoint.person_id == lead.person_id,
                ContactPoint.channel == "linkedin",
                ContactPoint.erased_at.is_(None),
            )
        )
    )
    if any(cp.linkedin_connected_at is not None for cp in cps):
        return True
    ev = Event
    on_lead = (ev.entity_id == lead.id) & ev.type.like("%accepted%")
    on_cp = ev.entity_id.in_([cp.id for cp in cps]) & (ev.type == "linkedin.connection_accepted")
    return bool(s.scalar(select(func.count(ev.id)).where(on_lead | on_cp)))


def load_from_db(ctx: AgentContext, inp: Mapping[str, Any]) -> dict[str, Any]:
    from paralax.db.models import (
        Brief,
        Campaign,
        CampaignCompany,
        Company,
        Finding,
        Industry,
        Lead,
        Message,
        MessageClaim,
        NumberAllowlist,
        Person,
        Report,
        User,
    )
    from paralax.domain.evidence import allowlist_from_brief
    from paralax.domain.mystery_shop import disclosure_for_company

    s = ctx.session
    assert s is not None
    lead = s.get(Lead, inp["lead_id"])
    if lead is None:
        raise ValueError(f"copywriter: unknown lead {inp['lead_id']}")
    person = s.get(Person, lead.person_id)
    cc = s.get(CampaignCompany, lead.campaign_company_id)
    company = s.get(Company, cc.company_id) if cc is not None else None
    campaign = s.get(Campaign, lead.campaign_id)
    if person is None or cc is None or company is None or campaign is None:
        raise ValueError(f"copywriter: lead {lead.id} is missing its person, company or campaign")
    industry = s.get(Industry, cc.industry_id) if cc.industry_id else None
    brief = s.get(Brief, campaign.approved_brief_id) if campaign.approved_brief_id else None
    if brief is not None and (brief.approved_at is None or brief.campaign_id != campaign.id):
        brief = None
    report = s.scalars(
        select(Report)
        .where(Report.campaign_company_id == cc.id)
        .order_by(Report.version.desc(), Report.created_at.desc())
        .limit(1)
    ).first()

    findings = s.scalars(
        select(Finding)
        .where(Finding.company_id == company.id)
        .where((Finding.campaign_id.is_(None)) | (Finding.campaign_id == campaign.id))
        .order_by(Finding.observed_at.desc())
    ).all()
    f_rows = [
        {
            "id": f.id,
            "finding_id": f.id,
            "kind": f.kind,
            "method": f.method,
            "metric_key": f.metric_key,
            "value_num": f.value_num,
            "unit": f.unit,
            "text": f.text,
            "source_url": f.source_url,
            "observed_at": f.observed_at,
            "stale_after": f.stale_after,
            "company_id": f.company_id,
            "person_id": f.person_id,
            "extra": f.extra or {},
        }
        for f in findings
        if not f.person_id or f.person_id == person.id
    ]

    allow: list[dict[str, Any]] = []
    if brief is not None:
        for a in s.scalars(
            select(NumberAllowlist).where(
                NumberAllowlist.campaign_id == campaign.id, NumberAllowlist.brief_id == brief.id
            )
        ):
            allow.append({"id": a.id, "value": a.value, "unit": a.unit})
        for a in allowlist_from_brief(brief):
            allow.append({"id": None, "value": a.value, "unit": a.unit})

    others = s.scalars(
        select(Message.body)
        .join(Lead, Lead.id == Message.lead_id)
        .join(CampaignCompany, CampaignCompany.id == Lead.campaign_company_id)
        .where(
            CampaignCompany.company_id == company.id,
            Message.lead_id != lead.id,
            Message.direction == "out",
            Message.status.not_in(("blocked", "failed")),
        )
    ).all()
    structures = [  # CW-066: the shapes colleagues at this company already got
        str(((g or {}).get("copywriter") or {}).get("structure") or "")
        for g in s.scalars(
            select(Message.gate_results)
            .join(Lead, Lead.id == Message.lead_id)
            .join(CampaignCompany, CampaignCompany.id == Lead.campaign_company_id)
            .where(
                CampaignCompany.company_id == company.id,
                Message.lead_id != lead.id,
                Message.direction == "out",
                Message.status.not_in(("blocked", "failed")),
            )
        )
    ]
    other_names = s.scalars(
        select(Company.name)
        .join(CampaignCompany, CampaignCompany.company_id == Company.id)
        .where(CampaignCompany.campaign_id == campaign.id, Company.id != company.id)
    ).all()

    msgs = s.scalars(select(Message).where(Message.lead_id == lead.id)).all()
    thread = []
    for m in sorted(msgs, key=lambda m: m.sent_at or m.received_at or m.created_at):
        if m.direction == "out" and m.status not in ("sending", "sent", "delivered"):
            continue
        meta = (m.gate_results or {}).get("copywriter") or {}
        ids = s.scalars(
            select(MessageClaim.finding_id).where(
                MessageClaim.message_id == m.id, MessageClaim.finding_id.is_not(None)
            )
        ).all()
        thread.append(
            {
                "from": "us" if m.direction == "out" else "them",
                "channel": meta.get("channel") or m.channel,
                "step": meta.get("step"),
                "text": m.body,
                "at": m.sent_at or m.received_at or m.created_at,
                "finding_ids": list(ids),
            }
        )
    accepted = bool(inp.get("linkedin_connected")) or _linkedin_accepted(s, lead)

    card = dict(person.card or {})
    # each card hook gets the id of the finding that backs it (copywriter.hooks), so the personal line is
    # cited like any finding; a hook with no backing record is cut (``hooks_need_record``)
    from paralax.agents.copywriter.hooks import backing_finding_id

    for key in ("hooks", "talking_points"):
        if key in card:
            card[key] = [
                {**h, "finding_id": backing_finding_id(h, f_rows, person.id)}
                for h in card.get(key) or []
                if isinstance(h, dict)
            ]
    first = str(card.get("first_name") or (person.full_name or "").split(" ")[0]).strip()
    # Sender and signature come from the approved brief first (owner note 2026-11-09), never a placeholder.
    sender = dict(inp.get("sender") or {})
    if brief is not None and (brief.sender_name or "").strip():
        sender["name"] = brief.sender_name.strip()
        sender["company"] = (brief.sender_company or "").strip() or sender.get("company") or "Paralax"
    if brief is not None and (brief.sender_signature or "").strip():
        sender["signature"] = brief.sender_signature.strip()
    if not sender.get("name") and campaign.owner_user_id:
        owner = s.get(User, campaign.owner_user_id)
        if owner is not None and (owner.name or "").strip():
            sender["name"] = owner.name.split()[0]
    links = dict(inp.get("links") or {})
    if report is not None and str(report.blob_key or "").startswith(("http://", "https://")):
        links.setdefault("report", report.blob_key)
    elif report is not None:
        from paralax.core.config import get_settings
        from paralax.services.report_links import report_url

        if url := report_url(get_settings(), report.id):  # the signed public address, when one is configured
            links.setdefault("report", url)
    if brief is not None and isinstance(brief.limits, dict) and brief.limits.get("booking_link"):
        links.setdefault("booking", str(brief.limits["booking_link"]))

    return {
        "lead_id": lead.id,
        "lead_state": lead.state,
        "suppressed": person.erased_at is not None,
        "step": inp.get("step"),
        "channel": inp.get("channel"),
        "language": inp.get("language") or "",
        "batch_id": inp.get("batch_id"),
        "variant_id": inp.get("variant_id"),
        "is_first_touch": inp.get("is_first_touch", (inp.get("step") or "jab1") == "jab1"),
        "sender": {
            "name": sender.get("name") or "",
            "company": sender.get("company") or "Paralax",
            "signature": sender.get("signature") or "",
        },
        "company": {
            "id": company.id,
            "name": company.name,
            "city": company.city,
            "country": company.country or "AE",
            "industry": industry.name if industry is not None else "",
        },
        "person": {
            "id": person.id,
            "first_name": first,
            "title": person.title,
            "wave": lead.wave,
            "is_company_contact": person.is_company_contact,
            "language_pref": person.language_pref,
            "erased_at": person.erased_at,
            "card": card,
        },
        "findings": f_rows,
        "peers": {
            "count": report.peers if report is not None else None,
            "label": card.get("peer_label") or (industry.name if industry is not None else ""),
        },
        "headline_finding_id": report.headline_finding_id if report is not None else None,
        "report_headline": report.headline if report is not None else "",
        "offer": {"text": brief.offer if brief is not None else "", "allowlist": allow},
        # owner, 6 Dec 2026: the campaign allows a first message that leads with the offer's result (CW-070)
        "offer_led_ok": offer_led_first_touch(campaign),
        "other_messages_same_company": list(others),
        "other_structures_same_company": [x for x in structures if x],
        "other_company_names": list(other_names),
        "prior_thread": thread,
        "linkedin_connected": accepted,
        "links": links,
        "hooks_need_record": True,
        # CW-065: a mystery-shop enquiry here ended with the AI-assistant disclosure -> say it was ours
        "mystery_shop_disclosure": disclosure_for_company(s, company.id),
        # the company summary (services/company_summary): what they are, how they work, cited pain points
        "company_summary": _company_summary(s, cc.id),
    }


def _company_summary(session: Any, campaign_company_id: str) -> dict[str, Any] | None:
    from paralax.services.company_summary import for_copywriter

    return for_copywriter(session, campaign_company_id)


# --------------------------------------------------------------------------------------------- deviations

PROPOSAL_TEXT = {
    "voice_note": (
        "Send this step as a short WhatsApp voice note read from the fallback text, instead of text",
        "a better chance the insight is heard; it matches how they communicate (SOP §10: voice notes "
        "lift trust)",
        "about 5 minutes of the sender's time to record",
        "voice notes are non-default (PROJECT_CONTEXT §3a, conflict C5); Arabic needs a fluent speaker",
    ),
    "personal_video_outside_jab2": (
        "Record a 60-second video showing how the agent would answer their own enquiry, as asked, "
        "and send it "
        "with this step",
        "a higher chance they book the walkthrough: they asked to see it working",
        "about 15 minutes of the founder's time to record",
        "a demo can over-promise: show only allow-listed capabilities; no video in a first message",
    ),
}
_BREAKS_LOCKED_FIRST_TOUCH = frozenset({"voice_note", "personal_video_outside_jab2", "inmail"})


def deviation_key(kind: str, brief: CopyBrief) -> str:
    if kind == "voice_note":
        return "jab3.form" if brief.step == "jab3_insight" else "channels.whatsapp.voice_note_default"
    if kind == "longer_message":
        return f"content.max_words.{brief.channel}"
    if kind == "inmail":
        return "channels.linkedin_message.inmail_default"
    return f"deviation.{kind}"


def _proposed_value(kind: str, key: str, given: Any, brief: CopyBrief) -> Any:
    if given not in (None, "", {}):
        return given
    if key == "jab3.form":
        return "voice_note"
    if key.endswith("_default"):
        return True
    return {"step": brief.step, "channel": brief.channel, "action": kind}


@dataclass
class DeviationPlan:
    proposals: list[ProposedDecision] = field(default_factory=list)
    views: list[dict[str, Any]] = field(default_factory=list)
    applied_decision_ids: list[str] = field(default_factory=list)
    applied: list[dict[str, Any]] = field(default_factory=list)
    logged: list[LoggedDecision] = field(default_factory=list)


def plan_deviations(ctx: AgentContext, brief: CopyBrief, candidates: list[dict[str, Any]]) -> DeviationPlan:
    """Gate 4: a non-default move becomes a ProposedDecision unless an approved decision or policy covers it.
    A move that would break a locked rule is never proposed (CW-059)."""
    from paralax.services.decisions import is_locked_key

    plan = DeviationPlan()
    proposable = set(ctx.defaults.get("deviation.proposable") or [])
    locked_extra = ctx.knowledge.locked_keys if ctx.knowledge is not None else ()
    scope_ref = {k: v for k, v in (("lead_id", brief.lead_id),) if v}
    if brief.company_id and brief.company_id != "case-company":
        scope_ref["company_id"] = brief.company_id
    seen: set[str] = set()
    for cand in candidates:
        kind = str(cand.get("kind") or "")
        key = deviation_key(kind, brief)
        if not kind or key in seen:
            continue
        seen.add(key)
        if kind not in proposable:
            plan.logged.append(
                LoggedDecision(
                    choice=f"ignored deviation {kind}",
                    reasoning="not in deviation.proposable",
                    rule_ids=["CW-059"],
                    lead_id=brief.lead_id,
                )
            )
            continue
        breaks = brief.is_first_touch and kind in _BREAKS_LOCKED_FIRST_TOUCH
        if breaks or is_locked_key(key, extra=locked_extra):
            plan.logged.append(
                LoggedDecision(
                    choice=f"not proposed: {kind}",
                    reasoning="would break a locked rule (no links, attachments or media in message 1)",
                    rule_ids=["CW-059", "CW-021"],
                    lead_id=brief.lead_id,
                )
            )
            continue
        value = _proposed_value(kind, key, cand.get("proposed_value"), brief)
        prior = ctx.prior_decision(key, scope_ref=scope_ref or None)
        if prior is not None:
            if prior.status == "approved":
                plan.applied_decision_ids.append(prior.id)
                plan.applied.append(
                    {"kind": kind, "default_key": key, "value": prior.proposed_value, "decision_id": prior.id}
                )
            else:
                plan.logged.append(
                    LoggedDecision(
                        choice=f"default kept for {key}",
                        reasoning=f"decision {prior.id} is {prior.status}",
                        rule_ids=["CW-059"],
                        lead_id=brief.lead_id,
                    )
                )
            continue
        source = ctx.defaults.source(key)
        if source.startswith("policy:") and ctx.defaults.get(key) == value:
            plan.applied.append({"kind": kind, "default_key": key, "value": value, "policy_id": source[7:]})
            continue
        what, effect, cost, risk = PROPOSAL_TEXT.get(
            kind,
            (
                f"{kind.replace('_', ' ')} for this {brief.step}",
                "a higher reply rate for this person",
                "small",
                "departs from the approved default",
            ),
        )
        what = str(cand.get("what") or what)
        why = str(cand.get("reasoning") or f"the thread asks for it: {cand.get('evidence', '')!r}")
        evidence_ids = [str(x) for x in cand.get("evidence_finding_ids") or []] or [
            f.finding_id or f.id for f in (brief.headline, brief.insight) if f is not None
        ]
        pd = ProposedDecision(
            default_key=key,
            proposed_value=value,
            scope_type="lead",
            scope_ref=scope_ref,
            reasoning=why,
            evidence_finding_ids=evidence_ids,
            options_considered=[ctx.defaults.get(key), value],
            expected_effect=str(cand.get("expected_effect") or effect),
            cost_estimate=str(cand.get("cost") or cost)[:200],
            risk=str(cand.get("risk") or risk),
            confidence=float(cand.get("confidence") or 0.6),
        )
        plan.proposals.append(pd)
        plan.views.append(
            {
                "kind": kind,
                "default_key": key,
                "default_value": ctx.defaults.get(key),
                "proposed_value": value,
                "what": what,
                "why": why,
                "evidence": {"finding_ids": evidence_ids, "thread": cand.get("evidence", "")},
                "expected_effect": pd.expected_effect,
                "cost": pd.cost_estimate,
                "risk": pd.risk,
                "fallback_message": None,  # filled with the default message once it is written
            }
        )
    return plan


# --------------------------------------------------------------------------------------------- the agent


MAX_ATTEMPTS = 3  # the first draft plus two rewrites


@register_agent(AGENT_NAME)
class Copywriter:
    name = AGENT_NAME
    version = VERSION

    def run(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
        raw = load_input(ctx, inp)
        now = ctx.clock.now()
        brief = build_brief(raw, defaults=ctx.defaults, now=now)
        # the company summary's pain points, kept only where they cite facts this brief may use
        brief.company_summary = writer.summary_view(raw.get("company_summary"), brief)
        if brief.escalation:
            return self._escalate(brief, brief.escalation, [brief.escalation_detail])

        plan = plan_deviations(ctx, brief, list(brief.signals))
        for a in plan.applied:  # an approved longer message raises the limit for this message
            if str(a["default_key"]).startswith("content.max_words.") and isinstance(a["value"], int):
                brief.limits["max_words"] = a["value"]

        draft = writer.write(ctx.llm, kb=ctx.knowledge, defaults=ctx.defaults, brief=brief)
        msg = self._finalize(ctx, brief, draft)
        first_failures = self_check.check(msg, brief, defaults=ctx.defaults, now=now)
        attempts = 1
        failures = first_failures
        # Up to two rewrites (14 Nov 2026; was one). The last one also gets the exact facts it may cite,
        # because most refusals were a number or a claim the checker could not trace. Then a person decides.
        while failures and attempts < MAX_ATTEMPTS:
            feedback = [self_check.explain(r, brief) for r in failures]
            if any(r.startswith("copy:note_too_long") for r in failures):
                feedback.append(writer.note_length_hint(brief, str(msg.get("body") or "")))
            if attempts == MAX_ATTEMPTS - 1:
                feedback.append(writer.claims_table(brief))
            draft = writer.write(
                ctx.llm,
                kb=ctx.knowledge,
                defaults=ctx.defaults,
                brief=brief,
                feedback=feedback,
                previous=draft,
            )
            msg = self._finalize(ctx, brief, draft)
            attempts += 1
            failures = self_check.check(msg, brief, defaults=ctx.defaults, now=now)
        if failures:
            return self._escalate(
                brief,
                "self_check_failed",
                failures,
                first_failures=first_failures,
                plan=plan,
                attempts=attempts,
            )

        # deviations the writer suggests (still written as the default meanwhile)
        if draft.deviation is not None:
            extra = plan_deviations(ctx, brief, [{**draft.deviation.model_dump(), "evidence": ""}])
            known = {p.default_key for p in plan.proposals}
            for p, v in zip(extra.proposals, extra.views, strict=True):
                if p.default_key not in known:
                    plan.proposals.append(p)
                    plan.views.append(v)
            plan.logged += extra.logged
            plan.applied += extra.applied
            plan.applied_decision_ids += extra.applied_decision_ids
        for v in plan.views:
            v["fallback_message"] = msg["body"]
        msg["applied_decision_ids"] = list(dict.fromkeys(plan.applied_decision_ids))

        decision = "propose_deviation" if plan.proposals else "write"
        personal = self._personalisation(brief, msg)
        msg["personalisation"] = personal
        msg["quality"] = self._quality(ctx, brief, msg)
        rule_ids = list(
            dict.fromkeys(brief.rule_ids + msg["rule_ids"] + (["CW-059"] if plan.proposals else []))
        )
        headline = brief.headline.id if brief.headline else None
        proof = brief.proof.id if brief.proof else None
        hook = "yes" if msg.get("hook_used") else "none"
        cut = "; ".join(brief.cut_lines) or "none"
        # CW-063: the decision log says why a message is not personal (also on the message, see persist)
        personal_line = (
            f"personal line: company-level angle ({personal['reason_code']}: {personal['reason']}); "
            if personal.get("level") == "company"
            else "personal line: yes; "
        )
        if personal.get("level") == "company" and not brief.is_company_contact:
            rule_ids = list(dict.fromkeys([*rule_ids, "CW-063"]))
        logged = [
            LoggedDecision(
                choice=decision,
                options_considered=[f.id for f in brief.usable_facts()],
                reasoning=(
                    f"{brief.step} on {brief.channel} for a {brief.role} (wave {brief.wave}); "
                    f"angle {msg.get('angle_key')}; {personal_line}"
                    f"headline {headline}, proof {proof}, hook {hook}; cut: {cut}"
                ),
                confidence=0.8,
                inputs_summary=f"lead {brief.lead_id} step {brief.step} channel {brief.channel}",
                lead_id=brief.lead_id,
                rule_ids=rule_ids,
            ),
            *plan.logged,
        ]
        human_tasks = []
        for a in plan.applied:
            if a["kind"] in ("voice_note", "personal_video_outside_jab2"):
                human_tasks.append(
                    {
                        "kind": "record_video"
                        if a["kind"] == "personal_video_outside_jab2"
                        else "manual_review",
                        "reason": (
                            f"approved {a['kind']} for this {brief.step}: record it from the message text"
                        ),
                    }
                )
        output = {
            "decision": decision,
            "reason": None,
            "reasons": [],
            "lead_id": brief.lead_id,
            "step": brief.step,
            "channel": brief.channel,
            "batch_id": brief.batch_id,
            "playbook_version_id": ctx.playbook_version_id,
            "is_reply_context": self_check.is_reply_context(brief),
            "message": msg,
            "proposal": plan.views[0] if plan.views else None,
            "proposals": plan.views,
            "applied": plan.applied,
            "applied_decision_ids": msg["applied_decision_ids"],
            "self_check": {"passed": True, "attempts": attempts, "first_failures": first_failures},
            "information": self._info(brief),
        }
        from paralax.services import trail

        basis = [trail.finding(str(c["finding_id"])) for c in msg.get("claims") or [] if c.get("finding_id")]
        angle = msg.get("angle_key") or msg.get("angle") or "none"
        basis += [trail.rule(r) for r in rule_ids]
        ctx.trail.output(
            "message",
            "ref:message",
            intent=f"{brief.step} on {brief.channel}: angle {angle}",
            based_on=basis,
            lead_id=brief.lead_id,
        )
        return AgentResult(
            output=output,
            proposed_decisions=plan.proposals,
            logged_decisions=logged,
            human_tasks=human_tasks,
        )

    # ------------------------------------------------------------------ helpers

    def _finalize(self, ctx: AgentContext, brief: CopyBrief, draft: MessageDraft) -> dict[str, Any]:
        """Humanizer pass, claims mapped, opt-out appended: the message exactly as the gates will see it."""
        claims = [c.model_dump() for c in draft.claims]
        h = humanizer.humanize(draft.body, draft.subject, claims, brief=brief, defaults=ctx.defaults)
        body, subject = h.body, h.subject
        issues = humanizer.residual_issues(body, subject, brief=brief, defaults=ctx.defaults)
        if issues and ctx.llm is not None:
            rules = "\n".join(
                f"[{r.id}] {r.name}: {r.rule}"
                for r in (ctx.knowledge.rules if ctx.knowledge is not None else [])
                if r.id.startswith("HU-")
            )
            out = humanizer.llm_humanize(
                ctx.llm,
                body=body,
                subject=subject,
                claims=h.claims,
                issues=issues,
                brief=brief,
                rules_text=rules,
            )
            if out is not None:
                body, subject = out.body, out.subject or subject
        updated = draft.model_copy(
            update={
                "claims": [
                    c.model_copy(update={"claim_text": hc.get("claim_text") or c.claim_text})
                    for c, hc in zip(draft.claims, h.claims, strict=True)
                ]
            }
        )
        resolved = writer.resolve_claims(updated, brief, body)
        msg = writer.assemble(body=body, subject=subject, draft=updated, brief=brief, claims=resolved)
        msg["humanizer_changes"] = h.changes
        return msg

    @staticmethod
    def _quality(ctx: AgentContext, brief: CopyBrief, msg: dict[str, Any]) -> dict[str, Any]:
        """How close this message is to the campaign's others (a signal for the owner, never a gate)."""
        if ctx.session is None or not brief.lead_id:
            return {}
        try:
            from paralax.agents.copywriter.information import STEPS
            from paralax.agents.copywriter.quality import template_signal

            return template_signal(
                ctx.session,
                lead_id=brief.lead_id,
                step_index=STEPS.index(brief.step),
                gate_channel=brief.gate_channel,
                body=str(msg.get("body") or ""),
                own_names=[brief.company_name, brief.first_name, brief.sender_name],
            )
        except Exception:  # noqa: BLE001 - a signal must never stop a message
            return {}

    @staticmethod
    def _personalisation(brief: CopyBrief, msg: dict[str, Any]) -> dict[str, Any]:
        """CW-063 after writing: a usable hook the message did not use is recorded too."""
        personal = dict(brief.personalisation)
        if personal.get("level") == "person" and not msg.get("hook_used"):
            angle = brief.angle.label if brief.angle is not None else brief.role
            personal = {
                "level": "company",
                "reason_code": "hook_not_used",
                "reason": f"the writer left the personal line out; company-level {angle} angle used instead",
                "hook_source_url": brief.hook.source_url if brief.hook is not None else None,
            }
        return personal

    def _info(self, brief: CopyBrief) -> dict[str, Any]:
        return {
            "role": brief.role,
            "wave": brief.wave,
            "angle": brief.angle.view() if brief.angle is not None else None,
            "personalisation": dict(brief.personalisation),
            "headline": brief.headline.id if brief.headline else None,
            "proof": brief.proof.id if brief.proof else None,
            "insight": brief.insight.id if brief.insight else None,
            "new_fact_ids": [f.id for f in brief.new_facts],
            "hook": brief.hook.source_url if brief.hook else None,
            "hook_finding_id": brief.hook.finding_id if brief.hook else None,
            "referrer": brief.referrer,
            "close_out": brief.closeout,
            "cut_lines": brief.cut_lines,
            "gate_channel": GATE_CHANNEL[brief.channel],
        }

    def _escalate(
        self,
        brief: CopyBrief,
        reason: str,
        details: list[str],
        *,
        first_failures: list[str] | None = None,
        plan: DeviationPlan | None = None,
        attempts: int = 2,
    ) -> AgentResult:
        detail = "; ".join(d for d in details if d)
        output = {
            "decision": "escalate",
            "reason": reason,
            "reasons": [reason, *[d for d in details if d]],
            "lead_id": brief.lead_id,
            "step": brief.step,
            "channel": brief.channel,
            "batch_id": brief.batch_id,
            "information": self._info(brief),
        }
        if first_failures is not None:
            output["self_check"] = {"passed": False, "attempts": attempts, "first_failures": first_failures}
        rule_ids = list(dict.fromkeys(brief.rule_ids + ["CW-060"]))
        return AgentResult(
            output=output,
            logged_decisions=[
                LoggedDecision(
                    choice="escalate",
                    options_considered=["write", "propose_deviation", "escalate"],
                    reasoning=f"{reason}: {detail}"[:2000],
                    confidence=0.9,
                    inputs_summary=f"lead {brief.lead_id} step {brief.step} channel {brief.channel}",
                    lead_id=brief.lead_id,
                    rule_ids=rule_ids,
                ),
                *(plan.logged if plan is not None else []),
            ],
            human_tasks=[
                {"kind": "manual_review", "reason": f"copywriter escalation ({reason}): {detail}"[:2000]}
            ],
        )
