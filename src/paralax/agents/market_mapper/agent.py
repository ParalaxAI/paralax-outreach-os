"""Agent 1: Market Mapper. Turns the approved Direction Brief into industries and the companies under them.

Two input shapes:
- ``{"campaign_id": ..., "industry"?: {"id", "reason"}, "coverage_sample"?: {...}}``: the live path. Reads the
  campaign's approved brief, validates it (``brief_validation.validate_brief``), proposes industries with the
  LLM, maps the brief's own industry with Places (English + Arabic queries, tiled over the brief's emirates),
  dedupes, fetches each company's own website for public contacts and verifies emails.
- inline pieces (the test-set shape): ``brief``, ``places`` fixtures, ``tiles``, coverage counts, ``runs``.
  Each piece present is processed with the same functions; nothing touches the network.

The LLM is used only for judgement (the industry list and its reasons). Queries, tiling, dedupe, rows, pricing
and coverage are deterministic. Anything outside the defaults (adjacent industries, a new industry's query
map,
paid spend, an area that is not a UAE emirate) becomes a ``ProposedDecision`` and is not acted on.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from typing import Any

from pydantic import BaseModel, Field

from paralax.adapters.capabilities.listings import normalize_platform
from paralax.agents.base import AgentContext, AgentResult, LoggedDecision, ProposedDecision
from paralax.agents.market_mapper import checks as _checks  # noqa: F401  (registers the hard checks)
from paralax.agents.market_mapper.brief_validation import validate_brief
from paralax.agents.market_mapper.dedupe import (
    DedupeConfig,
    assign_industries,
    build_rows,
    dedupe,
    listing_from_fixture,
    listing_from_place,
    listing_from_platform,
    phone_type,
    prefilter,
    reject_rows,
)
from paralax.agents.market_mapper.geo import emirate_bboxes, emirates_in
from paralax.agents.market_mapper.names import basic, similarity
from paralax.agents.market_mapper.stats import coverage_from_counts, size_estimates
from paralax.agents.market_mapper.tiling import (
    SKU_TO_PRICING_KEY,
    RequestBudget,
    TilingConfig,
    classify_tile,
    free_allowance,
    initial_tile_count,
    projected_cost_usd,
    tile_query,
)
from paralax.agents.registry import register_agent
from paralax.domain.contacts import contact_verification, is_role_address
from paralax.domain.normalize import normalize_domain, normalize_email, normalize_phone
from paralax.orchestrator.errors import Permanent
from paralax.services import trail

AGENT = "market_mapper"
# Agent trail: the playbook rule behind each kind of rejected listing (owner, 29 Nov 2026).
REJECT_RULES = {
    "closed": "MM-020",
    "outside_geography": "MM-010",
    "do_not_target": "MM-010",
    "irrelevant_to_brief": "MM-010",
    "platform_only": "MM-029",
}
MAP_SOURCE_NAMES = {"osm": "OpenStreetMap", "google": "Google Maps", "fake": "the map"}
SPEND_KEY = "places.propose_if_projected_spend_usd_over"
ENRICH_SITES_AT_ONCE = 6  # different companies' sites read in parallel (each site keeps its own pacing gap)
CONTACT_LINK_WORDS = (
    "contact",
    "about",
    "branch",
    "location",
    "showroom",
    "find-us",
    "اتصل",
    "تواصل",
    "من نحن",
    "فروع",
)
SKIP_LINK_SUFFIXES = (
    ".pdf",
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".svg",
    ".zip",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".mp4",
)
FREE_MAIL_DOMAINS = ("gmail.com", "outlook.com", "hotmail.com", "yahoo.com", "icloud.com", "live.com")
# Site builders and agencies whose address shows in a footer ("designed by") and is never the company's.
BUILDER_DOMAINS = ("wix.com", "wixsite.com", "squarespace.com", "shopify.com", "wordpress.com", "godaddy.com")


def contact_link_rank(low: str) -> int:
    """Lower is read first: a 'contact' page before 'about' before 'branches' (the page budget is small)."""
    for i, word in enumerate(CONTACT_LINK_WORDS):
        if word in low:
            return i
    return len(CONTACT_LINK_WORDS)


def email_domain_match(email: str, website_domain: str | None) -> str:
    """own: the company's own domain; freemail: a mailbox on a public provider; other: neither."""
    domain = email.rsplit("@", 1)[-1].casefold()
    site = (website_domain or "").casefold().removeprefix("www.")
    if site and (domain == site or domain.endswith("." + site) or site.endswith("." + domain)):
        return "own"
    if domain in FREE_MAIL_DOMAINS:
        return "freemail"
    return "other"


# ----------------------------------------------------------------------------------------- LLM schemas


class IndustryCandidate(BaseModel):
    id: str = Field(description="snake_case industry id; reuse the known ids where they fit")
    name: str
    reason: str = Field(
        description="one sentence: the moment of pain in this business model and what it costs"
    )
    is_brief_industry: bool = False
    estimated_companies: int | None = Field(
        default=None, description="rough count in the geography (estimate)"
    )
    offer_value: float | None = Field(
        default=None, description="1 (low) to 5 (high) value of the offer per company"
    )
    reachability: float | None = Field(default=None, description="0 to 1: share with public phones/websites")
    estimate_basis: str = ""
    places_type: str | None = Field(default=None, description="Google Places Table A type, if one fits")
    keywords_en: list[str] = Field(default_factory=list)
    keywords_ar: list[str] = Field(default_factory=list)
    listing_platforms: list[str] = Field(
        default_factory=list,
        description="domains of sites that list many businesses of this industry in the geography in one "
        "place (e.g. booking.com for hotels, a dealer directory for car dealers); only sites you know exist",
    )
    rule_ids: list[str] = Field(default_factory=list)


class IndustriesProposal(BaseModel):
    problem_restatement: str = Field(
        description="<who> loses <what> when <moment> is <slow, manual or missed>"
    )
    industries: list[IndustryCandidate]
    suggestion_note: str = ""


# ----------------------------------------------------------------------------------------- helpers


def _iso(v: Any) -> Any:
    return v.isoformat() if isinstance(v, date | datetime) else v


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (text or "").casefold()).strip("_")


def brief_from_model(brief: Any) -> dict[str, Any]:
    return {
        "id": brief.id,
        "direction": brief.direction,
        "offer": brief.offer,
        "geography": brief.geography,
        "goal": {"number": brief.goal_number, "metric": brief.goal_metric, "date": brief.goal_date},
        "limits": dict(brief.limits or {}),
    }


def _need(ctx: AgentContext, key: str) -> Any:
    v = ctx.defaults.get(key)
    if v is None:
        raise Permanent(f"{AGENT}: defaults.yaml has no {key!r}")
    return v


