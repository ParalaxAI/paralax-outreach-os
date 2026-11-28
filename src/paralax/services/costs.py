"""Cost tracker: what Paralax spends on AI models and paid data services, per agent (owner, 12 Nov 2026).

Every paid call is already metered in ``adapter_calls``: ``adapters/base.py`` for data services, and
``llm/client.py`` for AI calls (capability "llm", implementation "<provider>:<model>", units = tokens, cost =
estimated USD from the price table in ``llm/config.py``). A call made inside a job counts for the desk that
owns the job kind (``services.office.desk_for_job``); calls outside any job (real-model evals, CLI runs) are
"Tests and other". The monthly hard stop applies to AI calls only (``LLM_MONTHLY_BUDGET_USD``). Read-only.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.db.models import AdapterCall, Campaign, Job
from paralax.llm.client import CAPABILITY as LLM_CAPABILITY
from paralax.llm.client import month_start
from paralax.llm.config import get_llm_settings
from paralax.services import office

OTHER = "other"
SERVICE_WORDS = {
    "llm": "AI model",
    "places": "Company search",
    "reviews": "Reviews",
    "web_fetch": "Website fetch",
    "web_search": "Web search",
    "email_verifier": "Email verifier",
    "email_sender": "Email sending",
    "inbox": "Inbox",
    "chat": "WhatsApp / LinkedIn",
    "whatsapp_check": "WhatsApp number check",
    "linkedin_profile": "LinkedIn profile",
    "contact_vendor": "Contact data",
    "booking": "Booking",
    "notifier": "Alerts",
}
PROVIDER_WORDS = {"openai": "OpenAI", "gemini": "Google Gemini", "anthropic": "Anthropic"}


def service_label(capability: str, implementation: str) -> str:
    if capability == LLM_CAPABILITY:
        provider, _, model = implementation.partition(":")
        return f"{PROVIDER_WORDS.get(provider, provider.capitalize())} · {model or implementation}"
    return f"{SERVICE_WORDS.get(capability, capability.replace('_', ' ').capitalize())} · {implementation}"


def desk_label(desk: str) -> str:
    if desk == OTHER:
        return "Tests and other"
    return f"{office.FIRST_NAMES.get(desk, desk)} · {office.display_name(desk)}"


def _rows(db: Session, since: datetime | None = None, desk: str | None = None) -> list[dict[str, Any]]:
    """Every metered call (optionally since a time), with the desk it belongs to."""
    q = select(
        AdapterCall.capability,
        AdapterCall.implementation,
        AdapterCall.campaign_id,
        AdapterCall.started_at,
        AdapterCall.ok,
        AdapterCall.units,
        AdapterCall.cost_usd,
        AdapterCall.cached_units,
        Job.kind,
    ).outerjoin(Job, Job.id == AdapterCall.job_id)
    if since is not None:
        q = q.where(AdapterCall.started_at >= since)
    out = []
    for cap, impl, cid, at, ok, units, cost, cached, kind in db.execute(q):
        d = (office.desk_for_job(kind) if kind else None) or OTHER
        if desk is not None and d != desk:
            continue
        out.append(
            {
                "capability": cap,
                "implementation": impl,
                "campaign_id": cid,
                "at": at,
                "ok": bool(ok),
                "units": float(units or 0.0),
                "cost": float(cost or 0.0),
                "cached": float(cached or 0.0),
                "desk": d,
            }
        )
    return out


def _sum(rows: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    acc: dict[Any, dict[str, Any]] = {}
    for r in rows:
        k = r[key] if key != "service" else (r["capability"], r["implementation"])
        a = acc.setdefault(k, {"key": k, "calls": 0, "failed": 0, "tokens": 0.0, "cost": 0.0})
        a["calls"] += 1
        a["failed"] += 0 if r["ok"] else 1
        if r["capability"] == LLM_CAPABILITY:
            a["tokens"] += r["units"]
        a["cost"] += r["cost"]
    return sorted(acc.values(), key=lambda a: (-a["cost"], -a["calls"]))


def budget(db: Session, now: datetime) -> dict[str, Any]:
    s = get_llm_settings()
    cap = float(s.llm_monthly_budget_usd or 0.0)
    start = month_start(now)
    spent = float(
        db.scalar(
            select(func.coalesce(func.sum(AdapterCall.cost_usd), 0.0)).where(
                AdapterCall.capability == LLM_CAPABILITY, AdapterCall.started_at >= start
            )
        )
        or 0.0
    )
    days = calendar.monthrange(start.year, start.month)[1]
    elapsed = max((now - start).total_seconds() / 86400.0, 1 / 24)
    projected = spent / elapsed * days
    return {
        "cap": cap,
        "spent": spent,
        "share": min(spent / cap, 1.0) if cap else 0.0,
        "warn_at": float(s.llm_budget_warn_ratio or 0.8),
        "projected": projected,
        "over": bool(cap) and projected > cap,
        "month": start.strftime("%B %Y"),
    }


def page(db: Session, now: datetime, *, tz: str = "Asia/Kolkata") -> dict[str, Any]:
    """Everything the Costs page shows."""
    start = month_start(now)
    month = _rows(db, since=start)
    every = _rows(db)
    names = {c.id: c.name for c in db.scalars(select(Campaign))}

    by_desk_month = {a["key"]: a for a in _sum(month, "desk")}
    by_desk_all = {a["key"]: a for a in _sum(every, "desk")}
    desks = []
    for team in office.TEAMS:
        for name in team.agents:
            m = by_desk_month.get(name, {"calls": 0, "failed": 0, "tokens": 0.0, "cost": 0.0})
            desks.append(
                {
                    "desk": name,
                    "label": desk_label(name),
                    "team": team.key,
                    **m,
                    "cost_all": by_desk_all.get(name, {}).get("cost", 0.0),
                }
            )
    other_m = by_desk_month.get(OTHER, {"calls": 0, "failed": 0, "tokens": 0.0, "cost": 0.0})
    desks.append(
        {
            "desk": OTHER,
            "label": desk_label(OTHER),
            "team": "",
            **other_m,
            "cost_all": by_desk_all.get(OTHER, {}).get("cost", 0.0),
        }
    )
    desks.sort(key=lambda d: (-d["cost"], -d["calls"]))
    top_desk = max((d["cost"] for d in desks), default=0.0) or 1.0
    for d in desks:
        d["share"] = d["cost"] / top_desk

    services = [
        {**a, "label": service_label(*a["key"]), "is_ai": a["key"][0] == LLM_CAPABILITY}
        for a in _sum(month, "service")
    ]
    campaigns = [
        {**a, "label": names.get(a["key"], "No campaign (tests and setup)") if a["key"] else "No campaign"}
        for a in _sum(month, "campaign_id")
    ]

    # the last 30 days, per day, in the dashboard's time zone
    zone = ZoneInfo(tz)
    today = now.astimezone(zone).date()
    first = today - timedelta(days=29)
    per_day: dict[Any, float] = defaultdict(float)
    for r in _rows(db, since=now - timedelta(days=31)):
        d = r["at"].astimezone(zone).date()
        if d >= first:
            per_day[d] += r["cost"]
    days = [first + timedelta(days=i) for i in range(30)]
    top_day = max((per_day[d] for d in days), default=0.0) or 1.0
    daily = [
        {
            "label": f"{d.day} {d.strftime('%b')}",
            "cost": per_day[d],
            "share": per_day[d] / top_day,
            "today": d == today,
        }
        for d in days
    ]

    total_month = sum(r["cost"] for r in month)
    ai_month = sum(r["cost"] for r in month if r["capability"] == LLM_CAPABILITY)
    return {
        "budget": budget(db, now),
        "total_month": total_month,
        "ai_month": ai_month,
        "data_month": total_month - ai_month,
        "calls_month": len(month),
        "tokens_month": sum(r["units"] for r in month if r["capability"] == LLM_CAPABILITY),
        "cached_month": sum(r["cached"] for r in month if r["capability"] == LLM_CAPABILITY),
        "total_all": sum(r["cost"] for r in every),
        "desks": desks,
        "services": services,
        "campaigns": campaigns,
        "daily": daily,
        "daily_total": sum(d["cost"] for d in daily),
    }


def for_agent(db: Session, name: str, now: datetime) -> dict[str, Any]:
    """One agent's costs for its panel: this month and all time, models used, cost per finished job."""
    start = month_start(now)
    rows = _rows(db, desk=name)
    month = [r for r in rows if r["at"] >= start]
    services = [{**a, "label": service_label(*a["key"])} for a in _sum(month or rows, "service")]
    finished = int(
        db.scalar(
            select(func.count(Job.id)).where(
                Job.kind.in_(
                    [k for (k,) in db.execute(select(Job.kind).distinct()) if office.desk_for_job(k) == name]
                ),
                Job.status == "succeeded",
            )
        )
        or 0
    )
    cost_all = sum(r["cost"] for r in rows)
    return {
        "cost_month": sum(r["cost"] for r in month),
        "calls_month": len(month),
        "failed_month": sum(1 for r in month if not r["ok"]),
        "tokens_month": sum(r["units"] for r in month if r["capability"] == LLM_CAPABILITY),
        "cost_all": cost_all,
        "calls_all": len(rows),
        "per_job": (cost_all / finished) if finished else None,
        "services": services,
        "services_scope": "this month" if month else "all time",
    }
