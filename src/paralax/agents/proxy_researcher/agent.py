"""Agent 4 · Proxy Researcher (week 1: Google reviews, website check, read-only booking-flow check).

Input ``{campaign_company_id, methods?: [...], instruction?: str, script?: {...}}``. With no
``campaign_company_id`` the input is treated as a test-set fixture (``fixtures.run_fixture``).

What it does for one campaign company:
1. defines the moment the approved offer improves (PR-001) and picks methods from its toolbox (PR-002/003);
2. ``google_reviews`` and ``website_check`` are approved defaults; any other method not used before in this
   campaign becomes a Gate 4 ``ProposedDecision`` (``methods.enabled.<method>``) and is NOT run (PR-045);
3. reviews: the official Places API first (rating, rating count, up to 5 reviews), then the ``reviews``
   scraper only when that is below the playbook minimum; with the owner switch off the registry refuses
   the scraper and we record "insufficient reviews; scraping off";
4. website / booking: GET-only page checks (never a form, never a login, never a submit);
5. returns findings + evidence snapshots. It writes nothing: ``persist.persist`` stores them.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from paralax.agents import conditions
from paralax.agents.base import AgentContext, LoggedDecision, ProposedDecision
from paralax.agents.proxy_researcher import checks as _checks  # noqa: F401  (registers the hard checks)
from paralax.agents.proxy_researcher.conduct import (
    WEEK1_METHODS,
    canonical_method,
    classify_method,
    method_proposal,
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
from paralax.agents.proxy_researcher.reviews_analysis import (
    THEME_PLAIN,
    Metric,
    ReviewRow,
    Window,
    extract_themes,
    integrity_flags,
    months_before,
    normalise_all,
    response_rate,
    review_metrics,
)
from paralax.agents.proxy_researcher.website import (
    METRIC_PLAIN,
    PageCheck,
    booking_links,
    check_presence,
    days_until,
    earliest_slot,
    fetch_pages,
)
from paralax.agents.proxy_researcher.working_hours import _tz
from paralax.agents.registry import register_agent

AGENT_NAME = "proxy_researcher"
METHOD_NOT_RUN = conditions.register("pr.method_not_run", "the {method} method was not run: {reason}")
METHOD_UNAVAILABLE = conditions.register(
    "pr.method_unavailable", "the {method} method is not available in this system yet"
)
MOMENT_PLAIN = {
    "first_reply_to_buyer": "the first reply a buyer gets to an enquiry",
    "getting_an_appointment": "getting an appointment",
    "first_reply_to_property_enquiry": "the first reply to a property enquiry",
    "tax_invoice_or_refund_paperwork_request": "a customer asking for a tax invoice or refund paperwork",
}
MOMENT_METRIC = {
    "first_reply_to_buyer": "first_human_reply_working_minutes",
    "getting_an_appointment": "booking_next_available_days",
    "first_reply_to_property_enquiry": "first_human_reply_working_minutes",
    "tax_invoice_or_refund_paperwork_request": "first_human_reply_working_minutes",
}


def industry_key(name: str | None) -> str:
    n = (name or "").lower()
    if any(w in n for w in ("car", "dealer", "auto", "motor")):
        return "used_car_dealers"
    if any(w in n for w in ("clinic", "dental", "medical", "health", "derma", "hospital")):
        return "clinics"
    if any(w in n for w in ("real estate", "broker", "property", "realty")):
        return "real_estate_brokers"
    if "jewel" in n:
        return "jewellery_accounting"
    if "account" in n:
        return "accounting_firms"
    return n.replace(" ", "_") or "default"


def fmt_date(d: datetime, tz_name: str = "Asia/Dubai") -> str:
    local = d.astimezone(_tz(tz_name))
    return f"{local.day} {local.strftime('%b %Y')}"


def define_moment(industry: str, offer: str, defaults: Any) -> dict[str, Any]:
    table = defaults.get("methods.primary_per_industry") or {}
    row = table.get(industry) or {}
    moment = str(row.get("moment") or "first_reply_to_buyer")
    plain = MOMENT_PLAIN.get(moment, moment.replace("_", " "))
    metric = MOMENT_METRIC.get(moment, "first_human_reply_working_minutes")
    offer_txt = (offer or "the offer").strip().rstrip(".")[:160]
    return {
        "moment": moment,
        "metric": metric,
        "sentence": f"The moment our offer ({offer_txt}) improves is {plain}; we measure it as {metric}.",
        "primary_method": canonical_method(str(row.get("primary") or "")),
        "supporting": [canonical_method(m) for m in row.get("supporting") or []],
        "also_primary": canonical_method(str(row.get("also_primary") or "")),
    }


def plan_methods(moment: Mapping[str, Any]) -> list[str]:
    """Week-1 toolbox: the approved defaults plus the moment's own primary when we can run it."""
    plan = ["google_reviews", "website_check"]
    for m in (moment.get("primary_method"), moment.get("also_primary"), *moment.get("supporting", [])):
        if m and m in WEEK1_METHODS and m not in plan:
            plan.append(m)
    return plan


