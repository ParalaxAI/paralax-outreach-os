"""Agent 2: Qualifier. Scores each mapped company on size, hard intent and soft intent (0-3, evidence or
zero),
then maps the scores to a priority (P1 = big + hard; P2 = big + soft or small + hard; P3 = the rest).

Input shapes:
- ``{"campaign_company_id": ..., "job_post_urls"?: [...], "signals"?: [...], "offer_type"?, "problem"?}``: the
  live path. Reads the company row the Market Mapper wrote, collects signals from the pluggable sources
  (``signals.py``: the mapped row, the company's own site and careers page, supplied job-post URLs; job boards
  are not available yet), lets the LLM extract and judge, and scores deterministically.
- inline (the test-set shape): ``campaign`` + ``company`` + ``signals``, or ``companies:
[{company, signals}]``
  for a batch, or ``type: calibration`` for the KPI.

The LLM does judgement only: reading pages into dated, excerpted signals (size statements, job posts), judging
whether an observation shows the problem or the model's dependence on it, and classifying the offer when the
campaign does not say. Everything else (duty matching, freshness, complaint keywords, thresholds, priority,
ranking) is deterministic code over ``defaults.yaml``.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from paralax.agents import conditions
from paralax.agents.base import AgentContext, AgentResult, LoggedDecision, ProposedDecision
from paralax.agents.qualifier import checks as _checks  # noqa: F401  (registers the hard checks)
from paralax.agents.qualifier import fit as fit_mod
from paralax.agents.qualifier.calibration import evaluate
from paralax.agents.qualifier.scoring import Campaign, ScoringConfig, as_date, rank, score_company
from paralax.agents.qualifier.signals import SourceEnv, signal_sources
from paralax.agents.registry import register_agent
from paralax.llm.errors import LLMUnavailable
from paralax.orchestrator.errors import Permanent
from paralax.services import trail

AGENT = "qualifier"
MAX_PAGE_CHARS = 6000  # prompt-size guard per page (technical, not a scoring tunable)
METHODS = {
    "job_post": "job_posts",
    "new_hire": "news",
    "tender": "tenders",
    "review": "google_reviews",
    "review_count": "places",
    "website_observation": "website_check",
    "listings_count": "marketplace",
    "competitor_tool": "website_check",
    "expansion": "news",
    "funding": "news",
}
SCORE_KEYS = ("size", "hard_intent", "soft_intent")
SOURCE_READ = conditions.register(
    "ql.source", "the Qualifier gathers its size and intent evidence from the {source}"
)


# ----------------------------------------------------------------------------------------- LLM schemas


class SignalJudgement(BaseModel):
    id: str
    problem_visible: bool = Field(False, description="the item shows the campaign's problem in public")
    model_dependence: bool = Field(
        False, description="how they sell/operate depends on what the problem hurts"
    )
    problem_not_visible: bool = Field(False, description="the item shows the problem is already solved")
    how_judged: str = Field("", description="<= 30 words, cite the id and the rule")


class Judgements(BaseModel):
    items: list[SignalJudgement]


class OfferClass(BaseModel):
    offer_type: str
    problem: str
    how_judged: str = ""


class ExtractedSize(BaseModel):
    signal_type: Literal[
        "branch_count",
        "store_count",
        "listings_count",
        "agents_listed",
        "active_listings",
        "practitioners_listed",
        "headcount",
        "fleet_listed",
        "room_count",
        "project_count",
    ]
    value: float
    excerpt: str = Field(description="the exact words from the page that state the number")
    source_url: str


class ExtractedJob(BaseModel):
    title: str
    excerpt: str = Field(description="the duties, in the page's own words (<= 30 words)")
    published_at: str | None = Field(None, description="YYYY-MM-DD if the page dates the post")
    language: str = "en"
    employer: str = ""
    source_url: str


class ExtractedObservation(BaseModel):
    excerpt: str = Field(
        description="the exact words from the page about how enquiries/bookings/stock are handled"
    )
    source_url: str


class SiteExtraction(BaseModel):
    size_signals: list[ExtractedSize] = Field(default_factory=list)
    job_posts: list[ExtractedJob] = Field(default_factory=list)
    observations: list[ExtractedObservation] = Field(default_factory=list)
    # The AI's own one-line reason, shown quoted in the agent trail (owner, 29 Nov 2026).
    why: str = Field(
        default="", description="one short sentence: what on these pages matters most for size or intent"
    )


# ----------------------------------------------------------------------------------------- helpers


def _flat(text: str) -> str:
    return " ".join((text or "").casefold().split())


def _dt(v: Any, fallback: datetime) -> datetime:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=UTC)
    if isinstance(v, str) and v.strip():
        try:
            d = datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
            return d if d.tzinfo else d.replace(tzinfo=UTC)
        except ValueError:
            pass
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day, tzinfo=UTC)
    return fallback


def _jsonable(v: Any) -> Any:
    if isinstance(v, date | datetime):
        return v.isoformat()
    if isinstance(v, Mapping):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [_jsonable(x) for x in v]
    return v


def defaults_sha256(ctx: AgentContext) -> str:
    blob = json.dumps(
        {"base": ctx.defaults.base, "policies": ctx.defaults.policies}, sort_keys=True, default=str
    )
    return hashlib.sha256(blob.encode()).hexdigest()


class _Run:
    def __init__(self, ctx: AgentContext) -> None:
        self.ctx = ctx
        self.cfg = ScoringConfig.from_defaults(ctx.defaults)
        self.now = ctx.clock.now()
        self.logged: list[LoggedDecision] = []
        self.proposals: list[ProposedDecision] = []
        self.run_log: list[dict[str, Any]] = []
        self.findings: list[dict[str, Any]] = []
        self.wait = False
        kb = ctx.knowledge
        self.version = {
            "playbook": (kb.version.lstrip("v") if kb else str(ctx.defaults.get("playbook_version"))),
            "defaults_sha256": defaults_sha256(ctx),
        }

    def log(
        self,
        choice: str,
        *,
        rules: list[str],
        reasoning: str = "",
        company_id: str | None = None,
        options: list[Any] | None = None,
        confidence: float = 1.0,
    ) -> None:
        self.logged.append(
            LoggedDecision(
                choice=choice[:2000],
                options_considered=list(options or []),
                reasoning=reasoning,
                confidence=confidence,
                company_id=company_id,
                rule_ids=rules,
            )
        )

    def result(self, output: dict[str, Any]) -> AgentResult:
        output["run_log"] = self.run_log
        output.setdefault("version", self.version)
        return AgentResult(
            output=_jsonable(output),
            findings=self.findings,
            logged_decisions=self.logged,
            proposed_decisions=self.proposals,
            wait_for_decisions=self.wait,
        )

    # ------------------------------------------------------------------ LLM steps

    def _system(self, task: str) -> str:
        kb = self.ctx.knowledge
        return (
            "You are Agent 2, the Qualifier of Paralax Outreach OS (B2B outreach in the UAE).\n"
            + (kb.prompt_context() if kb else "")
            + f"\nTask: {task}\nEvidence or zero (QL-004): use only what the given text shows; never guess. "
            "Judge evidence, not reputation (QL-029). Never assess budget, authority, champion or the buying "
            "process before contact (QL-037)."
        )

    def judge(self, signals: list[dict[str, Any]], campaign: Campaign) -> dict[str, dict[str, Any]]:
        items = [
            s
            for s in signals
            if s.get("signal_type") in ("website_observation", "judged")
            and (s.get("source_url") or s.get("evidence_ids"))
        ]
        if not items:
            return {}
        example = (self.ctx.defaults.get("soft_intent.model_dependence_examples") or {}).get(
            campaign.industry, ""
        )
        user = (
            f"Campaign problem: {campaign.problem}. Offer type: {campaign.offer_type}. Industry: "
            f"{campaign.industry}.\n"
            f"Model-dependence example for this industry: {example}\n"
            "For each item, set problem_visible (the problem shows publicly, e.g. an unanswered channel "
            "or no booking path), model_dependence (how they sell or operate depends on what the problem "
            "hurts), or problem_not_visible (the problem is already solved, e.g. instant chat); give a "
            "how_judged note of at most 30 words citing the id (QL-020, QL-028).\nItems:\n"
            + "\n".join(
                f"- {s['id']} [{s.get('signal_type')}] {s.get('excerpt') or s.get('how_judged') or ''}"
                for s in items
            )
        )
        res = self.ctx.llm.complete_json(
            "qualifier.judge_signals",
            system=self._system("judge observations for soft intent (QL-020)"),
            user=user,
            schema=Judgements,
        )
        known = {str(s["id"]) for s in items}
        out = {j.id: j.model_dump() for j in res.items if j.id in known}
        self.log(f"judged {len(out)} observation(s)", rules=["QL-020", "QL-021", "QL-028"])
        return out

    def classify_offer(self, brief: Mapping[str, Any]) -> OfferClass:
        user = (
            f"Brief direction: {brief.get('direction')}\nOffer: {brief.get('offer')}\n"
            f"Choose offer_type from {self.cfg.offer_types()} and problem from {self.cfg.problems()}. "
            "If none fits, answer 'none'."
        )
        oc = self.ctx.llm.complete_json(
            "qualifier.classify_offer",
            system=self._system("classify the campaign's offer and problem (QL-001)"),
            user=user,
            schema=OfferClass,
        )
        self.log(
            f"offer {oc.offer_type} / problem {oc.problem}",
            rules=["QL-001", "QL-027"],
            reasoning=oc.how_judged,
            confidence=0.8,
        )
        return oc

    def extract(
        self, pages: list[dict[str, Any]], company: Mapping[str, Any], campaign: Campaign
    ) -> list[dict[str, Any]]:
        if not pages:
            return []
        body = "\n\n".join(
            f"=== {p['kind']} page: {p['url']}\n{(p['text'] or '')[:MAX_PAGE_CHARS]}" for p in pages
        )
        user = (
            f"Industry: {campaign.industry}. Offer type: {campaign.offer_type}. Problem: "
            f"{campaign.problem}.\n"
            "From these public pages, list: size statements with a number (branches, stores, listings, "
            "agents, practitioners, headcount, fleet, hotel rooms, completed projects); job posts (title, "
            "the duties in the page's words, the posting date if shown, the employer named on the page); "
            "and sentences describing how enquiries, bookings or stock are handled. Quote the page exactly "
            "in every excerpt; give the page URL as source_url.\n\n" + body
        )
        ext = self.ctx.llm.complete_json(
            "qualifier.extract_signals",
            system=self._system("extract dated, sourced signals from public pages (QL-005, QL-010, QL-015)"),
            user=user,
            schema=SiteExtraction,
        )
        texts = {p["url"]: _flat(p["text"]) for p in pages}
        kinds = {p["url"]: p["kind"] for p in pages}
        own = re.sub(r"^www\.", "", str(company.get("domain") or ""))
        out: list[dict[str, Any]] = []
        dropped = 0

        def grounded(url: str, excerpt: str) -> bool:
            return url in texts and bool(_flat(excerpt)) and _flat(excerpt) in texts[url]

        for i, s in enumerate(ext.size_signals, 1):
            num = re.sub(r"\.0$", "", str(s.value))
            if not grounded(s.source_url, s.excerpt) or num not in s.excerpt.replace(",", ""):
                dropped += 1
                continue
            out.append(
                {
                    "id": f"X{i}",
                    "signal_type": s.signal_type,
                    "value": s.value,
                    "source_url": s.source_url,
                    "observed_at": self.now.isoformat(),
                    "excerpt": s.excerpt,
                    "match_key": _page_match_key(kinds.get(s.source_url), own, company),
                }
            )
        for i, j in enumerate(ext.job_posts, 1):
            if not grounded(j.source_url, j.excerpt):
                dropped += 1
                continue
            own_page = kinds.get(j.source_url) in ("careers", "home", "about")
            out.append(
                {
                    "id": f"J{i}",
                    "signal_type": "job_post",
                    "title": j.title,
                    "excerpt": j.excerpt,
                    "published_at": j.published_at,
                    "language": j.language,
                    "source_url": j.source_url,
                    "observed_at": self.now.isoformat(),
                    "live": own_page and not j.published_at,
                    "match_key": f"own careers page: {own}" if own_page else f"employer: {j.employer}",
                }
            )
        for i, o in enumerate(ext.observations, 1):
            if not grounded(o.source_url, o.excerpt):
                dropped += 1
                continue
            out.append(
                {
                    "id": f"O{i}",
                    "signal_type": "website_observation",
                    "excerpt": o.excerpt,
                    "source_url": o.source_url,
                    "observed_at": self.now.isoformat(),
                    "match_key": _page_match_key(kinds.get(o.source_url), own, company),
                }
            )
        self.log(
            f"extracted {len(out)} signal(s) from {len(pages)} page(s); dropped {dropped} ungrounded",
            rules=["QL-004", "QL-005", "QL-006"],
            reasoning="an excerpt must appear verbatim on the page it cites, and a size number in its "
            "excerpt",
        )
        return out

    # ------------------------------------------------------------------ scoring + findings

    def score(
        self,
        company: Mapping[str, Any],
        signals: list[dict[str, Any]],
        campaign: Campaign,
        today: date,
        *,
        cc_id: str | None = None,
    ) -> dict[str, Any]:
        labels = self.judge(signals, campaign)
        res = score_company(company, signals, campaign, self.cfg, today=today, labels=labels)
        res["version"] = self.version
        res["buying_unit"] = res.get("buying_unit")
        if res.get("excluded"):
            self.log(
                f"excluded: {res['excluded']['reason']}", rules=["QL-003"], company_id=str(company.get("id"))
            )
            return res
        sc = res["scores"]
        self.log(
            f"P{res['priority']}: size {sc['size']['value']}, hard {sc['hard_intent']['value']}, "
            f"soft {sc['soft_intent']['value']}",
            rules=["QL-004", "QL-010", "QL-015", "QL-020", "QL-022", "QL-023"],
            reasoning="; ".join(f"{k}: {sc[k]['how_judged']}" for k in SCORE_KEYS if sc[k]["how_judged"]),
            company_id=str(company.get("id")),
        )
        self._findings(res, company, cc_id=cc_id)
        return res

    def _findings(self, res: Mapping[str, Any], company: Mapping[str, Any], *, cc_id: str | None) -> None:
        uses: dict[str, list[str]] = {}
        for k in SCORE_KEYS:
            for eid in res["scores"][k]["evidence"]:
                uses.setdefault(str(eid), []).append(k)
        for ev in res.get("evidence") or []:
            self._finding(ev, company, cc_id=cc_id, score_keys=uses.get(str(ev["id"]), []))

    def _finding(
        self, ev: Mapping[str, Any], company: Mapping[str, Any], *, cc_id: str | None, score_keys: list[str]
    ) -> None:
        """One evidence item -> one finding row (persist finds it by evidence id + campaign company)."""
        fresh = int(self.ctx.defaults.get("freshness.job_post_fresh_days"))
        eid = str(ev["id"])
        observed = _dt(ev.get("observed_at"), self.now)
        pub = as_date(ev.get("published_at"))
        stale_after = None
        if ev.get("signal_type") == "job_post" and pub is not None:
            stale_after = datetime(pub.year, pub.month, pub.day, tzinfo=UTC) + timedelta(days=fresh)
        value = ev.get("value")
        self.findings.append(
            {
                "company_id": str(company.get("id")),
                "campaign_id": self.ctx.campaign_id,
                "kind": "public_fact",
                "method": METHODS.get(str(ev.get("signal_type")), "website_check"),
                "metric_key": f"qualifier.{ev.get('signal_type')}",
                "value_num": float(value) if isinstance(value, int | float) else None,
                "unit": str(ev.get("signal_type")) if isinstance(value, int | float) else "",
                "text": str(ev.get("excerpt") or ev.get("title") or "")[:2000],
                "observed_at": observed,
                "source_url": str((ev.get("urls") or [ev.get("source_url")])[0] or "")[:1000],
                "captured_by": AGENT,
                "confidence": 1.0,
                "stale_after": stale_after,
                "extra": _jsonable(
                    {
                        "evidence_id": eid,
                        "signal_type": ev.get("signal_type"),
                        "published_at": ev.get("published_at"),
                        "language": ev.get("language"),
                        "match_key": ev.get("match_key"),
                        "urls": ev.get("urls"),
                        "score_keys": score_keys,
                        "campaign_company_id": cc_id,
                        "how_judged": ev.get("how_judged"),
                        "playbook_version": self.version["playbook"],
                    }
                ),
            }
        )

    # ------------------------------------------------------------------ ranking criteria + fit (QL-039)

    def criteria_for(
        self, camp: Any, brief: Any, industry: str
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """(the criteria to judge this company with, a fresh draft for persist to store, or None). The draft
        is one AI call, made only while the campaign has no stored criteria; the owner's words are kept."""
        from paralax.services.ranking_criteria import current, good_target

        stored = current(camp)
        if stored is not None:
            return stored, None
        owner = good_target(brief)
        max_per_kind = int(self.ctx.defaults.get("fit.max_per_kind") or 5)
        draft: fit_mod.DraftCriteria | None = None
        try:
            draft = self.ctx.llm.complete_json(
                "qualifier.draft_criteria",
                system=self._system("draft this campaign's ranking criteria from the brief (QL-039)"),
                user=fit_mod.draft_prompt(
                    {
                        "direction": getattr(brief, "direction", ""),
                        "offer": getattr(brief, "offer", ""),
                        "geography": getattr(brief, "geography", ""),
                    },
                    industry,
                    fit_mod.owner_items(owner),
                    max_per_kind,
                ),
                schema=fit_mod.DraftCriteria,
            )
        except LLMUnavailable as exc:
            self.log(
                "ranking criteria not drafted (AI unavailable): the owner's words only, not stored",
                rules=["QL-039"],
                reasoning=str(exc)[:300],
                confidence=0.5,
            )
        crit = fit_mod.build_criteria(
            owner,
            draft,
            max_per_kind=max_per_kind,
            drafted_at=self.now.isoformat(),
            brief_version=getattr(brief, "version", None),
        )
        if draft is None:
            return (crit if fit_mod.criteria_list(crit) else None), None
        self.log(
            f"drafted ranking criteria: {len(crit['must_haves'])} must-have(s), "
            f"{len(crit['preferences'])} preference(s)",
            rules=["QL-039"],
            reasoning=str(draft.how_judged or "")[:500],
            options=[c["text"] for c in fit_mod.criteria_list(crit)],
            confidence=0.7,
        )
        return crit, crit

    def fit(
        self,
        company: Mapping[str, Any],
        criteria: Mapping[str, Any] | None,
        signals: list[dict[str, Any]],
        pages: list[dict[str, Any]],
        today: date,
        *,
        res: Mapping[str, Any],
        cc_id: str | None,
    ) -> dict[str, Any]:
        """Judge each criterion from evidence (one AI call when there are criteria), then the deterministic
        still-trading check. Writes a finding for every cited evidence item not already stored."""
        crit = fit_mod.criteria_list(criteria)
        judgement: fit_mod.FitJudgement | None = None
        if crit:
            try:
                judgement = self.ctx.llm.complete_json(
                    "qualifier.judge_fit",
                    system=self._system(
                        "judge the campaign's ranking criteria from stored evidence (QL-039)"
                    ),
                    user=fit_mod.fit_prompt(company, crit, signals, pages),
                    schema=fit_mod.FitJudgement,
                )
            except LLMUnavailable as exc:
                self.log(
                    "fit not judged (AI unavailable): every criterion is unknown",
                    rules=["QL-039", "QL-030"],
                    reasoning=str(exc)[:300],
                    company_id=str(company.get("id")),
                    confidence=0.5,
                )
        entries, extra, closed = fit_mod.judge_fit_verdicts(
            crit, judgement, signals, pages, observed_at=self.now.isoformat()
        )
        out = fit_mod.summarize(entries)
        out["still_trading"] = fit_mod.still_trading(
            company,
            signals,
            pages,
            self.run_log,
            today=today,
            max_days=int(self.ctx.defaults.get("fit.trading_activity_max_days") or 365),
            closed=closed,
        )
        # evidence only: every cited item becomes (or already is) a stored finding
        stored = {str(e.get("id")) for e in res.get("evidence") or []}
        pool = {str(s.get("id")): s for s in [*signals, *extra] if s.get("id")}
        cited = [i for e in entries for i in e["evidence_ids"]] + list(out["still_trading"]["evidence_ids"])
        fit_evidence = []
        for i in dict.fromkeys(cited):
            s = pool.get(i)
            if s is None or i in stored or s.get("finding_id"):
                continue
            fit_evidence.append(s)
            self._finding(s, company, cc_id=cc_id, score_keys=["fit"])
        out["evidence"] = [
            {k: s.get(k) for k in ("id", "signal_type", "source_url", "excerpt", "title", "value")}
            for s in fit_evidence
        ]
        st = out["still_trading"]
        self.log(
            f"fit: must-haves {out['must_met']}/{out['must_total']} met"
            + (f", failed: {'; '.join(out['must_fail'])}" if out["must_fail"] else "")
            + f"; preferences {out['preferences_met']}/{out['preferences_total']}; "
            f"still trading: {st['verdict']}",
            rules=["QL-039", "QL-004", "QL-030"],
            reasoning="; ".join(f"{e['text']}: {e['verdict']} ({e['why']})" for e in entries)[:2000],
            company_id=str(company.get("id")),
        )
        return out


