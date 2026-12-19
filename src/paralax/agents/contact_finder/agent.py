"""Agent 7: Contact Finder. A verified contact detail for every person, on every planned channel (SOP).

Input shapes:
- ``{"campaign_company_id": ..., "retry_unknown"?: n}``: the live path, for a company on the APPROVED target
  list (anything else is refused, fail closed). Today the company-level contact is what must work end to end
  (revised plan, 10 Nov 2026): the company's published business numbers (its website, Google listing, listing
  sites; Market Mapper stored them unverified) are checked live on WhatsApp through ``whatsapp_check``, its
  role emails through ``email_verifier``; named people (Buyer Mapper, Day 5) go through the same engine with
  emails, numbers and a LinkedIn read through the budgeted reader (``provider_ref`` kept for LinkedIn sends).
  Free sources first; a paid ``contact_vendor`` step only when one is bound and a budget is approved.
- the test-set shapes (``person`` / ``people`` + ``candidates`` with recorded tool answers, ``campaigns``
  A/B, ``type: bakeoff | bakeoff_plan | credit_batches``): ``inline.py`` runs the same engine.

The agent never contacts anyone (no chat, no test message), never reads or writes ``campaign.options``, never
stores a field outside ``defaults.data.store_only``, never stores or looks up a suppressed value, and skips
erased people. Every choice is logged with its rule ids. The LLM is not needed: every rule here is
deterministic; the LLM judge grades the test set.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from paralax.agents.base import AgentContext, AgentResult, LoggedDecision, ProposedDecision
from paralax.agents.contact_finder import checks as _checks  # noqa: F401  (registers the hard checks)
from paralax.agents.contact_finder.bakeoff import bakeoff, credit_batches, validate_plan
from paralax.agents.contact_finder.engine import (
    COMPANY_CONTACT,
    Candidate,
    CompanyInfo,
    Env,
    Finder,
    LIRefused,
    PersonInfo,
    summarise,
)
from paralax.agents.contact_finder.inline import run_scenario
from paralax.agents.contact_finder.rules import Source, as_dt, classify_source_string, data_regime
from paralax.agents.registry import register_agent
from paralax.orchestrator.errors import Permanent
from paralax.services import trail

AGENT = "contact_finder"
COMPANY_PLAN = ["whatsapp", "email", "phone"]  # WhatsApp first (owner, 10 Nov 2026); phone = record only
PERSON_PLAN = ["whatsapp", "email", "linkedin"]
SN_GAP = "current position and recent activity are needed to verify the profile (CF-029)"
SOURCE_RANK = {"company_website": 0, "google_listing": 1, "public_listing": 2, "person_published": 0}


def defaults_sha256(ctx: AgentContext) -> str:
    blob = json.dumps(
        {"base": ctx.defaults.base, "policies": ctx.defaults.policies}, sort_keys=True, default=str
    )
    return hashlib.sha256(blob.encode()).hexdigest()


def _version(ctx: AgentContext) -> dict[str, str]:
    kb = ctx.knowledge
    return {
        "playbook": kb.version.lstrip("v") if kb else str(ctx.defaults.get("playbook_version")),
        "defaults_sha256": defaults_sha256(ctx),
    }


# Agent trail (owner, 29 Nov 2026): the rule behind each kind of detail the Finder left out.
SKIP_RULES = {
    "skipped_unplanned_channel": ("CF-003", "not on this person's channel plan"),
    "suppressed": ("CF-045", "on the do-not-contact list"),
    "forbidden_source": ("CF-006", "its source is not lawful, public or contracted"),
    "no_source": ("CF-004", "it has no source"),
    "skipped_channel_already_verified": ("CF-037", "this channel is already verified"),
    "dropped_invalid_email": ("CF-008", "not a valid email address"),
    "pattern_skipped_catch_all": ("CF-012", "a guessed address on a catch-all domain"),
    "dropped_invalid_number": ("CF-019", "not a valid number"),
    "not_whatsapp_candidate": ("CF-020", "not a mobile number"),
    "linkedin_not_read": ("CF-030", "LinkedIn reading is not available"),
}


def _trail_skips(ctx: AgentContext, run_log: list[dict[str, Any]]) -> None:
    from paralax.services import trail

    for x in run_log or []:
        rule_and_words = SKIP_RULES.get(str(x.get("action") or ""))
        if rule_and_words is None:
            continue
        rule_id, words = rule_and_words
        channel = str(x.get("channel") or "")
        ctx.trail.skip(f"a {channel + ' ' if channel else ''}detail: {words}", trail.rule(rule_id))


def _jsonable(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, Mapping):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, list | tuple | set):
        return [_jsonable(x) for x in v]
    return v


def _decisions(out: Mapping[str, Any], *, company_id: str | None = None) -> list[LoggedDecision]:
    logged = []
    for rid, r in (out.get("contact_points") or {}).items():
        logged.append(
            LoggedDecision(
                choice=f"{r.get('channel')} {rid}: {r.get('verification')}"
                + (f" ({r['reason']})" if r.get("reason") else ""),
                options_considered=["verified", "risky", "failed", "unverified"],
                reasoning=f"source {r.get('source_type') or 'none'}; verifier {r.get('verifier') or '-'}; "
                f"assigned to {r.get('assigned_to')}",
                confidence=float(
                    r.get("confidence") or (1.0 if r.get("verification") != "verified" else 0.9)
                ),
                company_id=company_id,
                rule_ids=list(r.get("rules") or []),
            )
        )
    if out.get("handed_over") is not None:
        logged.append(
            LoggedDecision(
                choice=f"handed over {len(out['handed_over'])} verified contact point(s)",
                reasoning="only verified details with a source and a collection date are handed over",
                company_id=company_id,
                rule_ids=["CF-001", "CF-042", "CF-044"],
            )
        )
    return logged


@register_agent(AGENT)
class ContactFinder:
    name = AGENT
    version = "1.0"

    def run(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
        if inp.get("campaign_company_id"):
            return self._run_campaign(ctx, inp)
        return self._run_inline(ctx, inp)

    # ------------------------------------------------------------------ test-set shapes

    def _run_inline(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
        d = ctx.defaults
        now = as_dt(inp.get("today")) or ctx.clock.now()
        if inp.get("today"):
            now = now.replace(hour=12)
        kind = inp.get("type")
        proposals: list[ProposedDecision] = []
        if kind == "bakeoff":
            out = bakeoff(inp, d)
            logged = [
                LoggedDecision(
                    choice=f"bake-off {out['result']}: {out.get('winner')}",
                    reasoning=out.get("honesty", ""),
                    rule_ids=["CF-031", "CF-033"],
                )
            ]
        elif kind == "bakeoff_plan":
            out = validate_plan(inp, d)
            logged = [
                LoggedDecision(
                    choice=f"plan valid: {out['plan_valid']}",
                    reasoning=", ".join(out["reasons"]),
                    rule_ids=["CF-032", "CF-035"],
                )
            ]
        elif kind == "credit_batches":
            out = credit_batches(inp, d)
            logged = [LoggedDecision(choice=f"batches: {out['batch_decision']}", rule_ids=["CF-034"])]
            if out["batch_decision"] == "stop_and_propose":
                proposals.append(
                    ProposedDecision(
                        default_key="credits.vendor_plan",
                        proposed_value={"options": out["proposal_options"], "yields": out["yields"]},
                        scope_type="campaign",
                        reasoning=f"batch yield {out['yields'][-1]:.0%} < {out['yield_floor']:.0%} "
                        "(CF-034): stopped; choose switch tool, change inputs, or stop",
                        options_considered=out["proposal_options"],
                        expected_effect="spend resumes only on a path that yields >= 30% verified",
                        risk="continuing would spend the approved budget at a low verified yield",
                        confidence=0.7,
                    )
                )
                out["proposal_options_include"] = out["proposal_options"]
        elif isinstance(inp.get("campaigns"), Mapping):
            out = {"mode": "inline"}
            for label, camp in inp["campaigns"].items():
                out[f"campaign_{label}"] = run_scenario(inp, camp or {}, d, now)
            logged = []
            for sub in out.values():
                if isinstance(sub, Mapping):
                    logged += _decisions(sub)
        else:
            out = run_scenario(inp, inp.get("campaign") or {}, d, now)
            logged = _decisions(out)
        out["version"] = _version(ctx)
        return AgentResult(output=_jsonable(out), logged_decisions=logged, proposed_decisions=proposals)

    # ------------------------------------------------------------------ live

    def _run_campaign(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
        from paralax.db.models import CampaignCompany, Company, ContactPoint, Person
        from paralax.domain.suppression import is_suppressed

        if ctx.session is None:
            raise Permanent("contact_finder: a campaign run needs a database session")
        s = ctx.session
        cc = s.get(CampaignCompany, str(inp["campaign_company_id"]))
        if cc is None:
            raise Permanent(f"contact_finder: unknown campaign company {inp['campaign_company_id']}")
        co = s.get_one(Company, cc.company_id)
        base: dict[str, Any] = {
            "mode": "campaign",
            "campaign_company_id": cc.id,
            "company_id": co.id,
            "campaign_id": cc.campaign_id,
            "version": _version(ctx),
        }
        if not cc.in_approved_target_list:  # CF-030 / the SOP: only the approved target list is worked
            return AgentResult(
                output={**base, "decision": "not_on_approved_target_list", "contact_points": {}}
            )
        if is_suppressed(s, company_id=co.id):
            return AgentResult(output={**base, "decision": "company_suppressed", "contact_points": {}})

        d = ctx.defaults
        now = ctx.clock.now()
        sources = list(co.sources or [])
        listing_hosts = []
        places_url = next((x.get("url") for x in sources if x.get("kind") == "places" and x.get("url")), "")
        company = CompanyInfo(
            id=co.id,
            name=co.name,
            domain=co.normalized_domain or "",
            listed_phones=[str(p) for p in co.phones or []],
            licence_location=str((co.external_ids or {}).get("licence_location") or ""),
            address=co.address or "",
            priority=cc.priority,
        )
        env = Env(now=now, d=d, suppressed=lambda ch, v: bool(is_suppressed(s, contact_values=[(ch, v)])))
        env.unknown_retries_done = int(inp.get("retry_unknown") or 0)
        self._bind_tools(ctx, env)
        env.accept_catch_all = bool(d.get("email.accept_catch_all"))
        finder = Finder(env)
        people: list[PersonInfo] = []
        skipped: list[dict[str, Any]] = []
        leads = list(s.scalars(_leads_q(cc.id)))
        for lead in leads:
            person = s.get(Person, lead.person_id)
            if person is None or person.erased_at is not None:
                skipped.append({"lead_id": lead.id, "reason": "erased"})
                continue
            if lead.state == "do_not_contact" or is_suppressed(s, person_id=person.id):
                skipped.append({"lead_id": lead.id, "reason": "suppressed_or_do_not_contact"})
                continue
            card = dict(person.card or {})
            plan = list(
                card.get("channel_plan") or (COMPANY_PLAN if person.is_company_contact else PERSON_PLAN)
            )
            pi = PersonInfo(
                id=person.id,
                full_name=person.full_name,
                name_ar=str(card.get("name_ar") or ""),
                public_slug=str(card.get("public_slug") or ""),
                title=person.title,
                wave=lead.wave,
                is_company_contact=person.is_company_contact,
                primary_channel=str(card.get("primary_channel") or plan[0]),
                channel_plan=plan,
                company=company,
                lead_id=lead.id,
            )
            people.append(pi)
            rows = list(s.scalars(_cps_q(person.id)))
            cands = self._candidates(pi, rows, co, places_url, listing_hosts, now)
            env.li_readers, env.li_block = ([], "")
            if any(c.channel == "linkedin" for c in cands):
                self._bind_li(ctx, env, pi)
            with ctx.trail.because(trail.rule("CF-003"), trail.rule("CF-001")):
                finder.run_person(pi, cands)
        _trail_skips(ctx, env.run_log)
        out = {**base, "decision": "found", "contact_points": {}}
        for r in finder.records:
            key = r["id"]
            out["contact_points"][key] = r
            ctx.trail.output(
                "contact_point",
                f"ref:{key}",
                intent=f"a checked {r.get('channel') or ''} detail to reach this person".replace("  ", " "),
                based_on=[trail.rule("CF-001"), trail.rule("CF-004"), trail.rule("CF-044")],
            )
        out.update(summarise(finder, people))
        out.update(
            {
                "people": [p.id for p in people],
                "skipped": skipped,
                "not_stored": sorted(set(finder.not_stored)),
                "run_log_reasons": finder.run_log_reasons,
                "remaps": finder.remaps,
                "calls": env.calls,
                "run_log": env.run_log,
                "flags": sorted(set(finder.flags)),
                "verifications_used": env.verifications_used,
                "retry_at": env.retry_at.isoformat() if env.retry_at else None,
                "unknown_retry": sorted(set(env.unknown_retry)),
                "retry_unknown": env.unknown_retries_done,
                "whatsapp_check_impl": env.wa_impl,
                "data_regime": data_regime(company.licence_location, company.address)[0],
                "campaign_options_unchanged": True,
            }
        )
        _ = ContactPoint
        return AgentResult(output=_jsonable(out), logged_decisions=_decisions(out, company_id=co.id))

    # ------------------------------------------------------------------ live helpers

    @staticmethod
    def _tool(ctx: AgentContext, capability: str) -> Any:
        from paralax.adapters.impl._common import AdapterNotConfigured

        try:
            return ctx.adapters[capability]
        except (KeyError, AdapterNotConfigured):
            return None

    def _bind_tools(self, ctx: AgentContext, env: Env) -> None:
        verifier = self._tool(ctx, "email_verifier")
        env.verify = verifier.verify if verifier is not None else None
        checker = self._tool(ctx, "whatsapp_check")
        if checker is not None:
            env.wa_impl = str(getattr(checker, "name", "") or "whatsapp_check")

            def wa(num: str) -> Any:
                from paralax.adapters.impl._common import AdapterNotConfigured
                from paralax.agents.contact_finder.engine import WAUnavailable

                try:
                    return checker.check(num)
                except AdapterNotConfigured as exc:
                    raise WAUnavailable(str(exc)) from exc

            env.wa_check = wa
        vendor = self._tool(ctx, "contact_vendor")
        if vendor is not None:
            env.vendor_step = _VendorStep(ctx, vendor, env)

    def _bind_li(self, ctx: AgentContext, env: Env, person: PersonInfo) -> None:
        """Unipile (the registry's budgeted reader) first; Apify only when the registry allows it."""
        from paralax.adapters.capabilities.linkedin_profile import BudgetedProfileReader
        from paralax.adapters.impl._common import AdapterNotConfigured

        try:
            primary = ctx.adapters["linkedin_profile"]
        except AdapterNotConfigured as exc:
            env.li_block = (
                "switch_off" if "linkedin_profile_reading is off" in str(exc) else "reader_unavailable"
            )
            return
        except KeyError:
            env.li_block = "reader_unavailable"
            return

        def wrap(reader: Any) -> Any:
            def read(url: str) -> Any:
                from paralax.orchestrator.linkedin_budget import ProfileReadRefused

                try:
                    if isinstance(reader, BudgetedProfileReader):
                        return reader.read_profile(
                            url, agent=AGENT, lead_id=person.lead_id or "", sn_gap=SN_GAP, job_id=ctx.job_id
                        )
                    return reader.read_profile("", url)
                except ProfileReadRefused as exc:
                    raise LIRefused(exc.reason) from exc

            return read

        name = str(getattr(primary, "implementation", "") or getattr(primary, "name", "") or "unipile")
        env.li_readers = [(name, wrap(primary))]
        if name != "apify" and ctx.session is not None and ctx.campaign_id:
            try:
                from paralax.adapters.registry import get_adapter

                fallback = get_adapter(
                    "linkedin_profile",
                    "apify",
                    session=ctx.session,
                    campaign_id=ctx.campaign_id,
                    clock=ctx.clock,
                )
                env.li_readers.append(("apify", wrap(trail.traced(fallback, "linkedin_profile", ctx.trail))))
            except AdapterNotConfigured:
                pass  # no approved Apify fallback decision: wait for the cap instead (CF-030)

    @staticmethod
    def _candidates(
        person: PersonInfo, rows: list[Any], co: Any, places_url: str, listing_hosts: list[str], now: datetime
    ) -> list[Candidate]:
        from paralax.domain.normalize import normalize_phone

        out: list[Candidate] = []
        numbers: dict[str, int] = {}
        for cp in rows:
            src = classify_source_string(
                cp.source or "", company_domain=co.normalized_domain or "", listing_hosts=listing_hosts
            )
            c = Candidate(
                id=cp.id,
                channel=cp.channel,
                value=cp.value_normalized,
                source=src,
                collected_at=cp.collected_at,
                for_id=person.id,
                existing={
                    "verification": cp.verification,
                    "verified_at": cp.verified_at,
                    "verifier": cp.verifier,
                    "provider_ref": cp.provider_ref,
                    "confidence": (cp.details or {}).get("confidence"),
                    "verifier_status_fields": (cp.details or {}).get("verifier_status_fields"),
                },
                db_id=cp.id,
            )
            if cp.channel in ("whatsapp", "phone"):
                e164 = normalize_phone(cp.value_normalized) or cp.value_normalized
                prev = numbers.get(e164)
                if prev is not None:  # one candidate per number: the best-sourced row wins
                    if SOURCE_RANK.get(src.type, 9) < SOURCE_RANK.get(out[prev].source.type, 9) or (
                        cp.channel == "whatsapp"
                        and out[prev].channel != "whatsapp"
                        and SOURCE_RANK.get(src.type, 9) <= SOURCE_RANK.get(out[prev].source.type, 9)
                    ):
                        out[prev] = c
                    continue
                numbers[e164] = len(out)
            out.append(c)
        if person.is_company_contact:
            for p in co.phones or []:
                e164 = normalize_phone(str(p)) or str(p)
                if e164 in numbers:
                    continue
                numbers[e164] = len(out)
                out.append(
                    Candidate(
                        id=f"company_phone:{e164}",
                        channel="phone",
                        value=e164,
                        source=Source(type="google_listing", url=places_url)
                        if places_url
                        else Source(type=""),
                        collected_at=now,
                        for_id=person.id,
                    )
                )
        return out


def _leads_q(cc_id: str) -> Any:
    from sqlalchemy import select

    from paralax.db.models import Lead

    return select(Lead).where(Lead.campaign_company_id == cc_id).order_by(Lead.created_at, Lead.id)


def _cps_q(person_id: str) -> Any:
    from sqlalchemy import select

    from paralax.db.models import ContactPoint

    return (
        select(ContactPoint)
        .where(ContactPoint.person_id == person_id, ContactPoint.erased_at.is_(None))
        .order_by(ContactPoint.created_at, ContactPoint.id)
    )


class _VendorStep:
    """The paid step of the waterfall (CF-007, CF-034..CF-037): basic tier, premium only for Priority 1;
    only within an approved budget (a Gate 4 policy ``credits.approved_budget_usd``), never twice for the same
    company and tier. Skipped (and logged) otherwise."""

    def __init__(self, ctx: AgentContext, vendor: Any, env: Env) -> None:
        self.ctx, self.vendor, self.env = ctx, vendor, env

    def _spent(self) -> float:
        from sqlalchemy import func, select

        from paralax.db.models import AdapterCall

        if self.ctx.session is None:
            return 0.0
        q = select(func.coalesce(func.sum(AdapterCall.cost_usd), 0.0)).where(
            AdapterCall.capability == "contact_vendor", AdapterCall.campaign_id == self.ctx.campaign_id
        )
        return float(self.ctx.session.scalar(q) or 0.0)

    def _already(self, company_id: str, tier: str, who: str) -> bool:
        return self._previous(company_id, tier, who) is not None

    def _previous(self, company_id: str, tier: str, who: str) -> dict | None:
        from sqlalchemy import select

        from paralax.db.models import Event

        if self.ctx.session is None:
            return False
        rows = self.ctx.session.scalars(
            select(Event).where(Event.type == "contact_finder.vendor_reveal", Event.entity_id == company_id)
        )
        for e in rows:
            if (e.payload or {}).get("tier") == tier and (e.payload or {}).get("who") == who:
                return dict(e.payload or {})
        return None

    def __call__(self, person: PersonInfo, missing: list[str]) -> list[Candidate]:
        from paralax.adapters.capabilities.contact_vendor import VendorQuery

        budget = self.ctx.defaults.get("credits.approved_budget_usd")
        if not isinstance(budget, int | float) or budget <= 0:
            self.env.log("vendor_skipped", reason="no_approved_budget", rules=["CF-035"])
            return []
        channels = [c for c in missing if c in ("email", "whatsapp", "phone")]
        if not channels:
            return []
        query = VendorQuery(
            company_name=person.company.name,
            company_domain=person.company.domain,
            person_name="" if person.is_company_contact else person.full_name,
            person_title=person.title,
            linkedin_url=(
                f"https://www.linkedin.com/in/{person.public_slug.strip('/')}"
                if person.public_slug and not person.is_company_contact
                else ""
            ),
            channels=channels,
        )
        if self.ctx.session is not None and self.ctx.campaign_id:
            from paralax.services.prospect_exclusions import exclusion_reason

            reason = exclusion_reason(
                self.ctx.session,
                self.ctx.campaign_id,
                domain=query.company_domain,
                linkedin=query.linkedin_url,
                person_id=person.id,
                channels=channels + (["phone"] if "whatsapp" in channels else []),
                include_unverified=False,
            )
            if reason:
                self.env.log("vendor_skipped", reason=reason)
                return []
        tiers = ["basic"] + (["premium"] if person.company.priority == 1 else [])
        out: list[Candidate] = []
        for tier in tiers:
            who = person.id
            if tier == "premium":
                basic = self._previous(person.company.id, "basic", who)
                if out or (basic is not None and int(basic.get("details") or 0) > 0):
                    break  # premium only when the basic tier found nothing (Priority 1 only)
            if self._already(person.company.id, tier, who):
                self.env.log("vendor_skipped", reason="already_revealed", tier=tier, rules=["CF-037"])
                continue
            cost = float(self.vendor.estimate_cost_usd(query, tier=tier))
            if self._spent() + cost > float(budget):
                self.env.log("vendor_skipped", reason="budget_exhausted", tier=tier, rules=["CF-035"])
                break
            try:
                rev = self.vendor.reveal(query, tier=tier)
            except Exception as exc:  # noqa: BLE001 - a vendor outage or empty balance never fails the job
                self.env.log("vendor_skipped", reason="vendor_error", tier=tier, error=type(exc).__name__)
                break
            self.env.calls.append({"call": "contact_vendor", "tier": tier, "vendor": rev.vendor})
            self.env.log(
                "vendor_reveal",
                tier=tier,
                vendor=rev.vendor,
                request_id=rev.request_id,
                details=len(rev.details),
                cost_usd=rev.cost_usd,
                company_id=person.company.id,
                who=who,
            )
            for i, det in enumerate(rev.details):
                out.append(
                    Candidate(
                        id=f"vendor:{rev.request_id}:{i}",
                        channel=det.channel,
                        value=det.value,
                        source=Source(type="vendor", vendor=rev.vendor, request_id=rev.request_id),
                        collected_at=rev.revealed_at,
                        for_id=person.id,
                    )
                )
            if out:
                break  # premium only when basic found nothing
        return out


_ = COMPANY_CONTACT
