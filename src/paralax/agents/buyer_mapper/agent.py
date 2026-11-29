"""Agent 3: Buyer Mapper. Every relevant person at each approved P1/P2 company, with a buying role, a wave,
a one-line relevance, identity and role confidence, and a source per person (SOP; playbook BM-001..BM-040).

Input shapes:
- live: ``{"campaign_company_id": ..., "pass"?: "linkedin", "function"?, "offer_type"?,
  "observations"?: [...],
  "do_not_contact"?: [names]}`` for a company on the APPROVED target list (anything else is refused, fail
  closed). Observations come from the people already mapped at the company (re-map, BM-014), the company's own
  public pages (read-only ``web_fetch``; the LLM only lifts names and titles off the page, and every name and
  title must appear verbatim on it) and any supplied observations. LinkedIn profiles are read only through the
  budgeted ``linkedin_profile`` reader (switch on, Unipile first, 50-a-day cap, Sales Navigator first), and
  only
  for people who already have a lead (approved target, will be messaged): new people are mapped first and
  their profile is read in a follow-up ``pass: "linkedin"`` job queued by ``persist.after_hook``.
- the test-set shapes (``company`` + ``observations``, ``campaigns`` A/B, ``mapped_people`` + ``events``,
  ``type: calibration``): the same engine, with recorded tool answers.

The agent never writes and never contacts anyone: no connection request, no export, no visible profile view,
no form, no front-line ask. ``persist.py`` (the after-run hook) writes Person + Lead rows for the Contact
Finder, re-checking every locked rule. The mapping engine is deterministic; the LLM only lifts names off
pages, and the LLM judge grades the test set.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from paralax.agents.base import AgentContext, AgentResult, LoggedDecision, ProposedDecision
from paralax.agents.buyer_mapper import checks as _checks  # noqa: F401  (registers the hard checks)
from paralax.agents.buyer_mapper import engine as E
from paralax.agents.registry import register_agent
from paralax.orchestrator.errors import Permanent
from paralax.services import trail

AGENT = "buyer_mapper"


def defaults_sha256(ctx: AgentContext) -> str:
    blob = json.dumps(
        {"base": ctx.defaults.base, "policies": ctx.defaults.policies}, sort_keys=True, default=str
    )
    return hashlib.sha256(blob.encode()).hexdigest()


def version_stamp(ctx: AgentContext) -> dict[str, str]:
    kb = ctx.knowledge
    return {
        "playbook": kb.version.lstrip("v") if kb else str(ctx.defaults.get("playbook_version")),
        "defaults_sha256": defaults_sha256(ctx),
    }


def _jsonable(v: Any) -> Any:
    if isinstance(v, datetime | date):
        return v.isoformat()
    if isinstance(v, Mapping):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, list | tuple | set):
        return [_jsonable(x) for x in v]
    return v


def _logged(out: Mapping[str, Any], *, company_id: str | None = None) -> list[LoggedDecision]:
    rows = []
    for e in out.get("decision_log") or []:
        rows.append(
            LoggedDecision(
                choice=f"{e.get('decision')} {e.get('person')}: {e.get('reason')}",
                options_considered=["include", "exclude", "merge", "group_level"],
                reasoning=str(e.get("why") or e.get("reason") or ""),
                company_id=company_id,
                rule_ids=list(e.get("rules") or []),
            )
        )
    return rows


def _option(campaign: Mapping[str, Any], key: str, default: bool = True) -> bool:
    opts = campaign.get("options") or {}
    v = opts.get(key) if isinstance(opts, Mapping) else None
    return default if v is None else bool(v)


@register_agent(AGENT)
class BuyerMapper:
    name = AGENT
    version = "1.0"

    def run(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
        if inp.get("campaign_company_id"):
            return self._run_campaign(ctx, inp)
        return self._run_inline(ctx, inp)

    # ------------------------------------------------------------------ test-set shapes

    def _run_inline(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
        d = ctx.defaults
        today = E.as_date(inp.get("today")) or ctx.clock.now().date()
        version = version_stamp(ctx)
        proposals: list[ProposedDecision] = []
        if inp.get("type") == "calibration":
            out = E.calibration(inp.get("batch") or {}, d)
            logged = [
                LoggedDecision(
                    choice=f"recalibration triggered: {out['recalibration_triggered']}",
                    reasoning=f"error rate of high people {out['error_rate_high']:.1%} vs {out['limit']:.0%}",
                    rule_ids=["BM-031"],
                )
            ]
            prop = out.get("proposal")
            if prop:
                proposals.append(
                    ProposedDecision(
                        default_key=prop["variable"],
                        proposed_value=prop["to"],
                        scope_type="global",
                        reasoning=(
                            f"{out['error_rate_high']:.1%} of {out['batch_size']} high-confidence people "
                            f"were wrong downstream (> {out['limit']:.0%}); change one point value (BM-031)"
                        ),
                        options_considered=[prop["from"], prop["to"]],
                        expected_effect="fewer wrong people reach 'high'; bumps the playbook version",
                        risk="some right people drop one level",
                        confidence=0.6,
                    )
                )
            out["version"] = version
            return AgentResult(output=_jsonable(out), logged_decisions=logged, proposed_decisions=proposals)
        if isinstance(inp.get("mapped_people"), Mapping) or isinstance(inp.get("events"), Mapping):
            ev = inp.get("events") or {}
            sched = E.wave_schedule(ev.get("w1_first_touch"), list(ev.get("replies") or []), today, d)
            out = {
                "company_id": (inp.get("company") or {}).get("id"),
                "wave_schedule": {
                    k: sched[k]
                    for k in ("w1", "w2_from", "w3_eligible_from", "w3_first_send_day", "w3_condition")
                },
                "w2_status": sched.get("w2_status"),
                "w3_status": sched.get("w3_status"),
                "version": version,
                "run_log": [{"action": "wave_schedule", "rules": ["BM-013"]}],
            }
            logged = [LoggedDecision(choice=f"W3 {sched.get('w3_status')}", rule_ids=["BM-013"])]
            return AgentResult(output=_jsonable(out), logged_decisions=logged)
        company = E.CompanyIn.from_dict(inp.get("company") or {})
        if isinstance(inp.get("campaigns"), Mapping):
            out: dict[str, Any] = {"mode": "inline"}
            logged = []
            for label, camp in inp["campaigns"].items():
                sub = self._inline_one(inp, camp or {}, company, today, d, version)
                out[f"campaign_{label}"] = sub
                logged += _logged(sub, company_id=company.id)
            out["version"] = version
            return AgentResult(output=_jsonable(out), logged_decisions=logged)
        out = self._inline_one(inp, inp.get("campaign") or {}, company, today, d, version)
        out["mode"] = "inline"
        return AgentResult(output=_jsonable(out), logged_decisions=_logged(out, company_id=company.id))

    def _inline_one(
        self,
        inp: Mapping[str, Any],
        campaign: Mapping[str, Any],
        company: E.CompanyIn,
        today: date,
        d: Any,
        version: Mapping[str, Any],
    ) -> dict[str, Any]:
        switch = _option(campaign, "linkedin_profile_reading")
        env = E.Env(
            today=today, d=d, linkedin_switch=switch, dnc_names=list(campaign.get("do_not_contact") or [])
        )
        if switch:
            env.readers, env.li_block = _recorded_readers(inp, d)
        else:
            env.li_block = "switch_off"
        observations = [E.Obs.from_dict(o) for o in inp.get("observations") or [] if isinstance(o, Mapping)]
        return E.map_company(company, observations, campaign, env, version=version)

    # ------------------------------------------------------------------ live

    def _run_campaign(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
        from paralax.agents.buyer_mapper import research
        from paralax.db.models import Campaign, CampaignCompany, Company
        from paralax.domain.suppression import is_suppressed

        if ctx.session is None:
            raise Permanent("buyer_mapper: a campaign run needs a database session")
        s = ctx.session
        cc = s.get(CampaignCompany, str(inp["campaign_company_id"]))
        if cc is None:
            raise Permanent(f"buyer_mapper: unknown campaign company {inp['campaign_company_id']}")
        co = s.get_one(Company, cc.company_id)
        camp = s.get_one(Campaign, cc.campaign_id)
        version = version_stamp(ctx)
        base: dict[str, Any] = {
            "mode": "campaign",
            "campaign_company_id": cc.id,
            "company_id": co.id,
            "campaign_id": cc.campaign_id,
            "pass": str(inp.get("pass") or "map"),
            "version": version,
            "people": [],
        }
        if not cc.in_approved_target_list:  # only the approved target list is mapped (fail closed)
            return AgentResult(output={**base, "decision": "not_on_approved_target_list"})
        if is_suppressed(s, company_id=co.id):
            return AgentResult(output={**base, "decision": "company_suppressed"})

        d = ctx.defaults
        now = ctx.clock.now()
        campaign = research.campaign_view(s, camp, inp)
        company = E.CompanyIn(
            id=co.id,
            name=co.name,
            website=co.website or (f"https://{co.normalized_domain}" if co.normalized_domain else ""),
            phones=[str(p) for p in co.phones or []],
            emirate=str((co.external_ids or {}).get("emirate") or co.city or ""),
            area=str((co.external_ids or {}).get("area") or ""),
            priority=cc.priority,
            group=str((co.external_ids or {}).get("group") or ""),
            buying_unit=str((cc.scores or {}).get("buying_unit") or ""),
        )
        env = E.Env(
            today=now.date(),
            d=d,
            linkedin_switch=bool(campaign["options"].get("linkedin_profile_reading")),
            dnc_names=list(campaign.get("do_not_contact") or []),
        )
        with ctx.trail.because(trail.rule("BM-015"), trail.rule("BM-017")):
            coll = research.collect(ctx, cc=cc, company=co, campaign=campaign, inp=inp, env=env)
        env.is_suppressed = coll.suppressed
        if env.linkedin_switch:
            self._bind_li(ctx, env, coll)
        else:
            env.li_block = "switch_off"
        out = E.map_company(company, coll.observations, campaign, env, version=version)
        out.update({k: v for k, v in base.items() if k != "people"})
        out["notes"] = coll.notes
        out["linkedin_followup"] = sorted(set(env.read_later))
        out["campaign_options_unchanged"] = True
        for row in out.get("people") or []:
            if row.get("person_id"):
                ctx.trail.output(
                    "person",
                    f"ref:{row['person_id']}",
                    intent="name everyone relevant to the problem, with their buying role and wave",
                    based_on=[trail.rule("BM-004"), trail.rule("BM-012")],
                )
        return AgentResult(output=_jsonable(out), logged_decisions=_logged(out, company_id=co.id))

    @staticmethod
    def _bind_li(ctx: AgentContext, env: E.Env, coll: Any) -> None:
        """The registry's budgeted reader (Unipile) first; Apify only when the registry allows it (an approved
        ``linkedin_profile.apify_fallback`` decision). A read needs the person's lead: approved target, will
        be
        messaged (``linkedin_budget._check_lead``)."""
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
            def read(o: E.Obs, s: E.Src) -> Any:
                from paralax.orchestrator.linkedin_budget import ProfileReadRefused

                why = (trail.option("linkedin_profile_reading", True), trail.rule("BM-016"))
                try:
                    with ctx.trail.because(*why):
                        return _read(o, s)
                except ProfileReadRefused as exc:
                    if exc.reason in ("daily_read_cap_reached", "daily_activity_budget_reached"):
                        raise E.ReadDeferred(exc.reason) from exc
                    raise E.ReadRefused(exc.reason) from exc

            def _read(o: E.Obs, s: E.Src) -> Any:
                if isinstance(reader, BudgetedProfileReader):
                    return reader.read_profile(
                        s.url, agent=AGENT, lead_id=o.lead_id or "", sn_gap=E.SN_GAP, job_id=ctx.job_id
                    )
                return reader.read_profile("", s.url)

            return read

        name = str(getattr(primary, "implementation", "") or getattr(primary, "name", "") or "unipile")
        env.readers = [(name, wrap(primary))]
        if name != "apify" and ctx.session is not None and ctx.campaign_id:
            try:
                from paralax.adapters.registry import get_adapter

                fb = get_adapter(
                    "linkedin_profile",
                    "apify",
                    session=ctx.session,
                    campaign_id=ctx.campaign_id,
                    clock=ctx.clock,
                )
                env.readers.append(("apify", wrap(trail.traced(fb, "linkedin_profile", ctx.trail))))
            except AdapterNotConfigured:
                pass  # no approved Apify fallback: a full cap means wait (BM-016)
        env.read_block = lambda o: None if o.lead_id else "no lead yet: read after the handover"


def _recorded_readers(inp: Mapping[str, Any], d: Any) -> tuple[list[tuple[str, Any]], str]:
    """Test-set readers: the recorded tool answers, through a healthy pool account (the Sales Navigator
    account may be the founder's own, G1), within the shared daily cap."""
    tools = set(inp.get("available_tools") or [])
    results = dict(inp.get("tool_results") or {})
    accounts = [a for a in inp.get("accounts") or [] if isinstance(a, Mapping)]
    cap = int(d.get("linkedin_profile_reading.unipile.max_profile_lookups_per_account_per_day") or 50)
    healthy = (
        [a for a in accounts if a.get("healthy", True)] if accounts else [{"id": "pool", "healthy": True}]
    )
    readers: list[tuple[str, Any]] = []
    if "unipile_linkedin_profile" in tools or "unipile_linkedin_profile" in results:
        if not healthy:
            return [], "no_healthy_account"

        def unipile(o: E.Obs, s: E.Src) -> Any:
            room = [a for a in healthy if int(a.get("research_lookups_today") or 0) < cap]
            if not room:
                raise E.ReadDeferred("daily_read_cap_reached")
            res = results.get("unipile_linkedin_profile")
            if res is None:
                raise LookupError("no recorded answer")
            return res

        readers.append(("unipile", unipile))
    if "apify_linkedin_profile" in tools and "apify_linkedin_profile" in results:
        readers.append(("apify", lambda o, s: results["apify_linkedin_profile"]))
    return readers, ("" if readers else "reader_unavailable")