def _campaign_from(d: Mapping[str, Any]) -> Campaign:
    return Campaign(
        industry=str(d.get("industry") or ""),
        offer_type=str(d.get("offer_type") or ""),
        problem=str(d.get("problem") or ""),
        do_not_target=tuple(str(x) for x in d.get("do_not_target") or []),
        existing_clients=tuple(str(x) for x in d.get("existing_clients") or []),
    )


def _today(inp: Mapping[str, Any], ctx: AgentContext) -> date:
    return as_date(inp.get("today")) or ctx.clock.now().date()


# ----------------------------------------------------------------------------------------- the agent


@register_agent(AGENT)
class Qualifier:
    name = AGENT
    version = "1.0"

    def run(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
        if inp.get("campaign_company_id"):
            return self._run_campaign(ctx, inp)
        return self._run_inline(ctx, inp)

    # ------------------------------------------------------------------ inline (test set)

    def _run_inline(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
        r = _Run(ctx)
        if inp.get("type") == "calibration":
            rep = evaluate(
                inp.get("p1") or {},
                inp.get("p3") or {},
                ctx.defaults,
                playbook_version=str(inp.get("playbook_version") or r.version["playbook"]),
                signal_lift=list(inp.get("signal_lift") or []),
                handover_reject_rate=inp.get("handover_reject_rate"),
            )
            self._calibration_decisions(r, rep)
            return r.result(rep)
        campaign = _campaign_from(inp.get("campaign") or {})
        today = _today(inp, ctx)
        langs = list(r.cfg.languages)
        if isinstance(inp.get("companies"), list):
            results = []
            for item in inp["companies"]:
                company = dict(item.get("company") or {})
                results.append(r.score(company, list(item.get("signals") or []), campaign, today))
            ordered = rank(results, r.cfg)
            out = {
                "mode": "inline",
                "companies": {str(x["company_id"]): x for x in results},
                "ranked": [str(x["company_id"]) for x in ordered],
                "order_within_p2": [str(x["company_id"]) for x in ordered if x["priority"] == 2],
                "languages_searched": langs,
            }
            r.log(f"ranked {len(ordered)} companies", rules=["QL-024", "QL-025"], options=out["ranked"])
            return r.result(out)
        company = dict(inp.get("company") or {})
        res = r.score(company, list(inp.get("signals") or []), campaign, today)
        if not res.get("excluded"):
            rank([res], r.cfg)
        return r.result({"mode": "inline", **res, "languages_searched": langs})

    @staticmethod
    def _calibration_decisions(r: _Run, rep: Mapping[str, Any]) -> None:
        r.log(
            f"KPI {rep.get('status')}: RR {rep.get('rr')} {rep.get('rr_ci95_katz')}",
            rules=["QL-033", "QL-034"],
        )
        prop = rep.get("proposal")
        if prop:
            r.proposals.append(
                ProposedDecision(
                    default_key=prop["variables_changed"][0],
                    proposed_value=prop["change"],
                    scope_type="global",
                    reasoning=f"recalibration triggered by {prop['reason']} (QL-035); one variable, playbook "
                    f"{prop['current_playbook_version']} -> {prop['new_playbook_version']}",
                    expected_effect="P1 converts at least twice as often as P3 on the next measured batch",
                    confidence=0.6,
                )
            )

    # ------------------------------------------------------------------ the live path

    def _run_campaign(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
        from paralax.db.models import Brief, CampaignCompany, Company, Industry
        from paralax.db.models import Campaign as CampaignRow

        if ctx.session is None:
            raise Permanent("qualifier: a campaign run needs a database session")
        s = ctx.session
        r = _Run(ctx)
        cc = s.get(CampaignCompany, str(inp["campaign_company_id"]))
        if cc is None:
            raise Permanent(f"qualifier: unknown campaign company {inp['campaign_company_id']}")
        company_row = s.get_one(Company, cc.company_id)
        industry = s.get(Industry, cc.industry_id) if cc.industry_id else None
        camp = s.get(CampaignRow, cc.campaign_id)
        brief = s.get(Brief, camp.approved_brief_id) if camp is not None and camp.approved_brief_id else None
        limits = dict(brief.limits or {}) if brief is not None else {}
        sig = dict(company_row.size_signals or {})
        from paralax.domain.normalize import normalize_domain

        company = {
            "id": company_row.id,
            "name": company_row.name,
            "name_ar": (company_row.external_ids or {}).get("name_ar"),
            "website": company_row.website or None,
            "domain": company_row.normalized_domain or normalize_domain(company_row.website or ""),
            "phones": list(company_row.phones or []),
            "emirate": sig.get("emirate") or company_row.city,
            "country": company_row.country or "AE",
            "branches": sig.get("branches"),
            "is_group": bool(sig.get("is_group")),
            "mm_flags": [str(x) for x in sig.get("flags") or []],  # e.g. closed_temporarily (Market Mapper)
            "size_signals": sig,
            # pages recorded for the company that are not its own site (portal or social listings)
            "listing_urls": [
                str(x.get("url"))
                for x in (company_row.sources or [])
                if isinstance(x, Mapping) and x.get("url") and x.get("kind") != "website"
            ],
        }
        base_out: dict[str, Any] = {
            "mode": "campaign",
            "campaign_company_id": cc.id,
            "company_id": company_row.id,
            "campaign_id": cc.campaign_id,
        }

        offer_type = str(inp.get("offer_type") or limits.get("offer_type") or "")
        problem = str(inp.get("problem") or limits.get("problem") or "")
        if not offer_type or not problem:
            oc = r.classify_offer(
                {"direction": brief.direction if brief else "", "offer": brief.offer if brief else ""}
            )
            offer_type, problem = offer_type or oc.offer_type, problem or oc.problem
        campaign = Campaign(
            industry=industry.name if industry is not None else "",
            offer_type=offer_type,
            problem=problem,
            do_not_target=tuple(str(x) for x in limits.get("do_not_target") or []),
            existing_clients=tuple(str(x) for x in limits.get("existing_clients") or []),
        )
        base_out.update({"industry": campaign.industry, "offer_type": offer_type, "problem": problem})

        # QL-027: a new industry, offer or problem needs an approved signal map before scoring
        missing = []
        if campaign.industry not in r.cfg.industries():
            missing.append(("signal_map", campaign.industry))
        if offer_type not in r.cfg.offer_types():
            missing.append(("roles", offer_type))
        if problem not in r.cfg.problems():
            missing.append(("complaints.keywords", problem))
        if missing:
            key = f"signal_map.{campaign.industry or 'unknown'}"
            prior = ctx.prior_decision(key, scope_ref={"campaign_id": cc.campaign_id})
            if not (
                prior is not None
                and prior.status == "approved"
                and campaign.offer_type in r.cfg.offer_types()
                and campaign.problem in r.cfg.problems()
            ):
                r.proposals.append(
                    ProposedDecision(
                        default_key=key,
                        proposed_value={
                            "industry": campaign.industry,
                            "offer_type": offer_type,
                            "problem": problem,
                            "size_thresholds": dict(r.cfg.thresholds.get("default") or {}),
                            "missing": [f"{a}:{b}" for a, b in missing],
                        },
                        scope_type="campaign",
                        scope_ref={"campaign_id": cc.campaign_id},
                        reasoning="No approved signal map for this industry/offer (QL-027, locked): drafted "
                        "from the default thresholds; scoring waits for approval.",
                        confidence=0.5,
                    )
                )
                r.wait = prior is None or prior.status == "pending"
                return r.result(
                    {
                        **base_out,
                        "decision": "waiting_for_approval" if r.wait else "signal_map_rejected",
                        "scores": None,
                        "priority": None,
                    }
                )
        today = ctx.clock.now().date()
        if (reason := _excluded_early(company, campaign)) is not None:
            res = score_company(company, [], campaign, r.cfg, today=today)
            r.log(f"excluded before research: {reason}", rules=["QL-003"], company_id=company_row.id)
            return r.result({**base_out, **res, "decision": "excluded", "version": r.version})

        env = SourceEnv(
            company=company,
            inp=inp,
            today=today,
            now_iso=r.now.isoformat(),
            adapters=ctx.adapters,
            run_log=r.run_log,
            languages=r.cfg.languages,
            session=s,
            campaign_id=cc.campaign_id,
            trail=ctx.trail,
        )
        signals: list[dict[str, Any]] = []
        pages: list[dict[str, Any]] = []
        sources = []
        for src in signal_sources():
            with ctx.trail.because(
                trail.rule("QL-009"), trail.condition(SOURCE_READ, source=src.name.replace("_", " "))
            ):
                got = src.collect(env)
            signals += got.signals
            pages += got.pages
            sources.append(
                {"name": src.name, "available": getattr(src, "available", True), "notes": got.notes}
            )
        signals += r.extract(pages, company, campaign)
        seen: set[str] = set()
        for sg in signals:  # ids must be unique across sources
            base, n = str(sg.get("id") or "E"), 1
            while str(sg.get("id")) in seen:
                n += 1
                sg["id"] = f"{base}_{n}"
            seen.add(str(sg["id"]))
        r.log(
            f"{len(signals)} signals from {', '.join(x['name'] for x in sources if x['available'])}",
            rules=["QL-005", "QL-009", "QL-031"],
            company_id=company_row.id,
            reasoning="job boards not available in week 1: careers page and supplied job-post URLs only",
        )
        res = r.score(company, signals, campaign, today, cc_id=cc.id)
        extra_out: dict[str, Any] = {}
        if not res.get("excluded"):
            # QL-039: the campaign's ranking criteria and the still-trading check, judged from evidence
            criteria, draft = r.criteria_for(camp, brief, campaign.industry)
            fit = r.fit(company, criteria, signals, pages, today, res=res, cc_id=cc.id)
            res["fit"] = fit
            st = fit["still_trading"]
            if st["verdict"] == "unclear":
                res["flags"] = list(dict.fromkeys([*(res.get("flags") or []), "may_have_closed"]))
            if st["verdict"] == "closed":
                res["excluded"] = {"reason": "closed", "why": st["why"]}
            elif fit["must_fail"]:
                res["excluded"] = {
                    "reason": "not_a_fit",
                    "failed": [
                        {"text": e["text"], "why": e["why"]}
                        for e in fit["criteria"]
                        if e["kind"] == fit_mod.MUST and e["verdict"] == "fails"
                    ],
                }
            if res.get("excluded"):
                r.log(
                    f"excluded after research: {res['excluded']['reason']}",
                    rules=["QL-003", "QL-039"],
                    company_id=company_row.id,
                )
            extra_out["ranking_criteria_used"] = criteria
            if draft is not None:
                extra_out["ranking_criteria_draft"] = draft
        if not res.get("excluded"):
            rank([res], r.cfg)  # provisional; persist ranks across the campaign
        ctx.trail.output(
            "score",
            cc.id,
            intent="judge size and buying intent from public evidence, then rank by the campaign's criteria",
            based_on=[trail.rule(x) for x in ("QL-004", "QL-022", "QL-023", "QL-039")],
        )
        out = {
            **base_out,
            **res,
            **extra_out,
            "decision": "excluded" if res.get("excluded") else "scored",
            "signals_collected": len(signals),
            "signal_sources": sources,
            "languages_searched": list(r.cfg.languages),
        }
        return r.result(out)


def _page_match_key(kind: str | None, own: str, company: Mapping[str, Any]) -> str:
    """How a signal read off a page is tied to the company (QL-006): its own site by domain; a listing page by
    the company's name, labelled as a listing; a third-party job post by its employer."""
    if kind == "job_post":
        return ""
    if kind == "listing":
        return f"employer: {company.get('name') or ''} (listing page, not the company's own site)"
    return f"own website: {own}"


def _excluded_early(company: Mapping[str, Any], campaign: Campaign) -> str | None:
    from paralax.agents.qualifier.scoring import exclusion

    return exclusion(company, campaign)
