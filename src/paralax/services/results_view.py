"""The Results page's view model: the Analyst's KPI cards (all 12 agents), the funnel, decision quality and
the
latest result-triggered reviews, in plain English. Numbers come from ``agents.analyst.kpis`` (events only);
ids, KPI keys and event ids are kept for the page's Details disclosures."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.analyst import engine as en
from paralax.agents.analyst import kpis as live
from paralax.agents.analyst.review import analyst_defaults
from paralax.db.models import Campaign, Event
from paralax.db.models.campaigns import listed_campaigns
from paralax.services.agent_catalog import DISPLAY_NAMES

CHIPS = {
    "pass": "On target",
    "fail": "Below target",
    "inconclusive": "Not enough data yet",
    "insufficient_data": "Not enough data yet",
    "not_measurable": "Not measurable yet",
}
CHIP_CLASS = {
    "pass": "approved",
    "fail": "rejected",
    "inconclusive": "pending",
    "insufficient_data": "pending",
    "not_measurable": "info",
}
EVENT_WORDS = {
    "meeting.attended": "whether a booked meeting took place",
    "meeting.no_show": "no-shows",
    "proposal.sent": "proposals sent",
    "deal.won": "signed deals",
    "seed_test.placement": "inbox-placement seed tests",
    "market_mapper.coverage_sample_checked": "a check of the company list against an independent sample",
}
TRIGGER_WORDS = {
    "kpi_fail": "a result fell below target",
    "outcomes_reached": "enough new results came in",
    "test_complete": "a test reached its planned size",
    "test_boundary": "a test crossed its planned boundary",
    "guardrail_breach": "a safety signal on a sending account",
    "owner_request": "you asked for a review",
}


def _pct(x: float | None) -> str:
    if x is None:
        return "–"
    v = x * 100
    return f"{v:.0f}%" if v >= 10 or v == 0 else f"{v:.1f}%"


def _kind(card: Mapping[str, Any]) -> str:
    m = card.get("method")
    if card.get("key") == "channel_strategist__cost_per_meeting_vs_forecast":
        return "money"
    if m in ("wilson", "exact_share"):
        return "rate"
    if m == "katz":
        return "ratio"
    return "number"


def _value_words(card: Mapping[str, Any]) -> str:
    v, kind = card.get("value"), _kind(card)
    if v is None:
        return "–"
    if kind == "rate":
        return f"{_pct(v)} ({card.get('numerator')} of {card.get('denominator')})"
    if kind == "ratio":
        return f"{v:.1f}x (P1 {card.get('numerator')} vs P3 {card.get('denominator')})"
    if kind == "money":
        return f"${v:,.0f}"
    if card.get("method") == "median":
        return f"{v:g} working minutes (median of {card.get('denominator')})"
    if card.get("method") == "mean":
        return f"{v:.1f} per company ({card.get('denominator')} companies)"
    return f"{v:g}"


def _target_words(card: Mapping[str, Any]) -> str:
    t = card.get("target")
    if t is None:
        return ""
    kind = _kind(card)
    down = card.get("direction") == "down"
    if kind == "rate":
        return f"{'at most' if down else 'at least'} {_pct(float(t))}"
    if kind == "ratio":
        return f"at least {float(t):g}x"
    if card.get("method") == "median":
        return f"under {float(t):g} working minutes"
    return f"{'at most' if down else 'at least'} {float(t):g}"


def _sentence(card: Mapping[str, Any]) -> str:
    s = card.get("status")
    iv = card.get("interval") or [None, None]
    words = en.interval_words(iv[0], iv[1], _kind(card)) if iv[0] is not None else ""
    if s == "not_measurable":
        missing = [
            EVENT_WORDS.get(m, m.split(" (")[0].replace(".", " ").replace("_", " "))
            for m in card.get("missing_events") or []
        ]
        what = ", ".join(missing) or "the events this needs"
        return f"The system does not record {what} yet, so nothing is shown and nothing is estimated."
    if card.get("in_progress"):
        return "In progress: these people were contacted too recently to count yet."
    if card.get("method") == "exact_share" and s in ("pass", "fail"):
        n = int(card.get("denominator") or 0)
        missed = n - int(card.get("numerator") or 0)
        observed = (
            f"All {n} contacted companies met this checkpoint."
            if not missed
            else f"{missed} of {n} contacted companies missed this checkpoint."
        )
        return observed + (f" For a larger group, the rate could be {words}." if words else "")
    if card.get("key") == "channel_operator__bans" and s in ("pass", "fail"):
        n = int(card.get("numerator") or 0)
        observed = f"{n} account ban or suspension {'event' if n == 1 else 'events'} recorded."
        return observed + (f" The expected count under similar exposure could be {words}." if words else "")
    if s == "pass":
        return f"The true figure is likely {words}." if words else "On target."
    if s == "fail":
        return (
            f"The true figure is likely {words}: all of that range misses the target."
            if words
            else "Misses the target."
        )
    need = card.get("n_needed")
    if s == "inconclusive":
        return f"Likely {words}, which could still be either side of the target" + (
            f"; {need}." if need else "."
        )
    if card.get("denominator") in (0, None):
        return "Nothing to count yet."
    return (f"Too few so far to judge (likely {words})" if words else "Too few so far to judge") + (
        f"; {need}." if need else "."
    )


def present_card(card: Mapping[str, Any]) -> dict[str, Any]:
    s = str(card.get("status"))
    return {
        "key": card.get("key"),
        "label": card.get("label") or str(card.get("key")).split("__", 1)[-1].replace("_", " ").capitalize(),
        "status": s,
        "chip": CHIPS.get(s, s),
        "chip_class": CHIP_CLASS.get(s, "info"),
        "value": _value_words(card),
        "target": _target_words(card),
        "sentence": _sentence(card),
        "misses": card.get("misses") or [],
        "event_ids": list(card.get("event_ids_sample") or []),
        "method": card.get("method"),
    }


def _funnel_row(name: str, r: Mapping[str, Any]) -> dict[str, Any]:
    iv = r.get("interval") or [None, None]
    small = not r.get("min_sample_met")
    return {
        "name": name,
        "k": r.get("numerator"),
        "n": r.get("denominator"),
        "rate": _pct(r.get("value")) if r.get("denominator") else "–",
        "words": en.interval_words(iv[0], iv[1]) if iv[0] is not None and not small else "",
        "small": small,
        "chip": "Not enough data yet" if small else "",
        "event_ids": r.get("event_ids_sample") or [],
    }


def _reviews(session: Session, campaign_id: str) -> list[dict[str, Any]]:
    out = []
    for ev in session.scalars(
        select(Event)
        .where(Event.type == "analyst.review_completed", Event.campaign_id == campaign_id)
        .order_by(Event.occurred_at.desc())
        .limit(5)
    ):
        p = ev.payload or {}
        trig = p.get("trigger") or {}
        wl = p.get("weakest_link") or {}
        prop = p.get("proposal") or {}
        out.append(
            {
                "at": ev.occurred_at,
                "why": TRIGGER_WORDS.get(str(trig.get("kind")), "a result"),
                "weakest": DISPLAY_NAMES.get(str(wl.get("agent")), "") if wl else "",
                "proposal": (
                    f"Change {DISPLAY_NAMES.get(str(prop.get('agent')), prop.get('agent'))}'s setting "
                    f"'{str(prop.get('default_key', '')).split('.', 1)[-1].replace('_', ' ')}' from "
                    f"{prop.get('from')} to {prop.get('to')}, as a test"
                )
                if prop
                else "",
                "withheld": p.get("proposal_withheld") or "",
                "text": p.get("text") or "",
                "event_id": ev.id,
                "decision_id": prop.get("decision_id"),
                "trigger_ref": trig.get("ref"),
            }
        )
    return out


def results_page(session: Session, campaign_id: str | None, *, now: datetime) -> dict[str, Any]:
    campaigns = list(session.scalars(listed_campaigns().order_by(Campaign.created_at.desc())))
    chosen = next((c for c in campaigns if c.id == campaign_id), None)
    if chosen is None:
        chosen = next((c for c in campaigns if c.status == "active"), campaigns[0] if campaigns else None)
    ctx: dict[str, Any] = {"campaigns": campaigns, "campaign": chosen}
    if chosen is None:
        return ctx
    d = analyst_defaults(session, chosen.id)
    m = live.campaign_kpis(session, chosen.id, now=now, d=d)
    by_agent: dict[str, list[dict[str, Any]]] = {a: [] for a in en.AGENTS}
    north = handover = None
    for c in m["cards"]:
        pc = present_card(c)
        if c["key"] == "north_star__client_conversion":
            north = pc
        elif c["key"] == "handover__sent_back_share":
            handover = {
                **pc,
                "by_agent": [
                    {"agent": DISPLAY_NAMES.get(a, a), "rejected": v["rejected"], "total": v["total"]}
                    for a, v in (c.get("by_agent") or {}).items()
                ],
            }
        else:
            by_agent.setdefault(str(c.get("agent")), []).append(pc)
    f = m["funnel"]
    ctx.update(
        {
            "north": north,
            "handover": handover,
            "agents": [
                {
                    "name": a,
                    "display": DISPLAY_NAMES.get(a, a.replace("_", " ").title()),
                    "cards": by_agent.get(a, []),
                }
                for a in dict.fromkeys([*en.AGENTS, *DISPLAY_NAMES])
            ],
            "funnel": {
                "counts": f["counts"],
                "in_progress": f["in_progress"],
                "matured": f["matured"],
                "overall": [
                    _funnel_row(n, f["overall"][k])
                    for n, k in (
                        ("Replied", "reply"),
                        ("Positive reply", "positive"),
                        ("Meeting booked", "meeting"),
                        ("Meeting attended", "attended"),
                        ("Proposal sent", "proposal"),
                        ("Deal won", "won"),
                    )
                ],
                "slices": {
                    dim: [
                        {
                            "slice": s["slice"],
                            "rows": [
                                _funnel_row(n, s[k])
                                for n, k in (
                                    ("Replied", "reply"),
                                    ("Positive", "positive"),
                                    ("Meeting", "meeting"),
                                    ("Attended", "attended"),
                                    ("Proposal", "proposal"),
                                    ("Won", "won"),
                                )
                            ],
                        }
                        for s in rows
                    ]
                    for dim, rows in f["slices"].items()
                },
                "not_measurable": [
                    {"stage": stage.capitalize(), "missing": ", ".join(EVENT_WORDS.get(e, e) for e in evs)}
                    for stage, evs in f["not_measurable"].items()
                ],
            },
            "decisions": [
                {**row, "display": DISPLAY_NAMES.get(row["agent"], row["agent"])}
                for row in m["decision_quality"]
            ],
            "reviews": _reviews(session, chosen.id),
        }
    )
    return ctx