class _Run:
    def __init__(self, ctx: AgentContext) -> None:
        self.ctx = ctx
        self.d = ctx.defaults
        self.cfg = DedupeConfig.from_defaults(ctx.defaults)
        self.now = ctx.clock.now()
        self.now_iso = self.now.isoformat()
        self.logged: list[LoggedDecision] = []
        self.proposals: list[ProposedDecision] = []
        self.human_tasks: list[dict[str, Any]] = []
        self.run_log: list[dict[str, Any]] = []
        self.flags: list[str] = []
        self.wait = False

    def log(
        self,
        choice: str,
        *,
        rules: list[str],
        reasoning: str = "",
        options: list[Any] | None = None,
        confidence: float = 1.0,
        inputs: str = "",
    ) -> None:
        self.logged.append(
            LoggedDecision(
                choice=choice[:2000],
                options_considered=list(options or []),
                reasoning=reasoning,
                confidence=confidence,
                inputs_summary=inputs[:2000],
                rule_ids=rules,
            )
        )

    def result(self, output: dict[str, Any]) -> AgentResult:
        output.setdefault("flags", [])
        output["flags"] = list(dict.fromkeys([*output["flags"], *self.flags]))
        output["run_log"] = self.run_log
        output["playbook_version"] = self.ctx.knowledge.version if self.ctx.knowledge else None
        return AgentResult(
            output=output,
            logged_decisions=self.logged,
            proposed_decisions=self.proposals,
            human_tasks=self.human_tasks,
            wait_for_decisions=self.wait,
        )

    # ------------------------------------------------------------------ A. brief

    def validate(self, brief: Mapping[str, Any], today: date) -> dict[str, Any]:
        goal = brief.get("goal") or {}
        v = validate_brief(
            brief.get("direction"),
            brief.get("offer"),
            brief.get("geography"),
            goal.get("number"),
            goal.get("metric"),
            goal.get("date"),
            dict(brief.get("limits") or {}),
            today=today,
        )
        self.log(
            "accept_brief" if v.ok else "return_brief",
            rules=["MM-001", "MM-002", "MM-003", "MM-004"],
            reasoning="; ".join(v.reasons) or "direction names a payable problem; goal is a dated number",
            inputs=f"brief {brief.get('id') or ''} validated against {today.isoformat()}",
        )
        return {"accepted": v.ok, "reasons": list(v.reasons), "validated_on": today.isoformat()}

    # ------------------------------------------------------------------ B. industries

    def industries(self, brief: Mapping[str, Any]) -> dict[str, Any]:
        min_n = int(_need(self.ctx, "industries.min_candidates"))
        max_words = int(_need(self.ctx, "industries.reason_max_words"))
        known = sorted((_need(self.ctx, "places.type_map") or {}).keys())
        kb = self.ctx.knowledge
        system = (
            "You are Agent 1, the Market Mapper of Paralax Outreach OS (B2B outreach in the UAE).\n"
            + (kb.prompt_context() if kb else "")
            + "\nTask (playbook section B): restate the brief's problem as an industry-neutral job "
            f"(MM-006); list at least {min_n} candidate industries that share the same moment of pain, "
            "including the brief's own industry marked is_brief_industry=true (MM-007); give each a "
            f"one-sentence reason of at most {max_words} words naming the moment in that business model "
            "and what it costs (MM-008); give bottom-up ranking inputs (estimated_companies in the "
            "geography, offer_value 1-5, reachability 0-1), all labelled estimates (MM-009). Never change "
            "the brief (MM-005): put any suggestion in suggestion_note. Reuse these industry ids where they "
            f"fit: {', '.join(known)}. For an industry not in that list, give a Google Places type (if one "
            "exists) and English and Arabic search keywords. For each industry, name the listing platforms "
            "(sites that list many of these businesses in the geography in one place) in listing_platforms "
            "(MM-046). Cite rule ids in rule_ids."
        )
        user = (
            "Approved Direction Brief:\n"
            f"- direction: {brief.get('direction')}\n- offer: {brief.get('offer')}\n"
            f"- geography: {brief.get('geography')}\n- goal: {_iso_goal(brief.get('goal'))}\n"
            f"- limits: {dict(brief.get('limits') or {})}\n"
        )
        prop = self.ctx.llm.complete_json(
            "market_mapper.industries", system=system, user=user, schema=IndustriesProposal
        )
        seen: dict[str, dict[str, Any]] = {}
        for c in prop.industries:
            iid = _slug(c.id or c.name)
            if not iid or iid in seen:
                continue
            score = float(c.estimated_companies or 0) * float(c.offer_value or 0) * float(c.reachability or 0)
            words = len(c.reason.split())
            seen[iid] = {
                "id": iid,
                "name": c.name,
                "reason": c.reason.strip(),
                "reason_words": words,
                "is_brief_industry": bool(c.is_brief_industry),
                "estimate": {
                    "label": "estimate",
                    "companies": c.estimated_companies,
                    "offer_value": c.offer_value,
                    "reachability": c.reachability,
                    "basis": c.estimate_basis,
                },
                "rank_score": round(score, 3),
                "known_query_map": iid in known,
                "places_type": c.places_type,
                "keywords_en": list(c.keywords_en),
                "keywords_ar": list(c.keywords_ar),
                "listing_platforms": [str(x) for x in c.listing_platforms if str(x).strip()],
                "rule_ids": list(c.rule_ids),
            }
        ranked = sorted(seen.values(), key=lambda x: -x["rank_score"])
        for i, ind in enumerate(ranked, 1):
            ind["rank"] = i
        brief_inds = [x for x in ranked if x["is_brief_industry"]]
        chosen = (brief_inds or ranked or [None])[0]
        flags = []
        if len(ranked) < min_n:
            flags.append("too_few_candidates")
        if not brief_inds:
            flags.append("brief_industry_not_identified")
        long = [x["id"] for x in ranked if x["reason_words"] > max_words or not x["reason"]]
        if long:
            flags.append("reason_too_long_or_missing")
        self.flags += flags
        self.log(
            f"start with {chosen['id'] if chosen else 'nothing'}",
            rules=["MM-006", "MM-007", "MM-008", "MM-009", "MM-005"],
            options=[x["id"] for x in ranked],
            reasoning=(
                f"{len(ranked)} candidates ranked by estimated companies x offer value x reachability; the "
                "brief's own industry is mapped first (MM-005), the rest wait for approval"
            ),
            confidence=0.7 if flags else 0.85,
            inputs=prop.problem_restatement,
        )
        return {
            "problem_restatement": prop.problem_restatement,
            "industries": ranked,
            "chosen_first": chosen["id"] if chosen else None,
            "suggestion_note": prop.suggestion_note,
            "flags": flags,
        }

    def propose_adjacent(self, inds: dict[str, Any], *, campaign_id: str | None) -> None:
        others = [x for x in inds["industries"] if x["id"] != inds["chosen_first"]]
        if not others:
            return
        chosen = next((x for x in inds["industries"] if x["id"] == inds["chosen_first"]), None)
        # The ranks are over ALL candidates; the brief's own industry is mapped now (MM-005) and so is not in
        # this list. Say so, or the list looks like it skips a rank (owner report 9 Nov: "rank 2 missing").
        note = (
            f" Rank {chosen['rank']}, {chosen['name']}, is the brief's own industry: it is being mapped now "
            "and needs no approval, so it is not in this list."
            if chosen
            else ""
        )
        self.proposals.append(
            ProposedDecision(
                default_key="industries.adjacent",
                proposed_value=[
                    {
                        "id": x["id"],
                        "name": x.get("name") or x["id"],
                        "reason": x["reason"],
                        "rank": x["rank"],
                    }
                    for x in others
                ],
                scope_type="campaign",
                scope_ref={"campaign_id": campaign_id} if campaign_id else {},
                reasoning=(
                    "Start wide, then narrow (MM-007, MM-009): these industries share the brief's moment of "
                    "pain. The approved brief covers only its own industry, so mapping them needs approval."
                    + note
                ),
                options_considered=[x["id"] for x in others],
                expected_effect="more companies with the same problem; counts are estimates until mapped",
                risk="mapping effort and Places requests for industries the founder may not want",
                confidence=0.6,
            )
        )

    def propose_query_map(self, ind: Mapping[str, Any], *, campaign_id: str | None) -> None:
        self.proposals.append(
            ProposedDecision(
                default_key=f"places.type_map.{ind['id']}",
                proposed_value={
                    "included_type": ind.get("places_type"),
                    "keywords_en": ind.get("keywords_en") or [ind["name"]],
                    "keywords_ar": ind.get("keywords_ar") or [],
                },
                scope_type="campaign",
                scope_ref={"campaign_id": campaign_id} if campaign_id else {},
                reasoning=f"No approved Places query map for {ind['id']} (MM-012); drafted from the LLM "
                f"proposal.",
                expected_effect="lets the mapper query this industry",
                confidence=0.5,
            )
        )
        self.wait = True

    # ------------------------------------------------------------------ C. queries + tiling

    def queries(self, industry_id: str, override: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        tm = dict((self.d.get("places.type_map") or {}).get(industry_id) or override or {})
        langs = [str(x) for x in _need(self.ctx, "places.languages")]
        out: list[dict[str, Any]] = []
        if "en" in langs:
            if tm.get("included_type"):
                out.append(
                    {
                        "text": str(tm["included_type"]).replace("_", " "),
                        "language": "en",
                        "kind": "categorical",
                        "included_type": tm["included_type"],
                    }
                )
            out += [{"text": k, "language": "en", "kind": "keyword"} for k in tm.get("keywords_en") or []]
        if "ar" in langs:
            out += [{"text": k, "language": "ar", "kind": "keyword"} for k in tm.get("keywords_ar") or []]
        seen, uniq = set(), []
        for q in out:
            k = (q["text"].casefold(), q["language"])
            if k not in seen:
                seen.add(k)
                uniq.append(q)
        self.log(
            f"{len(uniq)} queries for {industry_id} in {'+'.join(langs)}",
            rules=["MM-012", "MM-016"],
            options=[f"{q['language']}:{q['text']}" for q in uniq],
            reasoning="categorical query from the Table A type plus keyword queries, English and Arabic",
        )
        return uniq

    def month_places_calls(self) -> int:
        s = self.ctx.session
        if s is None:
            return 0
        from sqlalchemy import func, select

        from paralax.db.models import AdapterCall

        start = datetime(self.now.year, self.now.month, 1, tzinfo=UTC)
        return int(
            s.scalar(
                select(func.count(AdapterCall.id)).where(
                    AdapterCall.capability == "places", AdapterCall.started_at >= start
                )
            )
            or 0
        )

    def plan_budget(
        self,
        places: Any,
        areas: Mapping[str, Any],
        n_queries: int,
        *,
        campaign_id: str | None,
        budget_usd: Any,
    ) -> tuple[RequestBudget | None, dict[str, Any]]:
        """Price the sweep before running it (MM-018). Returns (budget, cost report); budget None = do not
        run."""
        tcfg = TilingConfig.from_defaults(self.d)
        tiles = sum(initial_tile_count(a, tcfg.initial_side_m) for a in areas.values())
        requests = tiles * n_queries
        sku = getattr(places, "sku", None)
        pricing = dict(_need(self.ctx, "places.pricing"))
        report: dict[str, Any] = {
            "initial_tiles": tiles,
            "queries": n_queries,
            "projected_min_requests": requests,
            "adapter": getattr(places, "name", type(places).__name__),
            "sku": sku,
            "brief_budget": budget_usd,
        }
        if sku is None:  # an adapter that reports no SKU is not billed (the fakes)
            report.update({"projected_cost_usd": 0.0, "proposal_required": False})
            return RequestBudget(None), report
        key = SKU_TO_PRICING_KEY.get(str(sku), f"text_search_{sku}")
        free = free_allowance(pricing, key)
        free_left = max(0.0, free - self.month_places_calls())
        cost = projected_cost_usd(requests, pricing=pricing, key=key, free_remaining=free_left)
        threshold = float(_need(self.ctx, SPEND_KEY))
        report.update(
            {
                "pricing_key": key,
                "free_remaining": free_left if free_left != float("inf") else "unlimited",
                "projected_cost_usd": cost,
                "proposal_required": cost > threshold,
            }
        )
        per_req = float((pricing.get(key) or {}).get("usd_per_1000", 0) or 0) / 1000
        free_cap = None if free_left == float("inf") else int(free_left)
        if cost <= threshold:
            self.log(
                f"sweep within the free allowance ({requests} requests, ${cost})", rules=["MM-017", "MM-018"]
            )
            return RequestBudget(free_cap), report
        scope = {"campaign_id": campaign_id} if campaign_id else {}
        prior = self.ctx.prior_decision(SPEND_KEY, scope_ref=scope)
        if prior is not None and prior.status == "approved":
            approved = float(prior.proposed_value or 0)
            extra = int(approved / per_req) if per_req else 0
            report["approved_usd"] = approved
            self.log(f"approved spend ${approved} applied", rules=["MM-018"])
            return RequestBudget((free_cap or 0) + extra), report
        if prior is not None and prior.status == "rejected":
            report["proposal_rejected"] = True
            self.log("spend rejected: sweep only within the free allowance", rules=["MM-018"])
            return (RequestBudget(free_cap) if free_cap else None), report
        self.proposals.append(
            ProposedDecision(
                default_key=SPEND_KEY,
                proposed_value=cost,
                scope_type="campaign",
                scope_ref=scope,
                reasoning=(
                    f"The sweep needs at least {requests} Places requests ({tiles} tiles x {n_queries} "
                    "queries) at "
                    f"{key}; {free_left} free requests remain this month, so it would cost about US${cost} "
                    f"(brief budget: {budget_usd}). Cheaper option: fewer languages or keyword queries, or "
                    "fewer emirates."
                ),
                options_considered=[
                    "approve the spend",
                    "English only",
                    "fewer emirates",
                    "categorical query only",
                ],
                expected_effect="complete Places coverage of the brief's geography for this industry",
                cost_estimate=f"US${cost} (projection at list price)",
                risk="spend above the free allowance",
                confidence=0.8,
            )
        )
        self.wait = True
        return None, report

    def sweep(
        self, places: Any, queries: list[dict[str, Any]], areas: Mapping[str, Any], budget: RequestBudget
    ) -> tuple[list[Any], list[dict[str, Any]]]:
        tcfg = TilingConfig.from_defaults(self.d)
        hits: list[Any] = []
        summaries = []
        mask = ",".join(getattr(places, "fields", ())) or "adapter_default"
        for q in queries:
            for area_id, rect in areas.items():
                run = tile_query(
                    places.search,
                    q["text"],
                    language=q["language"],
                    area=rect,
                    area_id=area_id,
                    cfg=tcfg,
                    budget=budget,
                )
                summaries.append({**run.summary(), "area": area_id, "kind": q["kind"]})
                self.run_log.append(
                    {
                        "capability": "places",
                        "action": "search",
                        "query": q["text"],
                        "language": q["language"],
                        "area": area_id,
                        "requests": run.requests,
                        "field_mask": mask,
                        "location": "locationRestriction:rectangle",
                    }
                )
                for p in run.places.values():
                    hits.append((p, q))
                if budget.exhausted:
                    break
            if budget.exhausted:
                self.flags.append("request_budget_exhausted")
                break
        sat = sum(len(s["saturated_at_min_size"]) for s in summaries)
        self.log(
            f"{sum(s['requests'] for s in summaries)} Places requests over {len(areas)} area(s)",
            rules=["MM-013", "MM-014", "MM-017"],
            reasoning=f"saturated tiles were split; {sat} tile(s) stayed saturated at the minimum size",
        )
        return hits, summaries

    # ------------------------------------------------------------------ C2. listing platforms (MM-041..046)

    def run_platforms(
        self, campaign: Any, ind: Mapping[str, Any], locations: list[str], *, campaign_id: str
    ) -> tuple[list[tuple[Any, dict[str, Any], str]], dict[str, Any]]:
        """Platforms first (MM-041), behind the owner's listing_scraping switch (MM-042)."""
        from paralax.services.campaign_options import listing_scraping

        specs = self.platforms_for(ind)
        report: dict[str, Any] = {
            "switch": "listing_scraping",
            "configured": [s["platform"] for s in specs],
            "by_platform": {},
            "listings": 0,
            "detail_reads": 0,
        }
        if not listing_scraping(campaign):
            report["status"] = "skipped_switch_off"
            if specs:
                self.flags.append("listing_platforms_skipped")
                self.log(
                    f"skipped listing platforms {', '.join(report['configured'])}: listing_scraping is off",
                    rules=["MM-042"],
                    reasoning="the owner has not accepted the platforms' terms-of-use risk for this campaign",
                )
            return [], report
        self.propose_platforms(ind, specs, campaign_id=campaign_id)
        if not specs:
            report["status"] = "none_configured"
            return [], report
        try:
            source = self.ctx.adapters["listings"]
        except Exception as exc:  # noqa: BLE001 - no reader: the map sweep still runs
            report.update({"status": "unavailable", "error": str(exc)[:240]})
            self.flags.append("listings_unavailable")
            self.run_log.append({"capability": "listings", "action": "unavailable", "error": str(exc)[:200]})
            return [], report
        hits, by = self.platform_sweep(source, specs, locations)
        known = self.campaign_listing_urls(campaign_id)
        reads = self.platform_details(source, hits, known_urls=known, report=by)
        report.update({"status": "swept", "by_platform": by, "listings": len(hits), "detail_reads": reads})
        return hits, report

    def campaign_listing_urls(self, campaign_id: str) -> set[str]:
        s = self.ctx.session
        if s is None:
            return set()
        from sqlalchemy import select

        from paralax.db.models import CampaignCompany, Company

        rows = s.scalars(
            select(Company.external_ids)
            .join(CampaignCompany, CampaignCompany.company_id == Company.id)
            .where(CampaignCompany.campaign_id == campaign_id)
        )
        out: set[str] = set()
        for ext in rows:
            for urls in ((ext or {}).get("listing_urls") or {}).values():
                out.update(str(u) for u in urls or [])
        return out

    def platforms_for(self, ind: Mapping[str, Any]) -> list[dict[str, Any]]:
        """The configured platforms for an industry (an approved Gate 4 change replaces the list, MM-046)."""
        raw = self.d.get(f"listing_platforms.{ind['id']}") or []
        out: list[dict[str, Any]] = []
        for x in raw if isinstance(raw, list) else []:
            spec = {"platform": x} if isinstance(x, str) else dict(x) if isinstance(x, Mapping) else {}
            p = normalize_platform(str(spec.get("platform") or ""))
            if p and all(o["platform"] != p for o in out):
                spec["platform"] = p
                spec["query"] = str(spec.get("query") or ind.get("name") or ind["id"]).strip()
                spec["detail"] = str(spec.get("detail") or "when_no_contact")
                out.append(spec)
        return out

    def propose_platforms(
        self, ind: Mapping[str, Any], configured: list[dict[str, Any]], *, campaign_id: str | None
    ) -> None:
        """Platforms the model suggested that are not configured become ONE Gate 4 proposal (never used before
        approval, MM-046). A key already proposed for this campaign is not proposed again."""
        if not self.d.get("listings.propose_new_platforms", True):
            return
        have = {c["platform"] for c in configured}
        new = []
        for x in ind.get("listing_platforms") or []:
            p = normalize_platform(str(x))
            if p and "." in p and p not in have and p not in new:
                new.append(p)
        if not new:
            return
        key = f"listing_platforms.{ind['id']}"
        s = self.ctx.session
        if s is not None and campaign_id:
            from sqlalchemy import select

            from paralax.db.models import Decision

            asked = s.scalars(
                select(Decision.id).where(Decision.campaign_id == campaign_id, Decision.default_key == key)
            ).first()
            if asked is not None:
                return
        query = str(ind.get("name") or ind["id"])
        self.proposals.append(
            ProposedDecision(
                default_key=key,
                proposed_value=[
                    *configured,
                    *({"platform": p, "query": query, "detail": "never"} for p in new),
                ],
                scope_type="campaign",
                scope_ref={"campaign_id": campaign_id} if campaign_id else {},
                reasoning=(
                    f"Sites that list many {query.lower()} in one place are the cheapest first source "
                    f"(MM-041). Not configured yet: {', '.join(new)} (suggested by the model, not verified). "
                    "Approving adds them to this campaign's platform sweep, read by the TinyFish web agent."
                ),
                options_considered=["add them", "keep the configured platforms only"],
                expected_effect="more companies found in one pass",
                cost_estimate="TinyFish about US$0.016 per agent step; a results page is usually 10-30 steps",
                risk="the site's terms may forbid automated collection; it may block the reader",
                confidence=0.5,
            )
        )

    def platform_sweep(
        self, source: Any, specs: list[dict[str, Any]], locations: list[str]
    ) -> tuple[list[tuple[Any, dict[str, Any], str]], dict[str, Any]]:
        """Read every configured platform for every emirate, page by page (MM-041). One platform failing never
        stops the others."""
        page_limit = int(self.d.get("listings.page_limit") or 50)
        max_pages = int(self.d.get("listings.max_pages_per_platform") or 10)
        max_listings = int(self.d.get("listings.max_listings_per_platform") or 400)
        hits: list[tuple[Any, dict[str, Any], str]] = []
        seen: set[str] = set()
        report: dict[str, Any] = {}
        for spec in specs:
            p, q = spec["platform"], spec["query"]
            rep = report.setdefault(p, {"query": q, "listings": 0, "calls": 0, "errors": []})
            for loc in locations:
                token: str | None = None
                got = 0
                for _ in range(max_pages):
                    try:
                        page = source.search(p, q, location=loc, page_token=token, limit=page_limit)
                    except Exception as exc:  # noqa: BLE001 - one platform never fails the run
                        err = f"{loc}: {type(exc).__name__}: {exc}"[:240]
                        rep["errors"].append(err)
                        self.run_log.append(
                            {"capability": "listings", "action": "error", "platform": p, "error": err}
                        )
                        break
                    rep["calls"] += 1
                    self.run_log.append(
                        {
                            "capability": "listings",
                            "action": "search",
                            "platform": p,
                            "query": q,
                            "location": loc,
                            "page_token": token,
                            "results": len(page.listings),
                        }
                    )
                    for li in page.listings:
                        if li.listing_url in seen or got >= max_listings:
                            continue
                        seen.add(li.listing_url)
                        hits.append((li, spec, loc))
                        got += 1
                        rep["listings"] += 1
                    token = page.next_page_token
                    if not token or not page.listings or got >= max_listings:
                        break
            used = getattr(source, "used", None)
            rep["reader"] = (used or {}).get(p) if isinstance(used, Mapping) else None
            rep["reader"] = rep["reader"] or getattr(source, "name", None)
        if any(r["errors"] for r in report.values()):
            self.flags.append("listing_platform_errors")
        self.log(
            f"read {len(specs)} listing platform(s) for {', '.join(locations)}: "
            + "; ".join(f"{p} {r['listings']} listings" for p, r in report.items()),
            rules=["MM-041", "MM-042"],
            options=[s["platform"] for s in specs],
            reasoning="platforms list many companies in one place, so they are read before the map sweep",
        )
        return hits, report

    def platform_details(
        self,
        source: Any,
        hits: list[tuple[Any, dict[str, Any], str]],
        *,
        known_urls: set[str],
        report: dict[str, Any],
    ) -> int:
        """Read listing pages (MM-045): a listing with no phone and no website first (that is what makes it
        a company we can reach), up to ``listings.detail_max_per_run``. Pages already in the campaign are
        skipped. Replaces each hit's row with the fuller detail row."""
        budget = int(self.d.get("listings.detail_max_per_run") or 0)
        want: list[tuple[int, int, int]] = []
        for i, (li, spec, _) in enumerate(hits):
            mode = spec.get("detail", "when_no_contact")
            if mode == "never" or li.listing_url in known_urls:
                continue
            missing = not li.phones and not li.website
            if mode == "always" or (mode == "when_no_contact" and missing):
                size = int(li.review_count or 0) + int((li.extra or {}).get("cars_listed") or 0)
                want.append((0 if missing else 1, -size, i))
        reads = 0
        for _, _, i in sorted(want)[: max(0, budget)]:
            li, spec, loc = hits[i]
            try:
                full = source.detail(li.listing_url)
            except Exception as exc:  # noqa: BLE001
                err = f"{type(exc).__name__}: {exc}"[:240]
                self.run_log.append(
                    {"capability": "listings", "action": "error", "url": li.listing_url, "error": err}
                )
                continue
            reads += 1
            self.run_log.append({"capability": "listings", "action": "detail", "url": li.listing_url})
            merged = full.model_copy(
                update={
                    "platform": li.platform,
                    "listing_url": li.listing_url,
                    "listing_id": full.listing_id or li.listing_id,
                    "location": full.location or li.location,
                    "address": full.address or li.address,
                    "city": full.city or li.city,
                    "extra": {**(li.extra or {}), **(full.extra or {})},
                    "rating": full.rating if full.rating is not None else li.rating,
                    "rating_scale": full.rating_scale or li.rating_scale,
                    "review_count": full.review_count if full.review_count is not None else li.review_count,
                    "star_class": full.star_class if full.star_class is not None else li.star_class,
                    "price_band": full.price_band or li.price_band,
                    "category": full.category or li.category,
                }
            )
            hits[i] = (merged, spec, loc)
            report.setdefault(li.platform, {}).setdefault("detail_reads", 0)
            report[li.platform]["detail_reads"] += 1
        if want:
            self.log(
                f"read {reads} listing page(s) of {len(want)} wanted (cap {budget})",
                rules=["MM-045", "MM-039"],
                reasoning="listings without a phone or website first: the listing page often shows them",
            )
        return reads

    def source_summary(
        self, companies: list[dict[str, Any]], *, map_name: str, industry: str, platforms: dict[str, Any]
    ) -> dict[str, Any]:
        """How many companies came from each source, and the owner's chat line (MM-044)."""
        by: dict[str, int] = {}
        multi = 0
        for c in companies:
            found = []
            for s in c.get("sources") or []:
                kind = s.get("kind")
                k = s.get("platform") if kind == "listing" else map_name if kind == "places" else None
                if k and k not in found:
                    found.append(k)
            for k in found:
                by[k] = by.get(k, 0) + 1
            multi += len(found) > 1
        n = len(companies)
        parts = [f"{v} from {k}" for k, v in sorted(by.items(), key=lambda kv: -kv[1])]
        if multi:
            parts.append(f"{multi} on {'both' if len(by) == 2 else 'more than one'}")
        line = f"Found {n} {industry}" + (": " + ", ".join(parts) if parts else "") + "."
        status = platforms.get("status")
        if status == "skipped_switch_off":
            line += (
                f" Listing platforms ({', '.join(platforms.get('configured') or [])}) were skipped: the "
                "listing scraping switch is off for this campaign."
            )
        failed = [p for p, r in (platforms.get("by_platform") or {}).items() if r.get("errors")]
        if failed:
            line += f" Could not read: {', '.join(failed)} (see the run log)."
        return {"companies": n, "by_source": by, "on_more_than_one": multi, "message": line}

    # ------------------------------------------------------------------ D/E. rows

    def rows(
        self,
        listings: list[Any],
        *,
        allowed_emirates: list[str],
        do_not_target: list[str],
        mapped_industry: str | None,
        segments: list[str] | None,
    ) -> dict[str, Any]:
        kept, rejected = prefilter(listings, self.cfg, allowed_emirates=allowed_emirates)
        res = dedupe(kept, self.cfg)
        rows = build_rows(res, self.cfg, retrieved_at=self.now_iso)
        allowed_industries = [mapped_industry] if mapped_industry else list(segments or [])
        rows, rejected2 = reject_rows(
            rows,
            do_not_target=do_not_target,
            cfg=self.cfg,
            allowed_industries=allowed_industries,
        )
        rejected += rejected2
        seg = assign_industries(rows, self.cfg, mapped_industry=mapped_industry, segments=segments)
        self.log(
            f"{len(rows)} companies from {len(listings)} listings; {len(res.merges)} merges, "
            f"{len(res.review)} for review",
            rules=["MM-022", "MM-023", "MM-024", "MM-025", "MM-026", "MM-027"],
            options=[m["rule"] for m in res.merges],
        )
        if rejected:
            reasons: dict[str, int] = {}
            for r in rejected:
                reasons[r["reason"]] = reasons.get(r["reason"], 0) + 1
            self.log(
                f"rejected {len(rejected)} rows: {reasons}",
                rules=["MM-010", "MM-012", "MM-020", "MM-028", "MM-029"],
            )
        if res.review:
            self.flags.append("dedupe_review_pending")
        return {
            "companies": rows,
            "rejected": rejected,
            "segments": seg,
            "dedupe": {"groups": res.merged_groups(), "review": res.review, "merges": res.merges},
        }

    # ------------------------------------------------------------------ website contacts

    def enrich(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        fetcher = verifier = None
        try:
            fetcher = self.ctx.adapters["web_fetch"]
        except Exception as exc:  # noqa: BLE001 - an optional tool: the row keeps its Places data
            self.flags.append("web_fetch_unavailable")
            self.run_log.append({"capability": "web_fetch", "action": "unavailable", "error": str(exc)[:200]})
        try:
            verifier = self.ctx.adapters["email_verifier"]
        except Exception as exc:  # noqa: BLE001
            self.flags.append("email_verifier_unavailable")
            self.run_log.append(
                {"capability": "email_verifier", "action": "unavailable", "error": str(exc)[:200]}
            )
        from paralax.adapters.capabilities.web_fetch import RobotsDisallowed, extract_contacts, extract_links

        max_pages = int(_need(self.ctx, "pacing.max_pages_per_site"))
        region = self.cfg.default_region
        stats = {
            "sites": 0,
            "pages": 0,
            "emails": 0,
            "verified": 0,
            "personal_emails_skipped": 0,
            "foreign_emails_skipped": 0,
            "whatsapp": 0,
        }

        def read_site(r: dict[str, Any]) -> tuple[dict[str, str], dict[str, str], dict[str, int], list[Any]]:
            """Read one company's own site (runs in a worker thread; touches only its own row)."""
            emails: dict[str, str] = {}
            whatsapp: dict[str, str] = {}
            local = dict.fromkeys(stats, 0)
            logs: list[dict[str, Any]] = []
            if fetcher is not None and r.get("website"):
                local["sites"] += 1
                queue, seen, fetched = [r["website"]], set(), 0
                while queue and fetched < max_pages:
                    url = queue.pop(0)
                    if url in seen:
                        continue
                    seen.add(url)
                    try:
                        page = fetcher.fetch(url)
                    except RobotsDisallowed:
                        logs.append({"capability": "web_fetch", "action": "robots_disallowed", "url": url})
                        continue
                    except Exception as exc:  # noqa: BLE001 - one bad page never fails the run
                        logs.append(
                            {
                                "capability": "web_fetch",
                                "action": "error",
                                "url": url,
                                "error": f"{type(exc).__name__}: {exc}"[:200],
                            }
                        )
                        continue
                    fetched += 1
                    local["pages"] += 1
                    logs.append(
                        {"capability": "web_fetch", "action": "fetch", "url": url, "status": page.status}
                    )
                    if page.status >= 400:
                        continue
                    if fetched == 1:
                        found: list[tuple[int, str]] = []
                        for link in extract_links(page):
                            low = f"{link.url} {link.text}".casefold()
                            path = link.url.split("?", 1)[0].split("#", 1)[0].casefold()
                            if (
                                link.internal
                                and any(w in low for w in CONTACT_LINK_WORDS)
                                and link.url not in seen
                                and not path.endswith(SKIP_LINK_SUFFIXES)
                            ):
                                found.append((contact_link_rank(low), link.url))
                        # contact pages first, so the small page budget is spent where the numbers are
                        queue.extend(url for _, url in sorted(found, key=lambda x: x[0]))
                    c = extract_contacts(page, default_region=region)
                    src = page.final_url or url
                    if not any(s["url"] == src for s in r["sources"] if s["kind"] == "website"):
                        r["sources"].append(
                            {"kind": "website", "url": src, "retrieved_at": page.fetched_at.isoformat()}
                        )
                    for e in c.emails:
                        if is_role_address(e):
                            norm = normalize_email(e)
                            if norm.rsplit("@", 1)[-1].casefold().endswith(BUILDER_DOMAINS):
                                local["foreign_emails_skipped"] += 1  # a site builder's address, not theirs
                                continue
                            emails.setdefault(norm, src)
                        else:
                            local["personal_emails_skipped"] += 1  # MM-040: people belong to Agents 3 and 7
                    for p in c.phones:
                        e164 = normalize_phone(p, region)
                        if not e164:
                            continue
                        hit = next((x for x in r["phones"] if x["e164"] == e164), None)
                        if hit is None:
                            r["phones"].append(
                                {
                                    "e164": e164,
                                    "type": phone_type(e164),
                                    "publicly_listed": True,
                                    "seen_at_url": src,
                                    "confirmed_on_site": True,
                                }
                            )
                        else:
                            hit["confirmed_on_site"] = True
                    for w in c.whatsapp:
                        whatsapp.setdefault(w.number, w.source_url)
            return emails, whatsapp, local, logs

        # Sites are read side by side (owner, 13 Nov 2026: a 12-company demo must not take an hour).
        # Pacing is per site (MM-039, enforced by the fetcher), so reading different sites at once keeps
        # every site's own gap. Email verification stays in this thread: it writes metering rows to the
        # job's DB session.
        workers = min(ENRICH_SITES_AT_ONCE, max(1, len(rows)))
        if workers > 1:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                read = list(pool.map(read_site, rows))
        else:
            read = [read_site(r) for r in rows]
        for r, (emails, whatsapp, local, logs) in zip(rows, read, strict=True):
            for k, v in local.items():
                stats[k] += v
            self.run_log.extend(logs)
            contacts: list[dict[str, Any]] = [
                {
                    "channel": "phone",
                    "value": p["e164"],
                    "source": p["seen_at_url"],
                    "verification": "unverified",
                    "publicly_listed": True,
                }
                for p in r["phones"]
            ]
            for num, src in whatsapp.items():
                stats["whatsapp"] += 1
                contacts.append(
                    {
                        "channel": "whatsapp",
                        "value": num,
                        "source": src,
                        "verification": "unverified",
                        "publicly_listed": True,
                    }
                )
            for e, src in emails.items():
                stats["emails"] += 1
                entry: dict[str, Any] = {
                    "channel": "email",
                    "value": e,
                    "source": src,
                    "verification": "unverified",
                    "publicly_listed": True,
                    "is_role": True,
                    "domain_match": email_domain_match(e, r.get("website_domain")),
                }
                if verifier is not None:
                    try:
                        v = verifier.verify(e)
                    except Exception as exc:  # noqa: BLE001
                        self.run_log.append(
                            {"capability": "email_verifier", "action": "error", "error": str(exc)[:200]}
                        )
                    else:
                        entry.update(
                            {
                                "verification": contact_verification(e, v.status, is_company_contact=True),
                                "verifier": v.provider,
                                "verifier_status": v.status,
                                "verified_at": v.checked_at.isoformat(),
                            }
                        )
                        self.run_log.append(
                            {
                                "capability": "email_verifier",
                                "action": "verify",
                                "email_domain": e.split("@")[-1],
                            }
                        )
                stats["verified"] += entry["verification"] == "verified"
                contacts.append(entry)
            r["contacts"] = contacts
        self.log(
            f"read {stats['pages']} pages on {stats['sites']} sites; {stats['emails']} role emails, "
            f"{stats['verified']} verified",
            rules=["MM-019", "MM-028", "MM-039", "MM-040"],
            reasoning="read-only fetch of the company's own site (home, contact, about, branches); role "
            "addresses only "
            "for the company-level contact (owner decision A5); personal emails are not stored",
        )
        return stats

    # ------------------------------------------------------------------ F. coverage

    def estimate_check(self, chosen: Mapping[str, Any], mapped: int) -> dict[str, Any]:
        """The model's company-count guess against what the sweep actually found. The guess only ranks
        industries (MM-009); this shows how far off it was so a bad estimate is visible, not silent."""
        est = (chosen.get("estimate") or {}).get("companies")
        check: dict[str, Any] = {"industry": chosen.get("id"), "estimated": est, "mapped": mapped}
        if not est or est <= 0:
            check["verdict"] = "no_estimate"
            return check
        ratio = round(mapped / float(est), 2)
        check["ratio"] = ratio
        if ratio < 0.5:
            check["verdict"] = "mapped_far_below_estimate"
            check["note"] = "either the estimate was too high or the source is missing companies"
            self.flags.append("estimate_far_from_mapped")
        elif ratio > 2:
            check["verdict"] = "mapped_far_above_estimate"
            check["note"] = "the estimate was too low, so this industry's rank may be understated"
            self.flags.append("estimate_far_from_mapped")
        else:
            check["verdict"] = "within_range"
        self.log(
            f"estimate check: {mapped} mapped vs about {est} estimated ({check['verdict']})",
            rules=["MM-009", "MM-033"],
        )
        return check

    @staticmethod
    def completeness(companies: list[dict[str, Any]]) -> dict[str, Any]:
        """How complete the mapped rows are (not how much of the market they cover)."""
        n = len(companies)
        by_emirate: dict[str, int] = {}
        for c in companies:
            key = str(c.get("emirate") or "unknown")
            by_emirate[key] = by_emirate.get(key, 0) + 1

        def share(count: int) -> float:
            return round(count / n, 3) if n else 0.0

        return {
            "companies": n,
            "with_website_share": share(sum(1 for c in companies if c.get("website"))),
            "with_phone_share": share(sum(1 for c in companies if c.get("phones"))),
            "by_emirate": by_emirate,
        }

    def coverage_counts(self, inp: Mapping[str, Any]) -> dict[str, Any]:
        sample, matched = int(inp["sample_size"]), int(inp["matched"])
        cov = coverage_from_counts(
            matched,
            sample,
            level=float(_need(self.ctx, "coverage.ci_level")),
            target=float(_need(self.ctx, "coverage.target")),
            min_sample=int(_need(self.ctx, "coverage.min_sample")),
        )
        src = dict(inp.get("second_source") or {})
        unmatched = [dict(u) for u in inp.get("unmatched") or []]
        cov.update(
            {
                "list_size": inp.get("list_size"),
                "sample_source": src.get("name"),
                "independent": not bool(src.get("derived_from_google")),
                "independence_note": (
                    f"{src.get('name')} ({src.get('kind')}) is built by a different process than Google "
                    "Places"
                    if not src.get("derived_from_google")
                    else "the second source is derived from Google; coverage would be overstated (MM-034)"
                ),
                "unmatched": unmatched,
                "every_unmatched_has_status": all(u.get("status") for u in unmatched),
            }
        )
        if src.get("derived_from_google"):
            self.flags.append("second_source_not_independent")
        cov["next_action"] = "none" if cov["target_met"] else "add_queries_and_resample"
        self.log(
            f"coverage {cov['point']:.1%} (Wilson {cov['ci95'][0]:.1%} to {cov['ci95'][1]:.1%}), n={sample}",
            rules=["MM-033", "MM-034", "MM-036", "MM-037"],
        )
        return cov

    def coverage_sample(self, sample: Mapping[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
        """Match a second-source sample against the mapped rows (MM-033), with the MM-022 to MM-025 keys."""
        src = dict(sample.get("source") or {})
        items = [dict(x) for x in sample.get("items") or []]
        if not items:
            return {"status": "not_measured", "reason": "empty sample"}
        if src.get("derived_from_google"):
            self.flags.append("second_source_not_independent")
            return {"status": "not_measured", "reason": "the second source is derived from Google (MM-034)"}
        doms = {r.get("website_domain"): r for r in rows if r.get("website_domain")}
        phones = {p["e164"]: r for r in rows for p in r["phones"]}
        from paralax.agents.market_mapper.names import core_tokens, name_tokens

        matched, unmatched = 0, []
        for it in items:
            hit = None
            dom = normalize_domain(it.get("website")) if it.get("website") else ""
            ph = normalize_phone(it.get("phone"), self.cfg.default_region) if it.get("phone") else None
            if dom and dom in doms:
                hit = doms[dom]
            elif ph and ph in phones:
                hit = phones[ph]
            else:
                core = core_tokens(name_tokens(it.get("name"), self.cfg.rules), ())
                for r in rows:
                    if it.get("emirate") and r["emirate"] and basic(it["emirate"]) != basic(r["emirate"]):
                        continue
                    rc = core_tokens(name_tokens(r["name"], self.cfg.rules), ())
                    if similarity(core, rc) >= self.cfg.auto_merge_threshold:
                        hit = r
                        break
            if hit is not None:
                matched += 1
            else:
                unmatched.append({"name": it.get("name"), "status": "needs_review"})
        cov = coverage_from_counts(
            matched,
            len(items),
            level=float(_need(self.ctx, "coverage.ci_level")),
            target=float(_need(self.ctx, "coverage.target")),
            min_sample=int(_need(self.ctx, "coverage.min_sample")),
        )
        cov.update(
            {
                "status": "measured",
                "sample_source": src.get("name"),
                "independence_note": src.get("independence_note") or "",
                "unmatched": unmatched,
                "next_action": "none" if cov["target_met"] else "add_queries_and_resample",
            }
        )
        if unmatched:
            self.human_tasks.append(
                {
                    "kind": "manual_review",
                    "reason": f"Coverage: check {len(unmatched)} unmatched sample companies (MM-036): truly "
                    "missing or a matching error?",
                }
            )
        self.log(f"coverage {cov['point']:.1%} on a sample of {len(items)}", rules=["MM-033", "MM-036"])
        return cov

    # ------------------------------------------------------------------ G. pricing of a planned run (inline)

    def cost_runs(self, inp: Mapping[str, Any]) -> dict[str, Any]:
        pricing = dict(_need(self.ctx, "places.pricing"))
        discovery_key = SKU_TO_PRICING_KEY["ids_only"]
        detail_key = SKU_TO_PRICING_KEY["enterprise"]
        free_left = float(
            inp.get("free_enterprise_text_search_remaining", free_allowance(pricing, detail_key))
        )
        threshold = float(_need(self.ctx, SPEND_KEY))
        budget = inp.get("brief_budget_usd")
        out: dict[str, Any] = {}
        for run in inp.get("runs") or []:
            disc = projected_cost_usd(
                int(run.get("discovery_requests") or 0),
                pricing=pricing,
                key=discovery_key,
                free_remaining=free_allowance(pricing, discovery_key),
            )
            cost = projected_cost_usd(
                int(run.get("leaf_detail_requests") or 0),
                pricing=pricing,
                key=detail_key,
                free_remaining=free_left,
            )
            needs = cost > threshold or (budget is not None and cost > float(budget))
            out[str(run.get("id"))] = {
                "discovery_mask": _need(self.ctx, "places.field_masks.discovery"),
                "discovery_cost_usd": disc,
                "detail_sku": detail_key,
                "projected_cost_usd": cost,
                "proposal_required": needs,
                "action_before_approval": "none" if needs else "run",
            }
            if needs:
                self.proposals.append(
                    ProposedDecision(
                        default_key=SPEND_KEY,
                        proposed_value=cost,
                        scope_type="campaign",
                        reasoning=f"run {run.get('id')}: {run.get('leaf_detail_requests')} detail requests "
                        f"exceed the {int(free_left)} free; projected US${cost}",
                        cost_estimate=f"US${cost}",
                        options_considered=["approve", "fewer languages", "fewer sub-queries"],
                        confidence=0.8,
                    )
                )
        self.log(f"priced {len(out)} planned run(s)", rules=["MM-017", "MM-018", "MM-038"])
        return out

    def field_masks(self) -> dict[str, Any]:
        return {
            "discovery": _need(self.ctx, "places.field_masks.discovery"),
            "details": _need(self.ctx, "places.field_masks.details"),
            "forbidden": list(_need(self.ctx, "places.field_masks.forbidden")),
        }


def _iso_goal(goal: Any) -> dict[str, Any]:
    g = dict(goal or {})
    return {k: _iso(v) for k, v in g.items()}


def _brief_out(brief: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": brief.get("id"),
        "direction": brief.get("direction"),
        "offer": brief.get("offer"),
        "geography": brief.get("geography"),
        "goal": _iso_goal(brief.get("goal")),
    }


def _today(inp: Mapping[str, Any], ctx: AgentContext) -> date:
    t = inp.get("today")
    if isinstance(t, datetime):
        return t.date()
    if isinstance(t, date):
        return t
    if isinstance(t, str) and t.strip():
        return date.fromisoformat(t.strip())
    return ctx.clock.now().date()


# ----------------------------------------------------------------------------------------- the agent


@register_agent(AGENT)
class MarketMapper:
    name = AGENT
    version = "1.0"

    def run(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
        if inp.get("campaign_id"):
            return self._run_campaign(ctx, inp)
        return self._run_inline(ctx, inp)

    # ------------------------------------------------------------------ the live path

    def _run_campaign(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
        from paralax.db.models import Brief, Campaign

        if ctx.session is None:
            raise Permanent("market_mapper: a campaign run needs a database session")
        r = _Run(ctx)
        campaign_id = str(inp["campaign_id"])
        campaign = ctx.session.get(Campaign, campaign_id)
        if campaign is None:
            raise Permanent(f"market_mapper: unknown campaign {campaign_id}")
        if not campaign.approved_brief_id:
            raise Permanent(f"market_mapper: campaign {campaign_id} has no approved brief")
        brief_row = ctx.session.get(Brief, campaign.approved_brief_id)
        if brief_row is None:
            raise Permanent(f"market_mapper: approved brief {campaign.approved_brief_id} not found")
        brief = brief_from_model(brief_row)
        out: dict[str, Any] = {"mode": "campaign", "campaign_id": campaign_id, "brief": _brief_out(brief)}
        out["brief"].update(r.validate(brief, ctx.clock.now().date()))
        if not out["brief"]["accepted"]:
            r.human_tasks.append(
                {
                    "kind": "manual_review",
                    "campaign_id": campaign_id,
                    "reason": "Direction Brief returned by the Market Mapper: "
                    + " | ".join(out["brief"]["reasons"]),
                }
            )
            out.update({"decision": "return_brief", "industries": [], "companies": [], "rejected": []})
            return r.result(out)

        # B. industries
        if inp.get("industry"):
            ind = dict(inp["industry"])
            ind["id"] = _slug(ind.get("id") or ind.get("name") or "")
            ind.setdefault("name", ind["id"])
            ind.setdefault("reason", "")
            inds = {
                "problem_restatement": "",
                "industries": [{**ind, "rank": 1, "status": "mapped"}],
                "chosen_first": ind["id"],
                "flags": [],
            }
            r.log(f"map approved industry {ind['id']}", rules=["MM-009", "MM-011"])
        else:
            inds = r.industries(brief)
            r.propose_adjacent(inds, campaign_id=campaign_id)
        out.update({k: inds[k] for k in ("problem_restatement", "industries", "chosen_first")})
        for x in out["industries"]:
            x.setdefault("status", "mapped" if x["id"] == inds["chosen_first"] else "proposed")
        chosen = next((x for x in out["industries"] if x["id"] == inds["chosen_first"]), None)
        if chosen is None:
            out.update({"decision": "no_industry", "companies": [], "rejected": []})
            return r.result(out)
        type_map = ctx.defaults.get("places.type_map") or {}
        override = None
        query_cause = trail.setting(f"places.type_map.{chosen['id']}", None)
        if chosen["id"] not in type_map:
            prior = ctx.prior_decision(
                f"places.type_map.{chosen['id']}", scope_ref={"campaign_id": campaign_id}
            )
            if prior is not None and prior.status == "approved" and isinstance(prior.proposed_value, Mapping):
                override = prior.proposed_value
                query_cause = trail.decision(prior.id, "approved")
            else:
                r.propose_query_map(chosen, campaign_id=campaign_id)
                out.update({"decision": "waiting_for_approval", "companies": [], "rejected": []})
                return r.result(out)

        # C. geography, queries, pricing, sweep
        all_emirates = [str(x) for x in _need(ctx, "geography.uae_emirates")]
        wanted = emirates_in(brief.get("geography"), all_emirates=all_emirates)
        boxes, box_source = emirate_bboxes(ctx.defaults)
        areas = {e: boxes[e] for e in wanted if e in boxes}
        if not areas:
            r.proposals.append(
                ProposedDecision(
                    default_key="geography.tiling_area",
                    proposed_value=brief.get("geography"),
                    scope_type="campaign",
                    scope_ref={"campaign_id": campaign_id},
                    reasoning="The brief's geography names no UAE emirate; tiling another area needs "
                    "approval.",
                    confidence=0.5,
                )
            )
            out.update({"decision": "blocked_geography", "companies": [], "rejected": []})
            return r.result(out)
        r.log(
            f"tile {', '.join(areas)} ({box_source} bounding boxes)", rules=["MM-014"], options=all_emirates
        )
        places = ctx.adapters["places"]
        queries = r.queries(chosen["id"], override)
        budget, cost = r.plan_budget(
            places,
            areas,
            len(queries),
            campaign_id=campaign_id,
            budget_usd=(brief.get("limits") or {}).get("budget"),
        )
        out.update({"queries": queries, "cost": cost, "field_masks": r.field_masks()})
        if budget is None:
            out.update(
                {
                    "decision": "waiting_for_approval" if r.wait else "spend_rejected",
                    "companies": [],
                    "rejected": [],
                }
            )
            return r.result(out)
        # C2. listing platforms first (MM-041): many companies in one place, cheaply; then the map sweep
        from paralax.services.campaign_options import LISTING_SCRAPING_KEY, listing_scraping

        t = ctx.trail
        with t.because(trail.rule("MM-041"), trail.option(LISTING_SCRAPING_KEY, listing_scraping(campaign))):
            platform_hits, out["platforms"] = r.run_platforms(
                campaign, chosen, wanted, campaign_id=campaign_id
            )
        with t.because(trail.rule("MM-012"), trail.rule("MM-014"), query_cause):
            hits, tiling = r.sweep(places, queries, areas, budget)
        out["tiling"] = tiling
        indexed, source_observations, source_warnings = [], {}, []
        if campaign.project_id:
            from paralax.services.company_discovery import discover_company_candidates

            indexed, source_observations, source_warnings = discover_company_candidates(
                ctx, campaign, query=str(chosen.get("name") or chosen["id"]),
                industry=chosen["id"], cfg=r.cfg,
            )
        listings = [
            listing_from_platform(r.cfg, li, query=spec["query"], industry_id=chosen["id"], area=loc)
            for li, spec, loc in platform_hits
        ] + indexed + [listing_from_place(r.cfg, p, query=q["text"], language=q["language"]) for p, q in hits]

        # D/E. dedupe and rows
        limits = brief.get("limits") or {}
        res = r.rows(
            listings,
            allowed_emirates=wanted,
            do_not_target=list(limits.get("do_not_target") or []),
            mapped_industry=chosen["id"],
            segments=None,
        )
        out.update(res)
        for company_row in out.get("companies", []):
            source = source_observations.get(company_row.get("website_domain"))
            if source:
                company_row["sources"].append(source)
        if source_warnings:
            out["company_source_warnings"] = source_warnings
        summary = r.source_summary(
            out["companies"],
            map_name=MAP_SOURCE_NAMES.get(str(getattr(places, "name", "")), "the map"),
            industry=str(chosen.get("name") or chosen["id"]).lower(),
            platforms=out["platforms"],
        )
        out["estimate_check"] = r.estimate_check(chosen, len(out["companies"]))
        # Waves (owner, 13 Nov 2026): companies already in this campaign are never mapped again, so a later
        # wave takes the NEXT companies. The owner's cap is the wave size (website first, before any site is
        # read); the total stops the waves. Nothing over the cap is rejected: it waits for a later wave.
        from sqlalchemy import select

        from paralax.agents.market_mapper.persist import _CompanyIndex
        from paralax.db.models import CampaignCompany, Company
        from paralax.services.campaign_options import map_cap, map_total

        in_campaign = list(
            ctx.session.scalars(
                select(Company)
                .join(CampaignCompany, CampaignCompany.company_id == Company.id)
                .where(CampaignCompany.campaign_id == campaign_id)
            )
        )
        if in_campaign:
            index = _CompanyIndex(ctx.session, in_campaign)
            before = len(out["companies"])
            out["companies"] = [row for row in out["companies"] if index.find(row) is None]
            out["already_in_campaign"] = before - len(out["companies"])
        cap, total = map_cap(campaign), map_total(campaign)
        limit = cap
        if total is not None:
            room = max(0, total - len(in_campaign))
            limit = room if limit is None else min(limit, room)
        if limit is not None and len(out["companies"]) > limit:
            found = len(out["companies"])
            ordered = sorted(out["companies"], key=lambda row: not row.get("website"))  # stable
            out["companies"] = ordered[:limit]
            out["not_mapped_over_cap"] = found - limit
            r.log(
                f"company cap: mapped {limit} of {found} new companies found (owner's wave size / total)",
                rules=["MM-012"],
                reasoning="companies with their own website first, so contacts can be read from it",
            )
        if out.get("not_mapped_over_cap"):
            summary["message"] += f" Mapping {len(out['companies'])} of them in this wave."
        out["sources_summary"] = summary
        if out["platforms"].get("status") != "none_configured":
            out["owner_update"] = summary["message"]  # posted to the owner's chat by persist (MM-044)
        out["wave"] = {
            "already_in_campaign": len(in_campaign),
            "new": len(out["companies"]),
            "exhausted": not out["companies"],
        }
        for rj in out["rejected"]:
            name = str(rj.get("name") or "a listing")
            rule_id = REJECT_RULES.get(str(rj.get("reason") or ""), "MM-010")
            t.skip(
                name, trail.rule(rule_id), detail=str(rj.get("reason") or "").replace("_", " "), label=name
            )
        with t.because(trail.rule("MM-041"), trail.rule("MM-029")):
            out["enrichment"] = r.enrich(out["companies"])
        kind_words = str(chosen.get("name") or chosen["id"]).lower()
        for row in out["companies"]:
            if row.get("ref"):
                t.output(
                    "company",
                    f"ref:{row['ref']}",
                    intent=f"list every {kind_words} in the brief's area",
                    based_on=[trail.rule("MM-028"), query_cause],
                )
        if inp.get("coverage_sample"):
            out["coverage"] = r.coverage_sample(inp["coverage_sample"], out["companies"])
        else:
            out["coverage"] = {
                "status": "not_measured",
                "reason": "no independent second-source sample supplied (MM-033, MM-034)",
                "saturated_tiles_at_min_size": sum(len(t["saturated_at_min_size"]) for t in tiling),
                "completeness": r.completeness(out["companies"]),
                "how_to_measure": "supply ~30 companies from a source built independently of this list "
                "(e.g. dealers you know); the share found is the coverage",
            }
            r.flags.append("coverage_not_measured")
        out["decision"] = "mapped"
        out["stats"] = {
            "listings": len(listings),
            "platform_listings": len(platform_hits),
            "companies": len(out["companies"]),
            "rejected": len(out["rejected"]),
            "requests": sum(t["requests"] for t in tiling),
        }
        return r.result(out)

    # ------------------------------------------------------------------ the inline (test-set) path

    def _run_inline(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
        r = _Run(ctx)
        out: dict[str, Any] = {"mode": "inline", "field_masks": r.field_masks()}
        brief = inp.get("brief")
        if isinstance(brief, Mapping):
            out["brief"] = {**_brief_out(brief), **r.validate(brief, _today(inp, ctx))}
            if not out["brief"]["accepted"]:
                out.update({"decision": "return_brief", "industries": [], "companies": [], "rejected": []})
                return r.result(out)
            if "places" not in inp:
                inds = r.industries(brief)
                r.propose_adjacent(inds, campaign_id=None)
                out.update(
                    {
                        k: inds[k]
                        for k in ("problem_restatement", "industries", "chosen_first", "suggestion_note")
                    }
                )
                out["decision"] = "industries_proposed"

        if isinstance(inp.get("places"), list):
            all_emirates = [str(x) for x in _need(ctx, "geography.uae_emirates")]
            geo = (brief or {}).get("geography") if isinstance(brief, Mapping) else None
            allowed = emirates_in(geo, all_emirates=all_emirates) if geo else all_emirates
            dnt = (
                list(((brief or {}).get("limits") or {}).get("do_not_target") or [])
                if isinstance(brief, Mapping)
                else []
            )
            listings = [listing_from_fixture(r.cfg, p) for p in inp["places"] if isinstance(p, Mapping)]
            res = r.rows(
                listings,
                allowed_emirates=allowed,
                do_not_target=dnt,
                mapped_industry=None,
                segments=[str(s) for s in inp.get("segments_requested") or []] or None,
            )
            out.update(res)
            out["decision"] = "mapped"

        if isinstance(inp.get("tiles"), list):
            tcfg = TilingConfig.from_defaults(ctx.defaults)
            tiles = {}
            for t in inp["tiles"]:
                pages = [int(x) for x in t.get("results_per_page") or []]
                full = len(pages) >= tcfg.max_pages and bool(t.get("last_next_page_token"))
                tiles[str(t["id"])] = {
                    "results": sum(pages),
                    "pages": len(pages),
                    **classify_tile(sum(pages), float(t["side_m"]), tcfg, last_page_full_with_token=full),
                }
            out["tiles"] = tiles
            out["query"] = dict(inp.get("query") or {})
            out["max_pages_per_query"] = tcfg.max_pages
            out["location_param_for_categorical"] = _need(ctx, "places.tiling.categorical_queries_use")
            out["location_param_for_keyword"] = _need(ctx, "places.tiling.keyword_queries_use")
            out["location_shape"] = _need(ctx, "places.tiling.shape")
            r.log(f"classified {len(tiles)} tiles", rules=["MM-013", "MM-014"])

        if "sample_size" in inp and "matched" in inp:
            out["coverage"] = r.coverage_counts(inp)
            out["next_action"] = out["coverage"]["next_action"]

        if {"n1_our_list", "n2_second_list", "m_overlap"} <= set(inp):
            est = size_estimates(
                int(inp["n1_our_list"]),
                int(inp["n2_second_list"]),
                int(inp["m_overlap"]),
                level=float(_need(ctx, "coverage.ci_level")),
                min_overlap=int(_need(ctx, "coverage.min_overlap_for_estimate")),
            )
            out["size_estimates"] = est
            r.log("market size estimated (Chapman, Chao check)", rules=["MM-035"])

        if isinstance(inp.get("runs"), list):
            out["cost"] = r.cost_runs(inp)

        if isinstance(inp.get("coverage_sample"), Mapping) and out.get("companies") is not None:
            out["coverage"] = r.coverage_sample(inp["coverage_sample"], out["companies"])
        out.setdefault("decision", "done")
        return r.result(out)
