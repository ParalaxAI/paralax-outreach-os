"""Agent 5 · Report Builder: the industry view and one page per company, from stored findings only.

Input ``{campaign_id}``. Reads the campaign's findings (Agent 4), companies and priorities (Agent 2), and
builds, per industry peer set:
- the industry view (median, IQR, n, non-replies, threshold shares, what the top group does differently,
  anonymised; RB-005, RB-008, RB-027);
- a page per company: headline (one sentence), result, rank against n comparable peers only when
  n >= the playbook minimum (otherwise "no rank yet", status ``insufficient_peers``, returned to Agent 4),
  evidence, a labelled estimate or an explicit omission, the anonymous best-peer comparison, how we
  measured, and the data date (RB-014 to RB-025).
It writes nothing: ``persist.persist`` renders the HTML and stores versioned ``Report`` rows.

With no ``campaign_id`` the input is a test-set fixture (``target`` + ``findings``, ``draft_page``, or
``current`` + ``new_findings``).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from paralax.agents.base import AgentContext, AgentResult, LoggedDecision
from paralax.agents.proxy_researcher.agent import industry_key
from paralax.agents.proxy_researcher.working_hours import _tz
from paralax.agents.registry import register_agent
from paralax.agents.report_builder import checks as _checks  # noqa: F401  (registers the hard checks)
from paralax.agents.report_builder.pages import (
    DEFAULT_BANNED,
    BuildInput,
    build_page,
    choose_metric,
    comparable_set,
    industry_view,
    peer_progress,
    validate_page,
)
from paralax.agents.report_builder.stats import direction_of, points, rank_of

AGENT_NAME = "report_builder"
COUNTRY_LABEL = {"AE": "UAE", "SA": "Saudi", "QA": "Qatari", "KW": "Kuwaiti", "BH": "Bahraini", "OM": "Omani"}
BEHAVIOUR_KEYS = (
    "price_in_first_reply",
    "arabic_language_handled",
    "questions_answered_all",
    "unprompted_follow_up",
    "reply_handler",
)


def cfg_of(ctx: AgentContext) -> dict[str, Any]:
    return {k: ctx.defaults.get(k) for k in ctx.defaults.base}


def banned_words(cfg: Mapping[str, Any]) -> list[str]:
    return list(((cfg.get("tone") or {}).get("banned_words")) or DEFAULT_BANNED)


def self_check(page: Mapping[str, Any] | None, cfg: Mapping[str, Any], name: str) -> dict[str, Any]:
    """RB-028 on a built page (the same validator as the draft cases)."""
    if page is None:
        return {"verdict": "blocked", "failed_rules": [], "problems": {}}
    return validate_page(page, target_name=name, banned=banned_words(cfg))


@register_agent(AGENT_NAME)
class ReportBuilder:
    name = AGENT_NAME
    version = "1.0"

    def run(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
        if inp.get("campaign_id"):
            if ctx.session is None:
                raise ValueError("report_builder needs a database session for a campaign")
            return _CampaignBuild(ctx, str(inp["campaign_id"])).run()
        from paralax.agents.report_builder.fixtures import run_fixture

        return run_fixture(ctx, inp)


def db_finding(row: Any, evidence: list[Any], cc_id: str) -> dict[str, Any]:
    """A stored Finding as the Report Builder input shape (Agent 4 schema)."""
    extra = dict(row.extra or {})
    censored = bool(extra.get("censored"))
    value: Any = extra.get("value") if (censored or isinstance(extra.get("value"), str)) else row.value_num
    if value is None:
        value = row.value_num
    f = {
        "company_id": cc_id,
        "finding_id": row.id,
        "metric": row.metric_key,
        "value": value,
        "censored": censored,
        "kind": row.kind,
        "comparable": extra.get("comparable", True),
        "rankable": extra.get("rankable", True),
        "n": extra.get("n"),
        "unit": row.unit,
        "method": row.method,
        "script": extra.get("script"),
        "archetype_id": row.archetype or extra.get("archetype_id"),
        "channel": extra.get("channel"),
        "time_band": extra.get("time_band"),
        "observed_at": row.observed_at,
        "source_url": row.source_url,
        "text": row.text,
        "clock_plain": extra.get("clock_plain"),
        "sent_at_utc": extra.get("sent_at_utc"),
        "extra": extra,
        "evidence": [
            {"type": e.type, "ref": e.blob_key, "sha256": e.sha256, "redacted": ["staff_names"]}
            for e in evidence
        ],
    }
    for k in BEHAVIOUR_KEYS:
        if k in extra:
            f[k] = extra[k]
    return f


class _CampaignBuild:
    def __init__(self, ctx: AgentContext, campaign_id: str) -> None:
        self.ctx, self.campaign_id = ctx, campaign_id
        self.s = ctx.session
        self.cfg = cfg_of(ctx)

    def run(self) -> AgentResult:
        from paralax.db.models import Campaign, CampaignCompany, Company, Evidence, Finding, Industry

        campaign = self.s.get(Campaign, self.campaign_id)
        if campaign is None:
            raise ValueError(f"unknown campaign {self.campaign_id}")
        tz = _tz(campaign.timezone or "Asia/Dubai")
        ccs = list(self.s.scalars(select(CampaignCompany).where(CampaignCompany.campaign_id == campaign.id)))
        companies = {
            c.id: c
            for c in self.s.scalars(select(Company).where(Company.id.in_([cc.company_id for cc in ccs])))
        }
        cc_by_company = {cc.company_id: cc for cc in ccs}
        rows = list(
            self.s.scalars(
                select(Finding)
                .where(Finding.campaign_id == campaign.id)
                .order_by(Finding.observed_at, Finding.id)
            )
        )
        ev_by: dict[str, list[Any]] = {}
        if rows:
            for e in self.s.scalars(select(Evidence).where(Evidence.finding_id.in_([r.id for r in rows]))):
                ev_by.setdefault(e.finding_id, []).append(e)
        industries = {
            i.id: i for i in self.s.scalars(select(Industry).where(Industry.campaign_id == campaign.id))
        }
        country = COUNTRY_LABEL.get(str((campaign.target_countries or ["AE"])[0]).upper(), "")

        groups: dict[str, list[Any]] = {}
        for cc in ccs:
            ind = industries.get(cc.industry_id) if cc.industry_id else None
            groups.setdefault(industry_key(ind.name) if ind else "default", []).append(cc)

        out_companies: list[dict[str, Any]] = []
        views: dict[str, Any] = {}
        for ind_key, members in groups.items():
            ids = {cc.id for cc in members}
            findings, volumes = [], {}
            for r in rows:
                cc = cc_by_company.get(r.company_id)
                if cc is None or cc.id not in ids:
                    continue
                f = db_finding(r, ev_by.get(r.id, []), cc.id)
                if r.metric_key == "listings_count" and r.kind == "measured":
                    volumes[cc.id] = f
                findings.append(f)
            names = {cc.id: companies[cc.company_id].name for cc in members if cc.company_id in companies}
            data_dates = [f["observed_at"] for f in findings if f.get("observed_at")]
            binp = BuildInput(
                findings=findings,
                names=names,
                industry=ind_key,
                cfg=self.cfg,
                country_label=country,
                data_date=None,
                volume_findings=volumes,
                tz=tz,
            )
            chosen: dict[str, int] = {}
            for cc in sorted(members, key=lambda c: (c.priority or 9, c.id)):
                # The Qualifier now runs after the research (owner, 14 Nov 2026), so P3 and excluded
                # companies have findings too. They stay in the peer set (their numbers rank the others),
                # but only P1/P2 companies get a report page.
                if cc.priority == 3 or cc.status == "excluded":
                    continue
                res = build_page(binp, cc.id)
                if res.get("metric"):
                    chosen[res["metric"]] = chosen.get(res["metric"], 0) + 1
                page = res.get("page")
                check = self_check(page, self.cfg, names.get(cc.id, ""))
                rd = res.get("rank_display") or {}
                out_companies.append(
                    {
                        "campaign_company_id": cc.id,
                        "company_id": cc.company_id,
                        "priority": cc.priority,
                        "industry": ind_key,
                        "status": res["status"],
                        "report_status": res["report_status"],
                        "returned_to": res.get("returned_to"),
                        "reason": res.get("reason"),
                        "metric": res.get("metric"),
                        "rank": rd.get("rank") if rd.get("mode") == "ordinal" else None,
                        "rank_mode": rd.get("mode"),
                        "rank_text": rd.get("text"),
                        "peers": rd.get("n"),
                        "peer_progress": peer_progress(rd.get("n") or 0, self.cfg),
                        "headline": (page or {}).get("headline", {}).get("text", ""),
                        "headline_finding_id": (page or {}).get("headline", {}).get("finding_id"),
                        "data_as_of": (page or {}).get("data_as_of"),
                        "page": page,
                        "self_check": check,
                    }
                )
            if chosen:
                metric = max(chosen, key=lambda m: chosen[m])
                direction = direction_of(metric, self.cfg.get("metric_direction")) or "lower_better"
                cset, excluded = comparable_set(findings, metric, None)
                views[ind_key] = {
                    **(
                        industry_view(points(cset, direction), metric, direction, self.cfg)
                        or {"metric": metric, "n": len(cset)}
                    ),
                    "excluded": sorted(set(excluded)),
                    "data_as_of": max(data_dates).astimezone(UTC).date().isoformat() if data_dates else None,
                }
        ready = [c for c in out_companies if c["status"] == "ready"]
        from paralax.services import trail

        for c in out_companies:  # agent trail: each page and the fact its headline is built on
            if not c.get("page"):
                continue
            basis = [trail.rule("RB-001"), trail.rule("RB-002"), trail.rule("RB-003")]
            if c.get("headline_finding_id"):
                basis.insert(0, trail.finding(str(c["headline_finding_id"])))
            self.ctx.trail.output(
                "report",
                f"ref:{c['campaign_company_id']}",
                intent="a one-page comparison with similar companies, from stored facts only",
                based_on=basis,
                company_id=c.get("company_id"),
            )
        result = AgentResult(
            output={
                "agent": AGENT_NAME,
                "campaign_id": campaign.id,
                "built_at": self.ctx.clock.now().astimezone(UTC).isoformat(),
                "industry_views": views,
                "companies": out_companies,
                "summary": {
                    "companies": len(out_companies),
                    "ready": len(ready),
                    "insufficient_peers": sum(
                        1 for c in out_companies if c["status"] == "insufficient_peers"
                    ),
                    "blocked": sum(1 for c in out_companies if c["status"] == "blocked"),
                    "self_check_failed": [
                        c["campaign_company_id"]
                        for c in out_companies
                        if c["self_check"]["verdict"] == "reject"
                    ],
                },
            },
            logged_decisions=[
                LoggedDecision(
                    choice=f"built {len(ready)} ranked pages of {len(out_companies)}",
                    reasoning="ranked only within comparable sets; no rank below the minimum n",
                    rule_ids=["RB-003", "RB-004", "RB-010", "RB-016", "RB-028"],
                )
            ],
        )
        return result


def rerank(
    current: Mapping[str, Any], new_findings: list[Mapping[str, Any]], arrived: str | datetime
) -> dict[str, Any]:
    """RB-026 living document: a new comparable finding bumps the version, data date and n, and every rank
    is recomputed. The previous version is kept (``history_kept``)."""
    comparable_new = [f for f in new_findings if f.get("comparable", True) is not False]
    version = int(current.get("version") or 1)
    n = int(current.get("n") or 0) + len(comparable_new)
    target_rank = None
    target_value = current.get("target_value")
    if target_value is not None:
        pts = points([{"company_id": "target", "value": target_value}, *comparable_new], "lower_better")
        r = rank_of(pts, "target", "lower_better")
        target_rank = None if r is None else int(current.get("target_rank") or 1) + r.better
    day = arrived.date().isoformat() if isinstance(arrived, datetime) else str(arrived)[:10]
    return {
        "version": version + 1 if comparable_new else version,
        "data_date": day if comparable_new else current.get("data_date"),
        "n": n,
        "target_rank": target_rank,
        "history_kept": list(range(1, version + 1)),
        "change_note": f"{len(comparable_new)} new comparable findings added on {day}; all ranks recomputed",
        "change_note_required": True,
        "all_pages_recomputed": True,
    }


__all__ = ["AGENT_NAME", "ReportBuilder", "choose_metric", "db_finding", "rerank"]