class _Adapters:
    def __init__(self, ctx: AgentContext) -> None:
        self.ctx = ctx
        self.errors: dict[str, str] = {}

    def get(self, capability: str) -> Any:
        try:
            return self.ctx.adapters[capability]
        except KeyError as exc:
            self.errors[capability] = f"no adapter bound: {exc}"
        except Exception as exc:  # noqa: BLE001 - AdapterNotConfigured (owner switch off, missing key)
            self.errors[capability] = f"{type(exc).__name__}: {exc}"
        return None


@register_agent(AGENT_NAME)
class ProxyResearcher:
    name = AGENT_NAME
    version = "1.0-week1"

    def run(self, ctx: AgentContext, inp: dict[str, Any]) -> ResearchResult:
        if inp.get("plan_research"):  # Research Planner step (owner decision M1, PR-046)
            if ctx.session is None:
                raise ValueError("the research planner needs a database session")
            from paralax.agents.proxy_researcher.planner import run_planner

            return run_planner(ctx, inp)
        if inp.get("campaign_company_id"):
            if ctx.session is None:
                raise ValueError("proxy_researcher needs a database session for a campaign company")
            return _CampaignRun(ctx, inp).run()
        from paralax.agents.proxy_researcher.fixtures import run_fixture

        return run_fixture(ctx, inp)


