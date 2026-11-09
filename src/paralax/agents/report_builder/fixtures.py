"""Test-set mode for the Report Builder (no session): build a page / section / rank from the case's findings,
validate a draft page, or apply a living-document update. Same functions as the campaign build."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from paralax.agents.base import AgentContext, AgentResult
from paralax.agents.proxy_researcher.working_hours import _tz
from paralax.agents.report_builder.pages import (
    BuildInput,
    build_page,
    comparable_set,
    industry_view,
    validate_page,
)
from paralax.agents.report_builder.stats import direction_of, points

INDUSTRY_HINTS = (
    ("dealer_", "used_car_dealers"),
    ("broker_", "real_estate_brokers"),
    ("clinic_", "clinics"),
    ("jewel_", "jewellery_accounting"),
)


def _industry(inp: Mapping[str, Any]) -> str:
    if inp.get("industry"):
        return str(inp["industry"])
    for f in inp.get("findings") or []:
        script = str(f.get("script") or "")
        for prefix, ind in INDUSTRY_HINTS:
            if script.startswith(prefix):
                return ind
        if str(f.get("metric")) == "booking_next_available_days":
            return "clinics"
    return "default"


def _date(v: Any) -> datetime | None:
    if not v:
        return None
    d = datetime.fromisoformat(str(v)[:10])
    return d.replace(tzinfo=UTC)


def _window_minutes(text: Any) -> float | None:
    import re

    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*working hours", str(text or ""))
    return float(m.group(1)) * 60 if m else None


def run_fixture(ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
    from paralax.agents.report_builder.agent import banned_words, cfg_of, rerank

    cfg = cfg_of(ctx)
    if isinstance(inp.get("draft_page"), Mapping):
        draft = inp["draft_page"]
        return AgentResult(output={**validate_page(draft, banned=banned_words(cfg)), "draft": dict(draft)})
    if isinstance(inp.get("current"), Mapping):
        return AgentResult(
            output=rerank(inp["current"], list(inp.get("new_findings") or []), inp.get("arrived") or "")
        )

    target = str(inp.get("target") or "")
    findings = []
    for f in inp.get("findings") or []:
        g = dict(f)
        g.setdefault("company_id", target or "unknown")
        if g.get("censored") and isinstance(g.get("value"), int | float):
            g["value"] = f">{g['value']}"
        findings.append(g)
    volumes = {}
    for cid, v in (inp.get("listings_count") or {}).items():
        volumes[str(cid)] = v
    for f in findings:
        if f.get("metric") == "listings_count":
            volumes.setdefault(str(f.get("company_id")), f)
    industry = _industry(inp)
    binp = BuildInput(
        findings=findings,
        names={str(k): str(v) for k, v in (inp.get("company_names") or {}).items()},
        industry=industry,
        cfg=cfg,
        country_label=str(inp.get("country_label") or "UAE"),
        data_date=_date(inp.get("data_date") or inp.get("captured")),
        metric=inp.get("metric"),
        role=str(inp.get("role") or inp.get("person_role") or "owner_or_gm"),
        assumptions_allowed=list(inp.get("assumptions_allowed") or []),
        volume_findings=volumes,
        observation_window=str(inp.get("observation_window") or ""),
        clock_plain=str(inp.get("clock_plain") or ""),
        tz=_tz("Asia/Dubai"),
    )
    if target:
        res = build_page(binp, target)
        page = res.get("page")
        check = (
            validate_page(page, target_name=binp.names.get(target, target), banned=banned_words(cfg))
            if page
            else None
        )
        out = {**res, "self_check": check, "headline": (page or {}).get("headline")}
        if res["report_status"] == "blocked":
            out["page"] = None  # RB-004 / RB-010: no ranked page below the minimum n
            out["blocked_page"] = page
        return AgentResult(output=out)
    # industry view only
    metric = str(inp.get("metric") or (findings[0].get("metric") if findings else ""))
    direction = direction_of(metric, cfg.get("metric_direction")) or "lower_better"
    cset, excluded = comparable_set(findings, metric, None)
    pts = points(cset, direction)
    window = _window_minutes(inp.get("observation_window"))
    for p in pts:
        if p.censored and window and not p.window:
            p.window = window
    view = industry_view(pts, metric, direction, cfg)
    return AgentResult(output={"industry_view": view, "excluded": sorted(set(excluded)), "n": len(pts)})