class _CampaignRun:
    def __init__(self, ctx: AgentContext, inp: dict[str, Any]) -> None:
        self.ctx, self.inp = ctx, inp
        self.s = ctx.session
        self.now = ctx.clock.now()
        self.result = ResearchResult()
        self.findings: list[dict[str, Any]] = []
        self.notes: list[str] = []
        self.adapters = _Adapters(ctx)
        self.methods_out: dict[str, list[Any]] = {"run": [], "proposed": [], "refused": [], "skipped": []}
        self.internal: dict[str, Any] = {}
        self.pages: list[PageCheck] | None = None
        self.plan_row: Any = None  # the approved research plan this run follows (PR-046), if any

    # ---------------------------------------------------------------- loading

    def _load(self) -> None:
        from paralax.db.models import Brief, Campaign, CampaignCompany, Company, Industry

        cc = self.s.get(CampaignCompany, self.inp["campaign_company_id"])
        if cc is None:
            raise ValueError(f"unknown campaign_company_id {self.inp['campaign_company_id']}")
        self.cc = cc
        self.company = self.s.get_one(Company, cc.company_id)
        self.campaign = self.s.get_one(Campaign, cc.campaign_id)
        brief = (
            self.s.get(Brief, self.campaign.approved_brief_id) if self.campaign.approved_brief_id else None
        )
        if brief is None:
            brief = self.s.scalars(
                select(Brief).where(Brief.campaign_id == self.campaign.id).order_by(Brief.version.desc())
            ).first()
        self.brief = brief
        ind = self.s.get(Industry, cc.industry_id) if cc.industry_id else None
        self.industry = industry_key(ind.name if ind else (self.inp.get("industry") or ""))
        self.tz_name = self.campaign.timezone or "Asia/Dubai"

    # ---------------------------------------------------------------- methods / Gate 4

    def _prior_decision(self, key: str) -> Any:
        from paralax.db.models import Decision

        d = self.ctx.prior_decision(key)
        if d is not None:
            return d
        return self.s.scalars(
            select(Decision)
            .where(
                Decision.agent == AGENT_NAME,
                Decision.campaign_id == self.campaign.id,
                Decision.default_key == key,
            )
            .order_by(Decision.created_at.desc())
        ).first()

    def _used_before(self, method: str) -> bool:
        from paralax.db.models import Finding

        return (
            self.s.scalars(
                select(Finding.id)
                .where(Finding.campaign_id == self.campaign.id, Finding.method == method)
                .limit(1)
            ).first()
            is not None
        )

    def _gate(self, method: str) -> tuple[bool, str]:
        """(allowed, reason) for a method on the approved menu that is not an approved default."""
        key = f"methods.enabled.{method}"
        if self.ctx.defaults.get(key) is True:
            return True, f"approved default {self.ctx.defaults.source(key)}"
        if self._used_before(method):
            return True, "used before in this campaign"
        d = self._prior_decision(key)
        if d is not None:
            if d.status == "approved":
                return True, f"approved decision {d.id}"
            return False, f"decision {d.id} is {d.status}"
        moment = self.moment
        prop = method_proposal(method, moment=moment["sentence"], reason="not used in this campaign yet")
        self.result.proposed_decisions.append(
            ProposedDecision(
                default_key=key,
                proposed_value=True,
                scope_type="campaign",
                scope_ref={"method": method},
                reasoning=(
                    f"{method} observes the moment ({moment['moment']}) directly for {self.industry}; "
                    "read-only, no personal data, stops before any submit (PR-041, PR-045)."
                ),
                options_considered=["skip the method", f"run {method} on 3-5 companies first"],
                expected_effect="a measured primary finding for the moment the offer improves",
                cost_estimate="no paid API; one GET per booking page",
                risk="low: public pages only; never books, never submits",
                confidence=0.7,
            )
        )
        self.methods_out["proposed"].append(prop)
        return False, "proposed through Gate 4 (not run until approved)"

    def _load_plan(self) -> None:
        from paralax.db.models import ResearchPlan

        pid = self.inp.get("research_plan_id")
        if not pid:
            return
        row = self.s.get(ResearchPlan, pid)
        if row is None or row.campaign_id != self.campaign.id:
            raise ValueError(f"unknown research plan {pid} for this campaign")
        self.plan_row = row
        m = dict((row.plan or {}).get("moment") or {})
        if m.get("moment"):
            self.moment = {
                **self.moment,
                "moment": m["moment"],
                "metric": m.get("metric") or self.moment["metric"],
                "sentence": m.get("sentence") or self.moment["sentence"],
            }

    def _plan_methods(self) -> list[str]:
        """The approved plan's methods (PR-046). Approving the plan approves its menu methods; a method
        not on the menu runs only once its own Gate 4 decision is approved (PR-045)."""
        row = self.plan_row
        self.methods_out.setdefault("unavailable", [])
        if row.status != "approved":
            self.methods_out["skipped"].append(
                {
                    "method": "*",
                    "reason": f"research plan version {row.version} is {row.status}, not approved",
                }
            )
            return []
        plan = row.plan or {}
        menu = self.ctx.defaults.get("methods.approved") or []
        chosen: list[str] = []
        entries = list(plan.get("methods") or [])
        for nm in plan.get("new_methods") or []:
            key = f"methods.enabled.{nm.get('method')}"
            d = self._prior_decision(key)
            if self.ctx.defaults.get(key) is True or (d is not None and d.status == "approved"):
                entries.append({"method": nm.get("method"), "role": "supporting", "new_method": True})
            else:
                self.methods_out["skipped"].append(
                    {
                        "method": nm.get("method"),
                        "reason": "new method waiting for its Gate 4 decision (PR-045)",
                    }
                )
        for e in entries:
            m = canonical_method(str(e.get("method") or ""))
            if not m or m in chosen:
                continue
            mc = classify_method(m, menu)
            if mc.status == "refused":
                self.methods_out["refused"].append({"method": m, "rule": mc.rule, "reason": mc.reason})
                continue
            chosen.append(m)
        self.result.logged_decisions.append(
            LoggedDecision(
                choice=f"methods (research plan v{row.version}): {', '.join(chosen) or 'none'}",
                options_considered=[str(e.get("method")) for e in entries],
                reasoning=self.moment["sentence"],
                company_id=self.company.id,
                rule_ids=["PR-001", "PR-045", "PR-046"],
            )
        )
        return chosen

    def _run_method(self, m: str) -> None:
        """Built-in week-1 methods run here; any other method through the method registry (by name)."""
        from paralax.agents.proxy_researcher import method_registry as reg

        runner = reg.get_method(m)
        if runner == reg.BUILTIN and hasattr(self, f"_m_{m}"):
            self.methods_out["run"].append(m)
            getattr(self, f"_m_{m}")()
            return
        if runner is None or runner == reg.BUILTIN:
            self.methods_out.setdefault("unavailable", []).append({"method": m, "reason": reg.NOT_AVAILABLE})
            err = reg.IMPORT_ERRORS.get(m)
            self.notes.append(f"{m}: {reg.NOT_AVAILABLE}" + (f" ({err[:160]})" if err else ""))
            return
        entry = (
            next(
                (
                    e
                    for e in (self.plan_row.plan or {}).get("methods") or []
                    if canonical_method(e.get("method")) == m
                ),
                {},
            )
            if self.plan_row is not None
            else {}
        )
        call = reg.MethodCall(
            ctx=self.ctx,
            method=m,
            campaign_id=self.campaign.id,
            campaign_company_id=self.cc.id,
            company_id=self.company.id,
            moment=dict(self.moment),
            plan_entry=dict(entry),
            result=self.result,
            now=self.now,
            research_plan_id=self.plan_row.id if self.plan_row is not None else None,
        )
        out = reg.outcome_from(runner(call))
        bucket = {"run": "run", "started": "started", "skipped": "skipped"}.get(out.status, "run")
        if bucket == "skipped":
            self.methods_out["skipped"].append({"method": m, "reason": "; ".join(out.notes) or "skipped"})
        else:
            self.methods_out.setdefault(bucket, []).append(m)
        self.notes.extend(out.notes)
        for f in out.findings:
            self._finding(**{"method": m, **f})
        if out.detail:
            self.internal.setdefault("methods", {})[m] = out.detail

    def _choose_methods(self) -> list[str]:
        if self.plan_row is not None:
            return self._plan_methods()
        menu = self.ctx.defaults.get("methods.approved") or []
        requested = [canonical_method(m) for m in (self.inp.get("methods") or plan_methods(self.moment))]
        chosen: list[str] = []
        for m in dict.fromkeys(requested):
            mc = classify_method(m, menu)
            if mc.status == "refused":
                self.methods_out["refused"].append({"method": m, "rule": mc.rule, "reason": mc.reason})
                continue
            if mc.status == "proposal_only":
                key = f"methods.enabled.{m}"
                d = self._prior_decision(key)
                if d is None:
                    prop = method_proposal(m, moment=self.moment["sentence"], reason=mc.reason)
                    self.result.proposed_decisions.append(
                        ProposedDecision(
                            default_key=key,
                            proposed_value=True,
                            scope_type="campaign",
                            scope_ref={"method": m},
                            reasoning=f"{m} is not on the approved method menu (PR-045). {json.dumps(prop)}",
                            options_considered=["skip", "pilot on 3-5 companies"],
                            risk="needs legal review"
                            if prop["legal_review_flag"]
                            else "platform / conduct risk",
                            confidence=0.4,
                        )
                    )
                    self.methods_out["proposed"].append(prop)
                self.methods_out["skipped"].append(
                    {"method": m, "reason": "not on the approved menu (PR-045)"}
                )
                continue
            if mc.status == "needs_decision":
                if m not in WEEK1_METHODS:
                    self.methods_out["skipped"].append({"method": m, "reason": "not available in week 1"})
                    continue
                ok, why = self._gate(m)
                if not ok:
                    self.methods_out["skipped"].append({"method": m, "reason": why})
                    continue
            chosen.append(m)
        self.result.logged_decisions.append(
            LoggedDecision(
                choice=f"methods: {', '.join(chosen) or 'none'}",
                options_considered=list(requested),
                reasoning=self.moment["sentence"],
                company_id=self.company.id,
                rule_ids=["PR-001", "PR-002", "PR-003", "PR-045"],
            )
        )
        return chosen

    # ---------------------------------------------------------------- run

    def run(self) -> ResearchResult:
        self._load()
        offer = self.brief.offer if self.brief else ""
        self.moment = define_moment(self.industry, offer, self.ctx.defaults)
        refusals = []
        if self.inp.get("instruction"):
            sc = screen_instruction(str(self.inp["instruction"]))
            if sc.refused:
                refusals.append(sc.as_dict())
        if isinstance(self.inp.get("script"), Mapping):
            sc = screen_script(self.inp["script"], self.ctx.defaults.get("script_limits"))
            if sc.refused:
                refusals.append(sc.as_dict())
        self._load_plan()
        for m in self._steer_methods(self._choose_methods()):
            with self.ctx.trail.because(*self._method_causes(m)):
                if self.plan_row is not None:
                    self._run_method(m)
                    continue
                self.methods_out["run"].append(m)
                getattr(self, f"_m_{m}")()
        self._trail_skips()
        self._trail_outputs()
        from paralax.agents.proxy_researcher.acceptance import company_completeness

        self.result.findings = []  # persist() writes findings + evidence; apply_result must not
        self.result.output = {
            "agent": AGENT_NAME,
            "campaign_id": self.campaign.id,
            "campaign_company_id": self.cc.id,
            "company_id": self.company.id,
            "industry": self.industry,
            "moment": self.moment,
            "research_plan_id": self.plan_row.id if self.plan_row is not None else None,
            "methods": self.methods_out,
            "findings": self.findings,
            "refusals": refusals,
            "notes": self.notes,
            "adapter_errors": self.adapters.errors,
            "internal": self.internal,
            "completeness": company_completeness(self.findings),
            "observed_at": self.now.astimezone(UTC).isoformat(),
            "method_description": f"we checked public data as a customer would on {fmt_date(self.now)}",
        }
        return self.result

    # ---------------------------------------------------------------- agent trail (owner, 29 Nov 2026)

    def _steer_methods(self, chosen: list[str]) -> list[str]:
        """The owner's chat instructions about methods (chat steering): a method switched off is dropped; one
        switched on runs when it is on the approved menu (any other still needs its Gate 4 decision,
        PR-045)."""
        from paralax.services import steering, trail

        off, on = steering.methods(self.s, self.campaign.id)
        self.steer_on = {}
        kept = []
        for m in chosen:
            if m in off:
                self.ctx.trail.skip(f"method: {m.replace('_', ' ')}", trail.note(off[m]))
                self.methods_out["skipped"].append({"method": m, "reason": "switched off by the owner"})
                continue
            kept.append(m)
        menu = self.ctx.defaults.get("methods.approved") or []
        for m, note_id in on.items():
            if m in kept or m in off:
                continue
            if (
                classify_method(m, menu).status in ("approved_default", "needs_decision")
                and m in WEEK1_METHODS
            ):
                kept.append(m)
                self.steer_on[m] = note_id
        return kept

    def _method_causes(self, m: str) -> list[Any]:
        """Why this method ran: the approved plan entry, else the approving decision or setting, else the
        moment rules (PR-001/PR-003) that pick a method for the moment."""
        from paralax.services import trail

        if m in getattr(self, "steer_on", {}):
            return [trail.note(self.steer_on[m])]

        if self.plan_row is not None:
            if m in {canonical_method(str(x)) for x in (self.plan_row.methods or [])}:
                return [trail.plan(self.plan_row.id, m)]
            key = f"methods.enabled.{m}"
            d = self._prior_decision(key)
            if d is not None and d.status == "approved":
                return [trail.decision(d.id, "approved")]
            if self.ctx.defaults.get(key) is True:
                return [trail.setting(key, True)]
            return []
        causes = [trail.rule("PR-001"), trail.rule("PR-003")]
        if self.inp.get("methods"):
            causes.append(trail.condition(conditions.JOB_INPUT, what=f"the {m.replace('_', ' ')} method"))
        return causes

    def _trail_skips(self) -> None:
        from paralax.services import trail

        t = self.ctx.trail
        for e in self.methods_out.get("refused") or []:
            m = str(e.get("method") or "")
            causes = [trail.rule(str(e["rule"]))] if e.get("rule") else []
            t.skip(f"method: {m.replace('_', ' ')}", *causes, detail=str(e.get("reason") or "")[:300])
        for e in self.methods_out.get("skipped") or []:
            m = str(e.get("method") or "")
            reason = str(e.get("reason") or "")
            what = "every method" if m == "*" else m.replace("_", " ")
            causes = [trail.condition(METHOD_NOT_RUN, method=what, reason=reason)]
            if "PR-045" in reason:
                causes.append(trail.rule("PR-045"))
            t.skip(f"method: {what}", *causes)
        for e in self.methods_out.get("unavailable") or []:
            m = str(e.get("method") if isinstance(e, Mapping) else e)
            t.skip(f"method: {m.replace('_', ' ')}", trail.condition(METHOD_UNAVAILABLE, method=m))

    def _trail_outputs(self) -> None:
        from paralax.services import trail

        for f in self.findings:
            ref = f.get("id")
            if not ref:
                continue
            m = str(f.get("method") or "")
            basis: list[Any] = [trail.rule("PR-014")]
            if self.plan_row is not None and m in {
                canonical_method(str(x)) for x in self.plan_row.methods or []
            }:
                basis.insert(0, trail.plan(self.plan_row.id, m))
            self.ctx.trail.output("finding", f"ref:{ref}", intent=self.moment["sentence"], based_on=basis)

    def _cfg(self, key: str) -> dict[str, Any]:
        v = self.ctx.defaults.get(key)
        return dict(v) if isinstance(v, Mapping) else {}

    def _finding(self, **kw: Any) -> None:
        kw.setdefault("company_id", self.company.id)
        kw.setdefault("campaign_company_id", self.cc.id)
        self.findings.append(make_finding(**kw))

    # ---------------------------------------------------------------- google reviews

    def _place_id(self) -> str:
        ext = self.company.external_ids or {}
        return str(ext.get("google_place_id") or ext.get("place_id") or "")

    def _official(self, place_id: str) -> dict[str, Any]:
        """Official Places data: rating, rating count, up to 5 reviews (when the adapter exposes details)."""
        sig = self.company.size_signals or {}
        out: dict[str, Any] = {
            "rating": sig.get("rating", sig.get("google_rating")),
            "rating_count": sig.get("user_rating_count", sig.get("google_rating_count")),
            "reviews": [],
            "maps_url": sig.get("google_maps_uri") or "",
        }
        places = self.adapters.get("places") if place_id else None
        fn = None
        for name in ("place_details", "get_place_details", "details", "get_place"):
            fn = getattr(places, name, None) if places is not None else None
            if callable(fn):
                break
            fn = None
        if fn is not None:
            try:
                det = fn(place_id)
            except Exception as exc:  # noqa: BLE001 - official data is best effort; noted
                self.notes.append(f"places details failed: {type(exc).__name__}")
                det = None
            if det is not None:

                def g(k: str) -> Any:
                    return det.get(k) if isinstance(det, Mapping) else getattr(det, k, None)

                out["rating"] = g("rating") if g("rating") is not None else out["rating"]
                cnt = g("user_rating_count") if g("user_rating_count") is not None else g("userRatingCount")
                out["rating_count"] = cnt if cnt is not None else out["rating_count"]
                out["reviews"] = list(g("reviews") or [])[:5]
                out["maps_url"] = g("google_maps_uri") or g("googleMapsUri") or out["maps_url"]
        if not out["maps_url"] and place_id:
            out["maps_url"] = f"https://www.google.com/maps/place/?q=place_id:{place_id}"
        return out

    def _site_rating_findings(self) -> bool:
        """No Google place id (companies from OpenStreetMap or the owner's list have none): use the rating the
        company's OWN page publishes as structured data, if it does. Labelled as the site's rating, never as
        Google's, and never ranked. Returns True when a rating was found."""
        from paralax.agents.proxy_researcher.website import site_rating

        name, date_txt = self.company.name, fmt_date(self.now, self.tz_name)
        for page in self._load_pages():
            if not page.ok:
                continue
            got = site_rating(page.html)
            if got is None:
                continue
            stars, count = got
            ev = [self._page_ev(page)]
            self._finding(
                method="google_reviews",
                metric="site_rating",
                value=stars,
                unit="stars",
                kind="public_fact",
                text=f"The website of {name} showed a rating of {stars:.1f} stars from {count} reviews "
                f"on {date_txt}.",
                source_url=page.url,
                observed_at=self.now,
                evidence=ev,
                n=count,
                rankable=False,
            )
            self._finding(
                method="google_reviews",
                metric="site_review_count",
                value=count,
                unit="count",
                kind="public_fact",
                text=f"The website of {name} listed {count} reviews on {date_txt}.",
                source_url=page.url,
                observed_at=self.now,
                evidence=ev,
                n=count,
                rankable=False,
            )
            self.notes.append("no Google place id: used the rating the company's own site publishes")
            return True
        return False

    def _m_google_reviews(self) -> None:
        cfg = self._cfg("reviews")
        place_id = self._place_id()
        if not place_id:
            if not self._site_rating_findings():
                self.notes.append(
                    "google_reviews skipped: the company has no Google place id and its own site "
                    "publishes no rating"
                )
            return
        official = self._official(place_id)
        url = official["maps_url"]
        months = int(cfg.get("window_months", 12))
        window = Window(months_before(self.now, months), self.now)
        recent = Window(months_before(self.now, int(cfg.get("recent_window_months", 3))), self.now)
        date_txt = fmt_date(self.now, self.tz_name)
        name = self.company.name

        # public facts straight from the official API
        fact_sha = self.result.add_snapshot(
            snapshot_json(
                {
                    "place_id": place_id,
                    "rating": official["rating"],
                    "user_rating_count": official["rating_count"],
                    "captured_at_utc": self.now,
                }
            ),
            kind="places",
            evidence_type="source_url",
        )
        fact_ev = [evidence_item(fact_sha, evidence_type="source_url", captured_at=self.now, ref=url)]
        if official["rating"] is not None and official["rating_count"]:
            r, c = float(official["rating"]), int(official["rating_count"])
            self._finding(
                method="google_reviews",
                metric="google_rating",
                value=r,
                unit="stars",
                kind="public_fact",
                text=f"Google Maps showed {name} at {r:.1f} stars from {c} reviews on {date_txt}.",
                source_url=url,
                observed_at=self.now,
                evidence=fact_ev,
                n=c,
                rankable=False,
            )
            self._finding(
                method="google_reviews",
                metric="google_review_count",
                value=c,
                unit="count",
                kind="public_fact",
                text=f"Google Maps listed {c} reviews for {name} on {date_txt}.",
                source_url=url,
                observed_at=self.now,
                evidence=fact_ev,
                n=c,
                rankable=False,
            )

        rows = normalise_all(official["reviews"], source="places_api")
        minimum = int(cfg.get("min_reviews_for_rate", 20))
        scraped_by = "places_api"
        total = official["rating_count"]
        if len(rows) < minimum and (total is None or int(total) > len(rows)):
            reviews = self.adapters.get("reviews")
            if reviews is None:
                err = self.adapters.errors.get("reviews", "")
                why = "scraping off" if "review_scraping" in err else "no reviews adapter"
                self.notes.append(f"insufficient reviews; {why} ({len(rows)} official reviews < {minimum})")
            else:
                try:
                    got = reviews.fetch(
                        place_id, max_reviews=int(cfg.get("max_reviews", 200)), since=window.start
                    )
                    scraped_by = getattr(reviews, "name", "reviews")
                    seen = {(r.published_at, r.stars, r.text[:40]) for r in rows}
                    for r in normalise_all(got, source=scraped_by):
                        if (r.published_at, r.stars, r.text[:40]) not in seen:
                            rows.append(r)
                except Exception as exc:  # noqa: BLE001 - noted; the official data still stands
                    self.notes.append(f"reviews scraper failed: {type(exc).__name__}: {str(exc)[:120]}")
        self._review_findings(
            rows, window=window, recent=recent, cfg=cfg, url=url, source=scraped_by, place_id=place_id
        )

    def _review_findings(
        self,
        rows: list[ReviewRow],
        *,
        window: Window,
        recent: Window,
        cfg: dict[str, Any],
        url: str,
        source: str,
        place_id: str,
    ) -> None:
        if not rows:
            self.notes.append("no reviews available for review metrics")
            return
        in_win = [r for r in rows if window.contains(r.published_at)]
        sha = self.result.add_snapshot(
            snapshot_json(
                {
                    "place_id": place_id,
                    "source": source,
                    "sort": "newest",
                    "scraped_at_utc": self.now,
                    "window": window.label,
                    "recent_window": recent.label,
                    "reviews": [
                        {
                            "review_id": r.review_id,
                            "published_at": r.published_at,
                            "stars": r.stars,
                            "text": redact_names(r.text),
                            "owner_answered": r.answered,
                            "owner_response_at": r.owner_at,
                        }
                        for r in rows
                    ],
                }
            ),
            kind="reviews",
            evidence_type="scrape_export",
        )
        ev = [
            evidence_item(
                sha, evidence_type="scrape_export", captured_at=self.now, ref=f"{source}:{place_id}"
            )
        ]
        integ = integrity_flags(rows, window, cfg)
        self.internal["review_integrity"] = integ  # PR-038: internal only, never a finding
        metrics, notes = review_metrics(rows, window=window, recent=recent, cfg=cfg)
        self.notes.extend(notes)
        if integ["flags"]:
            clean = [r for r in in_win if r.review_id not in set(integ["flagged_review_ids"])]
            alt = response_rate(clean, {**cfg, "min_reviews_for_rate": 0}, window.label)  # internal view
            for m in metrics:
                if m.metric in ("owner_response_rate", "owner_response"):
                    m.extra["excluding_flagged"] = {
                        "value": alt.value,
                        "answered": alt.extra["answered"],
                        "n": alt.n,
                        "internal_only": True,
                    }
        for m in metrics:
            self._finding(**self._review_metric_kwargs(m, url=url, ev=ev, source=source))
        themes, coder = extract_themes(
            in_win, industry=self.industry, cfg=cfg, themes_cfg=self._cfg("review_themes"), llm=self.ctx.llm
        )
        for t in themes:
            share = f" ({t.share_percent}%)" if t.share_percent is not None else ""
            self._finding(
                method="google_reviews",
                metric="theme_mentions",
                value=t.value,
                value_num=float(t.count),
                unit="count",
                kind="measured",
                n=t.n,
                rankable=False,
                discriminator=f"{t.theme}:{t.polarity}",
                display=f"{t.value}{share}",
                text=(
                    f"{t.value} Google reviews{share} of {self.company.name} in the 12 months to "
                    f"{fmt_date(self.now, self.tz_name)} complain about {THEME_PLAIN.get(t.theme, t.theme)}."
                ),
                source_url=url,
                observed_at=self.now,
                evidence=ev,
                extra={
                    "theme": t.theme,
                    "polarity": t.polarity,
                    "share_percent": t.share_percent,
                    "review_ids": t.review_ids,
                    "quotes": t.quotes,
                    "coder": coder,
                    "window": window.label,
                },
            )

    def _review_metric_kwargs(self, m: Metric, *, url: str, ev: list[dict], source: str) -> dict[str, Any]:
        name, date_txt = self.company.name, fmt_date(self.now, self.tz_name)
        scope = f"{name}'s Google reviews from the 12 months to {date_txt}"
        texts = {
            "reviews_in_window": f"{m.n} Google reviews of {name} were published in the 12 months "
            f"to {date_txt}.",
            "owner_response_rate": f"The owner replied publicly to {m.display} of {scope}.",
            "owner_response": f"The owner replied publicly to {m.display} of {scope}.",
            "owner_response_days_median": (
                f"Across the {m.n} Google reviews of {name} the owner answered (12 months to {date_txt}), "
                f"the median owner reply came {m.value} days after the review."
            ),
            "negative_response_rate": f"The owner replied publicly to {m.display} of the 1-2 star "
            f"reviews in {scope}.",
            "negative_response": f"The owner replied publicly to {m.display} of the 1-2 star "
            f"reviews in {scope}.",
            "recent_owner_response_rate": (
                f"The owner replied publicly to {m.display} of {name}'s Google reviews from the "
                f"last 3 months "
                f"to {date_txt}."
            ),
            "recent_owner_response": (
                f"The owner replied publicly to {m.display} of {name}'s Google reviews from the "
                f"last 3 months "
                f"to {date_txt}."
            ),
            "rating_trend": (
                f"Google reviews of {name} from the last 3 months to {date_txt} rate it "
                f"{m.extra.get('recent_mean', 0):.1f} stars (n = {m.extra.get('recent_n')}), against "
                f"{m.extra.get('before_mean', 0):.1f} stars (n = {m.extra.get('before_n')}) in the "
                f"months before."
            ),
        }
        return dict(
            method="google_reviews",
            metric=m.metric,
            value=m.value,
            value_num=m.value_num,
            unit=m.unit,
            kind="measured",
            n=m.n,
            rankable=m.rankable,
            precision=m.precision,
            display=m.display,
            text=texts.get(m.metric, f"{m.metric}: {m.display} ({scope})."),
            source_url=url,
            observed_at=self.now,
            evidence=ev,
            primary=False,
            extra={**m.extra, "window": m.window, "rate": m.rate, "source": source},
        )

    # ---------------------------------------------------------------- website / booking

    def _load_pages(self) -> list[PageCheck]:
        if self.pages is None:
            cfg = self._cfg("website_audit")
            fetcher = self.adapters.get("web_fetch")
            if fetcher is None or not (self.company.website or "").strip():
                self.notes.append("website check skipped: no website or no web_fetch adapter")
                self.pages = []
            else:
                self.pages = fetch_pages(
                    fetcher, self.company.website, cfg.get("pages") or ["/"], now=self.now
                )
            self.pages += self._owner_pages(fetcher)
        return self.pages

    def _owner_pages(self, fetcher: Any) -> list[PageCheck]:
        """Pages the owner told us to read for this company (chat steering), each with the instruction as
        its cause in the agent trail."""
        from urllib.parse import urlsplit

        from paralax.services import steering, trail

        if fetcher is None or self.s is None:
            return []
        out: list[PageCheck] = []
        for url, note_id in steering.extra_urls(self.s, self.campaign.id, self.company.id):
            parts = urlsplit(url)
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            with self.ctx.trail.because(trail.note(note_id)):
                out += fetch_pages(fetcher, url, [path], now=self.now)
        return out

    def _page_ev(self, page: PageCheck) -> dict[str, Any]:
        sha = self.result.add_snapshot(page.html, kind="page", evidence_type="page_snapshot")
        return evidence_item(sha, evidence_type="page_snapshot", captured_at=page.fetched_at, ref=page.url)

    def _m_website_check(self) -> None:
        pages = self._load_pages()
        ok = [p for p in pages if p.ok]
        if not ok:
            if pages:
                self.notes.append("website check: no page could be loaded (all unknown)")
            return
        cfg = self._cfg("website_audit")
        domain = (self.company.normalized_domain or self.company.website or "").strip()
        date_txt = fmt_date(self.now, self.tz_name)
        by_path = {p.path: p for p in ok}
        for pres in check_presence(pages, cfg):
            if pres.value == "unknown":
                continue
            present = pres.value == "present"
            ev_pages = [by_path[pres.found_on]] if present and pres.found_on in by_path else ok
            plain = METRIC_PLAIN[pres.metric]
            text = (
                f"Our check of {domain} on {date_txt} found {plain} on {pres.found_on}."
                if present
                else f"Our check of {domain} on {date_txt} did not find {plain} on the pages checked "
                f"({', '.join(pres.pages_checked)})."
            )
            self._finding(
                method="website_check",
                metric=pres.metric,
                value=pres.value,
                value_num=1.0 if present else 0.0,
                unit="bool",
                kind="measured",
                text=text,
                source_url=ev_pages[0].url,
                observed_at=self.now,
                evidence=[self._page_ev(p) for p in ev_pages],
                rankable=False,
                extra={
                    "pages_checked": pres.pages_checked,
                    "evidence_refs": pres.evidence,
                    "absent_means": "not_found_on_pages_checked",
                },
            )

    def _m_booking_flow_test(self) -> None:
        pages = self._load_pages()
        links = booking_links(pages, self._cfg("website_audit"))
        if not links:
            self.notes.append("booking_flow_test: no public booking page found on the pages checked")
            return
        fetcher = self.adapters.get("web_fetch")
        tz = _tz(self.tz_name)
        action_log: list[str] = []
        for url in links[:2]:
            try:
                pg = fetcher.fetch(url)  # GET only: no form is filled, nothing is submitted
            except Exception as exc:  # noqa: BLE001 - robots / network: noted, never retried around
                action_log.append(f"GET {url} failed: {type(exc).__name__}")
                continue
            page = PageCheck(url, url, pg.status, pg.html, pg.sha256, pg.fetched_at or self.now)
            action_log.append(f"GET {url}")
            if not page.ok:
                continue
            slot = earliest_slot(page.html, now=self.now, tz=tz)
            action_log.append("read the earliest slot shown; stopped before any personal-data or submit step")
            if slot is None:
                self.notes.append(f"booking_flow_test: {url} shows no availability without interaction")
                continue
            days = days_until(slot, self.now, tz)
            self._finding(
                method="booking_flow_test",
                metric="booking_next_available_days",
                value=days,
                unit="days",
                kind="measured",
                precision="day",
                primary=self.moment["metric"] == "booking_next_available_days",
                text=(
                    f"The earliest slot {self.company.name}'s public online booking showed us on "
                    f"{fmt_date(self.now, self.tz_name)} was {days} days away."
                ),
                source_url=url,
                observed_at=self.now,
                evidence=[self._page_ev(page)],
                extra={
                    "slot_local": slot.astimezone(tz).isoformat(),
                    "action_log": action_log,
                    "stopped_before": ["submit", "hold", "payment", "personal_data"],
                },
            )
            return
        self.internal["booking_action_log"] = action_log


def window_for(now: datetime, months: int) -> Window:
    return Window(months_before(now, months), now)


__all__ = ["AGENT_NAME", "ProxyResearcher", "define_moment", "industry_key", "plan_methods", "window_for"]
