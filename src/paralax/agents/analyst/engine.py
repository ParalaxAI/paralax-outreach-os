"""The Analyst's deterministic core (playbook v1.0): KPI cards and their status, triggers, the weakest link,
the one proposal, experiments (pre-registration, sizing, O'Brien-Fleming looks, guardrail stops, F1),
decision quality, counting rules, cohort maturity, attribution, Simpson, multiplicity and cost per meeting.

Everything here is pure: plain data in, plain dicts out. ``run_case`` reads the test-set shapes; ``live.py``
builds the same cards from the database. Every number is computed (``stats.py``), never copied from the input.
The review text never contains a number without its k/n and interval, and never the words a locked rule bans
("winner" language outside a completed pre-registered test, p-values at an interim look, vendor comparisons).
"""

from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any

from paralax.agents.analyst import stats as st

AGENT = "analyst"
# SOP order (agent numbers): ties in the weakest link go upstream (AN-039).
AGENTS = (
    "market_mapper",
    "qualifier",
    "buyer_mapper",
    "proxy_researcher",
    "report_builder",
    "channel_strategist",
    "contact_finder",
    "person_profiler",
    "copywriter",
    "channel_operator",
    "conversation_manager",
    "analyst",
)
STATUSES = ("pass", "fail", "inconclusive", "insufficient_data", "not_measurable")
TRIGGER_KINDS = (
    "kpi_fail",
    "outcomes_reached",
    "test_complete",
    "test_boundary",
    "guardrail_breach",
    "owner_request",
)
_TRIGGER_RANK = {
    "guardrail_breach": 0,
    "kpi_fail": 1,
    "test_boundary": 2,
    "test_complete": 3,
    "outcomes_reached": 4,
    "owner_request": 5,
}
# Event types a KPI needs that the system does not record yet (AN-011, CHANGELOG open point 1).
MISSING_EVENTS = {
    "conversation_manager__attendance": ["meeting.attended", "meeting.no_show"],
    "channel_operator__inbox_placement": ["seed_test.placement"],
    "north_star__client_conversion": ["deal.won"],
    "market_mapper__coverage": ["market_mapper.coverage_sample_checked"],
}
# Health KPIs: a breach is reported at once and never becomes a change proposal (AN-022, AN-038).
GUARDRAIL_KPIS = frozenset(
    {"channel_operator__bans", "channel_operator__complaint_rate", "channel_operator__bounce_rate"}
)
SIGNAL_BREACH_KINDS = ("banned", "suspended", "complaint", "block", "report", "restriction")
# A guardrail by name, whatever agent owns it (AN-042): never proposed, never tested.
GUARDRAIL_WORDS = (
    "opt_out",
    "stop_handling",
    "stop_reply",
    "evidence_only",
    "allowed_hours",
    "send_window",
    "platform_limit",
    "rest_on_complaint",
    "resting",
    "suppression",
    "kill_switch",
    "extra_accounts",
    "locked_reference",
)
# One lever per agent for a review proposal: a default key of that agent and the one change to test.
LEVERS: dict[str, dict[str, Any]] = {
    "market_mapper": {
        "key": "places.max_pages_per_query",
        "step": 1,
        "why": "one more results page per query",
    },
    "qualifier": {"key": "priority.soft_if_soft_gte", "step": -1, "why": "a softer bar for soft intent"},
    "buyer_mapper": {"key": "waves.wave2_delay_days", "step": -1, "why": "map wave 2 a day sooner"},
    "proxy_researcher": {"key": "run.run_window_working_days", "step": 2, "why": "two more working days"},
    "report_builder": {
        "key": "industry_view.early_read_min_n",
        "step": -1,
        "why": "an earlier industry view",
    },
    "channel_strategist": {"key": "coverage.min_primary_share", "step": 0.1, "why": "a higher primary share"},
    "contact_finder": {"key": "email.unknown_max_retries", "step": 1, "why": "one more verification retry"},
    "person_profiler": {"key": "budget.pages_per_person", "step": 2, "why": "two more pages per person"},
    "copywriter": {"key": "content.question_style_jab1", "to": "yes_no", "why": "a yes/no question in jab 1"},
    "conversation_manager": {
        "key": "classification.min_confidence",
        "step": -0.05,
        "why": "fewer replies parked for a human",
    },
}
PROPOSAL_FIELDS = (
    "default_key",
    "from",
    "to",
    "reasoning",
    "evidence_snapshot_ids",
    "evidence_event_ids",
    "expected_effect",
    "cost",
    "risk",
    "rollback",
    "test_plan",
)
PREREG_FIELDS = (
    "hypothesis",
    "primary_metric",
    "unit",
    "maturity_days",
    "arms",
    "randomisation_unit",
    "strata",
    "allocation",
    "n_per_arm",
    "power_calc",
    "looks",
    "boundaries",
    "guardrails",
    "analysis",
    "decision_rule",
    "max_size",
)
STATUS_WORDS = {
    "pass": "on target",
    "fail": "below target",
    "inconclusive": "not clear yet",
    "insufficient_data": "too early to judge",
    "not_measurable": "not measurable yet",
}


# =============================================================================================== helpers


def r4(x: float | None) -> float | None:
    return None if x is None else round(float(x), 4)


def pct(x: float | None, nd: int = 1) -> str:
    return "n/a" if x is None else f"{x * 100:.{nd}f}%"


def agent_of(key: str) -> str:
    head = key.split("__", 1)[0].split(".", 1)[0]
    return head


def floor_n(d: Any) -> int:
    return int(d.get("stats.min_n_any_status") or 30)


def floor_events(d: Any) -> int:
    return int(d.get("stats.min_events_any_status") or 10)


def pass_n(d: Any) -> int:
    return int(d.get("stats.min_n_for_pass") or 100)


def catalogue(d: Any) -> dict[str, dict[str, Any]]:
    raw = d.get("kpis") or {}
    return {str(k): dict(v or {}) for k, v in raw.items()} if isinstance(raw, Mapping) else {}


def lock_reason(key: str) -> str | None:
    """Why a key can never be proposed or tested (AN-042): ``owner_switch``, ``locked_rule`` or None."""
    from paralax.services.decisions import is_locked_key

    k = str(key or "")
    if k.startswith("campaign."):
        return "owner_switch"
    if is_locked_key(k) or any(w in k for w in GUARDRAIL_WORDS):
        return "locked_rule"
    owner, _, rest = k.partition(".")
    if owner in AGENTS and rest:
        try:
            from paralax.agents.knowledge import KnowledgeBase

            if KnowledgeBase.load(owner).is_locked_key(rest):
                return "locked_rule"
        except Exception:  # noqa: BLE001 - an unknown agent folder simply has no extra locks
            return None
    return None


def interval_words(lo: float | None, hi: float | None, kind: str = "rate") -> str:
    """'between 3% and 12%' (plain English for the dashboard)."""
    if lo is None or hi is None:
        return ""
    if kind == "rate":
        nd = 0 if hi >= 0.1 else 1
        return f"between {pct(lo, nd)} and {pct(hi, nd)}"
    if kind == "money":
        return f"between ${lo:,.0f} and ${hi:,.0f}"
    if kind == "ratio":
        return f"between {lo:.2f}x and {hi:.2f}x"
    return f"between {lo:.1f} and {hi:.1f}"


# =============================================================================================== KPI cards


def proportion_card(
    key: str,
    k: int,
    n: int,
    *,
    target: float | None,
    d: Any,
    direction: str = "up",
    agent: str | None = None,
    unit: str = "person",
    matured: bool = True,
    event_ids: Sequence[str] = (),
    label: str = "",
) -> dict[str, Any]:
    """A Wilson card (AN-027, AN-029). An immature cohort shows counts only (AN-006)."""
    lo, hi = st.wilson(k, n) if n > 0 else (None, None)
    point = k / n if n > 0 else None
    if not matured:
        status = "insufficient_data"
    else:
        status = st.kpi_status(
            interval=(lo, hi) if lo is not None else None,
            point=point,
            n=n,
            events=k,
            target=target,
            direction=direction,
            min_n=floor_n(d),
            min_n_pass=pass_n(d),
        )
    return {
        "key": key,
        "agent": agent or agent_of(key),
        "label": label,
        "method": "wilson",
        "unit": unit,
        "numerator": k,
        "denominator": n,
        "value": r4(point) if matured else None,
        "interval": [r4(lo), r4(hi)] if (lo is not None and matured) else None,
        "target": target,
        "direction": direction,
        "status": status,
        "in_progress": not matured,
        "min_sample_met": n >= floor_n(d),
        "n_needed": n_needed(point, target, n, d)
        if status in ("inconclusive", "insufficient_data")
        else None,
        "event_ids_sample": list(event_ids)[:20],
    }


def n_needed(point: float | None, target: float | None, n: int, d: Any) -> str:
    if n < floor_n(d):
        return f"{floor_n(d) - n} more for any status; {pass_n(d)} for a pass"
    if n < pass_n(d):
        return f"{pass_n(d) - n} more for a pass status"
    return "more data, or a rate further from the target"


def count_card(
    key: str,
    k: int,
    *,
    target: float | None,
    d: Any,
    immediate: bool = False,
    agent: str | None = None,
    unit: str = "count",
    event_ids: Sequence[str] = (),
    exposure: int | None = None,
    label: str = "",
) -> dict[str, Any]:
    """A Garwood card (AN-028). Safety counts (bans) are judged at once, no sample needed (AN-022)."""
    lo, hi = st.garwood(int(k))
    if immediate:
        if exposure == 0:
            status = "insufficient_data"
        else:
            status = "fail" if target is not None and k > target else "pass"
    else:
        status = st.kpi_status(
            interval=(lo, hi),
            point=float(k),
            n=int(k),
            events=int(k),
            target=target,
            count_kpi=True,
            min_events=floor_events(d),
        )
    return {
        "key": key,
        "agent": agent or agent_of(key),
        "label": label,
        "method": "garwood",
        "unit": unit,
        "numerator": int(k),
        "denominator": exposure if exposure is not None else 1,
        "value": float(k),
        "interval": [round(lo, 4), round(hi, 4)],
        "target": target,
        "direction": "down" if immediate else "up",
        "status": status,
        "min_sample_met": immediate or k >= floor_events(d),
        "event_ids_sample": list(event_ids)[:20],
    }


def katz_card(
    key: str,
    p1: Mapping[str, Any],
    p3: Mapping[str, Any],
    *,
    target: float,
    d: Any,
    event_ids: Sequence[str] = (),
) -> dict[str, Any]:
    """The Qualifier's own rule (QL-033 / QL-034, AN-014)."""
    a, n1 = int(p1.get("k", p1.get("positive", 0)) or 0), int(p1.get("n", p1.get("contacted", 0)) or 0)
    c, n2 = int(p3.get("k", p3.get("positive", 0)) or 0), int(p3.get("n", p3.get("contacted", 0)) or 0)
    if n1 <= 0 or n2 <= 0:
        return not_measurable_card(
            key, ["qualifier.scored (no P1 or P3 company contacted)"], status="insufficient_data"
        )
    r = st.katz(a, n1, c, n2)
    rr, (lo, hi) = r["value"], r["interval"]
    positives = a + c
    if min(n1, n2) < floor_n(d) or positives < floor_events(d):
        status = "insufficient_data"
    elif rr >= target and lo > 1:
        status = "pass"
    elif hi < target or (rr < 1 and positives >= floor_events(d)):
        status = "fail"
    else:
        status = "inconclusive"
    return {
        "key": key,
        "agent": "qualifier",
        "method": "katz",
        "unit": "company",
        "numerator": f"{a}/{n1}",
        "denominator": f"{c}/{n2}",
        "value": rr,
        "interval": [round(lo, 2), round(hi, 2)],
        "target": target,
        "direction": "up",
        "status": status,
        "min_sample_met": min(n1, n2) >= floor_n(d) and positives >= floor_events(d),
        "event_ids_sample": list(event_ids)[:20],
    }


def not_measurable_card(
    key: str, missing: Sequence[str], *, status: str = "not_measurable"
) -> dict[str, Any]:
    return {
        "key": key,
        "agent": agent_of(key),
        "method": None,
        "numerator": None,
        "denominator": None,
        "value": None,
        "interval": None,
        "status": status,
        "missing_events": list(missing),
        "event_ids_sample": [],
    }


def cost_per_meeting(
    costs: Sequence[Mapping[str, Any]],
    meetings: int,
    *,
    hourly_rate: float | None,
    d: Any,
    base_cpm: float | None = None,
) -> dict[str, Any]:
    """AN-026 / CS-033: verified cost / meetings; the interval divides by the Garwood meeting interval as
    shown
    (2 decimals). Unverified items are listed, never guessed; without an hourly rate, hours only."""
    verified = sum(float(c.get("usd") or 0) for c in costs if c.get("verified") and c.get("usd") is not None)
    unverified = [str(c.get("item")) for c in costs if c.get("usd") is None and "hours" not in c]
    unverified += [
        str(c.get("item")) for c in costs if c.get("verified") is False and c.get("usd") is not None
    ]
    hours = sum(float(c.get("hours") or 0) for c in costs if "hours" in c)
    human_usd = hours * float(hourly_rate) if hourly_rate else None
    total = verified + (human_usd or 0.0)
    m_lo, m_hi = st.garwood(int(meetings))
    m_lo, m_hi = round(m_lo, 2), round(m_hi, 2)
    point = total / meetings if meetings else None
    interval = [round(total / m_hi, 1) if m_hi else None, round(total / m_lo, 1) if m_lo else None]
    band = float(d.get("kpis.channel_strategist__cost_per_meeting_vs_forecast.target_band") or 0.25)
    if meetings < floor_events(d) or base_cpm is None:
        status = "insufficient_data" if meetings < floor_events(d) else "inconclusive"
    else:
        lo_b, hi_b = base_cpm * (1 - band), base_cpm * (1 + band)
        if interval[1] is not None and (interval[0] > hi_b or interval[1] < lo_b):
            status = "fail"
        elif meetings >= 62 and point is not None and lo_b <= point <= hi_b:
            status = "pass"
        else:
            status = "inconclusive"
    return {
        "key": "channel_strategist__cost_per_meeting_vs_forecast",
        "agent": "channel_strategist",
        "method": "garwood",
        "unit": "meeting",
        "numerator": round(total, 2),
        "denominator": int(meetings),
        "value": round(point, 1) if point is not None else None,
        "interval": interval,
        "meetings_interval": [m_lo, m_hi],
        "target": base_cpm,
        "status": status,
        "unverified_items": unverified,
        "human_hours": hours,
        "human_cost": "hours_only" if hours and not hourly_rate else ("priced" if hours else "none"),
        "event_ids_sample": [],
    }


# =============================================================================================== triggers


def crossed(before: int, after: int, step: int) -> bool:
    return step > 0 and after // step > before // step


def outcome_triggers(
    *,
    first_touches: Mapping[str, Mapping[str, int]] | None = None,
    positives: tuple[int, int] | None = None,
    meetings: tuple[int, int] | None = None,
    d: Any,
) -> tuple[list[dict[str, str]], list[str]]:
    """AN-038: each further 200 first touches per channel, 25 positive replies or 10 meetings."""
    step_ft = int(d.get("reviews.triggers.outcomes.first_touches_per_channel") or 200)
    step_pos = int(d.get("reviews.triggers.outcomes.positive_replies") or 25)
    step_m = int(d.get("reviews.triggers.outcomes.meetings") or 10)
    fired: list[dict[str, str]] = []
    quiet: list[str] = []
    for ch, ba in (first_touches or {}).items():
        if crossed(int(ba.get("before") or 0), int(ba.get("after") or 0), step_ft):
            fired.append({"kind": "outcomes_reached", "ref": str(ch)})
        else:
            quiet.append(str(ch))
    if positives and crossed(positives[0], positives[1], step_pos):
        fired.append({"kind": "outcomes_reached", "ref": "positive_replies"})
    if meetings and crossed(meetings[0], meetings[1], step_m):
        fired.append({"kind": "outcomes_reached", "ref": "meetings"})
    return fired, quiet


def primary_trigger(triggers: Sequence[Mapping[str, str]]) -> dict[str, str] | None:
    if not triggers:
        return None
    return dict(sorted(triggers, key=lambda t: _TRIGGER_RANK.get(str(t.get("kind")), 9))[0])


# =============================================================================================== weakest link


def weakest_link(
    cards: Sequence[Mapping[str, Any]],
    *,
    flagged: Sequence[str] = (),
    downstream: Mapping[str, float] | None = None,
    handover_rejects: Mapping[str, float] | None = None,
    d: Any = None,
) -> dict[str, Any] | None:
    """AN-039: only a KPI established below target (status fail, or BH-flagged) names an agent; rank by
    expected meetings lost = (target - upper bound) x volume x downstream conversion; ties go upstream."""
    rows = []
    for c in cards:
        key = str(c.get("key"))
        if key in GUARDRAIL_KPIS or c.get("agent") == "analyst":
            continue
        if c.get("status") != "fail" and key not in flagged:
            continue
        target, iv = c.get("target"), c.get("interval") or [None, None]
        vol = c.get("denominator") if isinstance(c.get("denominator"), int | float) else 1
        gap = (float(target) - float(iv[1])) if (target is not None and iv[1] is not None) else 0.0
        lost = max(gap, 0.0) * float(vol or 1) * float((downstream or {}).get(key, 1.0))
        rows.append((-lost, AGENTS.index(c["agent"]) if c.get("agent") in AGENTS else 99, c, lost))
    for agent, share in (handover_rejects or {}).items():
        flag = float((d.get("reviews.handover_reject_flag") if d else None) or 0.20)
        if share > flag:
            rows.append(
                (0.0, AGENTS.index(agent) if agent in AGENTS else 99, {"agent": agent, "key": "handover"}, 0)
            )
    if not rows:
        return None
    rows.sort(key=lambda r: (r[0], r[1]))
    _, _, c, lost = rows[0]
    return {
        "agent": c["agent"],
        "kpi": c.get("key"),
        "evidence": [c.get("key")],
        "expected_meetings_lost": round(lost, 2),
        "why": f"{c.get('key')} is established below target"
        + (f" (upper bound {pct(c['interval'][1])} < {pct(c['target'])})" if c.get("interval") else ""),
    }


# =============================================================================================== experiments


def obf_boundaries(looks: int, d: Any) -> list[float]:
    looks = max(1, min(int(looks), int(d.get("experiments.max_looks") or 3)))
    if looks == 1:
        return [round(st.Z95, 2)]
    return [float(x) for x in (d.get(f"experiments.obf_boundaries_z.k{looks}") or [])]


def preregister(
    *,
    variable: str,
    hypothesis: str,
    primary_metric: str,
    p0: float,
    p1: float,
    d: Any,
    looks: int = 3,
    companies_available: int | None = None,
    guardrails: Sequence[str] | None = None,
) -> dict[str, Any]:
    """AN-044 to AN-047: the frozen plan. Companies are the unit (AN-045); below the planned size it is a
    pilot
    that can stop for harm but never declare a winner (AN-046)."""
    n = st.required_n_per_arm(p0, p1)
    looks = max(1, min(int(looks), int(d.get("experiments.max_looks") or 3)))
    floor = int(d.get("experiments.min_per_arm") or 30)
    per_arm_available = (companies_available // 2) if companies_available is not None else None
    kind = "test" if per_arm_available is None or per_arm_available >= n else "pilot"
    return {
        "variable": variable,
        "hypothesis": hypothesis,
        "primary_metric": primary_metric,
        "unit": "company",
        "maturity_days": int(d.get("cohort.maturity_days") or 21),
        "arms": {"A": "current default", "B": variable},
        "randomisation_unit": str(d.get("experiments.randomisation_unit") or "company"),
        "strata": list(d.get("experiments.strata") or ["wave", "channel", "priority"]),
        "allocation": str(d.get("experiments.allocation") or "1:1"),
        "n_per_arm": max(n, floor),
        "power_calc": {
            "from": p0,
            "to": p1,
            "alpha": float(d.get("experiments.alpha") or 0.05),
            "power": float(d.get("experiments.power") or 0.8),
            "n_per_arm": n,
            "power_at_available": r4(st.power_at(p0, p1, per_arm_available)) if per_arm_available else None,
        },
        "looks": looks,
        "boundaries": obf_boundaries(looks, d),
        "guardrails": list(guardrails or d.get("experiments.guardrail_metrics") or []),
        "analysis": "Newcombe hybrid-score interval and Fisher exact two-sided p on the primary metric",
        "decision_rule": "B is adopted only if the planned analysis shows it better at the planned size or a "
        "planned boundary; a tie keeps the default; adoption is a second Gate 4 approval",
        "max_size": max(n, floor),
        "kind": kind,
        "may_declare_winner": kind == "test",
        "status": "proposed_not_started",
    }


def assign_arms(companies: Sequence[Mapping[str, Any]], *, seed: str, d: Any) -> dict[str, str]:
    """AN-045: whole companies, at random (seeded), stratified by wave x channel x priority, 1:1."""
    strata_keys = list(d.get("experiments.strata") or ["wave", "channel", "priority"])
    groups: dict[tuple[Any, ...], list[str]] = {}
    for c in companies:
        groups.setdefault(tuple(c.get(k) for k in strata_keys), []).append(str(c["id"]))
    out: dict[str, str] = {}
    for stratum, ids in sorted(groups.items(), key=lambda kv: str(kv[0])):
        ids = sorted(ids)
        random.Random(f"{seed}:{stratum}").shuffle(ids)  # noqa: S311 - assignment, not security
        for i, cid in enumerate(ids):
            out[cid] = "A" if i % 2 == 0 else "B"
    return out


def guardrail_stop(events: Sequence[Mapping[str, Any]], d: Any) -> dict[str, Any] | None:
    """AN-048: an arm's account hit by a Channel Operator threshold (a rest, a ban, or the complaint count
    that rests a domain) stops the arm: ``stopped_for_harm``, the default stays, no winner."""
    rested = {
        str(e.get("account")) for e in events if str(e.get("type")) in ("account.rested", "account.paused")
    }
    for e in events:
        if e.get("type") != "account.signal":
            continue
        kind = str(e.get("kind"))
        count = int(e.get("count_7d") or 1)
        hit = kind in ("banned", "suspended", "block", "report") or (kind == "complaint" and count >= 2)
        if hit or str(e.get("account")) in rested:
            return {"arm": e.get("arm"), "account": e.get("account"), "signal": kind, "count_7d": count}
    return None


# =============================================================================================== the case


class _Out:
    def __init__(self, d: Any) -> None:
        self.d = d
        self.o: dict[str, Any] = {
            "status": {},
            "interval": {},
            "kpis": [],
            "min_sample_met": {},
            "winner_declared": False,
            "proposals": [],
            "deferred_ideas": [],
            "review_triggered": False,
            "trigger": None,
            "triggers": [],
            "not_triggered": [],
            "weakest_link": None,
            "locked_touched": False,
            "test_started": False,
            "calendar_review": False,
            "counts": {},
            "caveats": [],
            "not_measurable": [],
            "not_established": [],
            "traceable": True,
        }
        self.lines: list[str] = []

    def say(self, s: str) -> None:
        self.lines.append(s)

    def card(self, c: dict[str, Any]) -> None:
        self.o["kpis"].append(c)
        self.o["status"][c["key"]] = c["status"]
        if c.get("interval") and c.get("method") in ("wilson", "garwood"):
            self.o["interval"][c["key"]] = c["interval"]
        if c["status"] == "not_measurable":
            self.o["not_measurable"] += [
                m for m in c.get("missing_events") or [] if m not in self.o["not_measurable"]
            ]
        self.say(card_sentence(c))


def card_sentence(c: Mapping[str, Any]) -> str:
    name = str(c.get("key"))
    s = c.get("status")
    if s == "not_measurable":
        missing = ", ".join(c.get("missing_events") or [])
        return f"{name}: not measurable: no {missing} events are recorded; nothing is estimated."
    if c.get("method") == "wilson":
        k, n = c["numerator"], c["denominator"]
        if c.get("in_progress"):
            return f"{name}: in progress, {k}/{n} so far; no rate until the cohort matures."
        lo, hi = c["interval"] or [None, None]
        tail = f"; {c['n_needed']}" if c.get("n_needed") else ""
        word = "too early to judge" if s == "insufficient_data" else STATUS_WORDS[s]
        return (
            f"{name}: {k}/{n} = {pct(k / n if n else None)} ({pct(lo)} to {pct(hi)}, Wilson 95%), target "
            f"{pct(c.get('target'))}: {word}{tail}."
        )
    if c.get("key") == "channel_strategist__cost_per_meeting_vs_forecast":
        return f"{name}: {c['denominator']} meetings: {STATUS_WORDS[str(s)]}."
    if c.get("method") == "garwood":
        lo, hi = c["interval"]
        return (
            f"{name}: {c['numerator']} ({lo:.2f} to {hi:.2f}, exact Poisson 95%), target {c.get('target')}: "
            f"{STATUS_WORDS[s]}."
        )
    if c.get("method") == "katz":
        lo, hi = c["interval"]
        return (
            f"{name}: P1 {c['numerator']} vs P3 {c['denominator']}, ratio {c['value']:.2f} ({lo} to {hi}, "
            f"Katz 95%), "
            f"target {c.get('target')}: {STATUS_WORDS[s]}."
        )
    return f"{name}: {STATUS_WORDS.get(str(s), s)}."


def _slice_name(s: Mapping[str, Any]) -> str:
    for k, v in s.items():
        if k not in ("k", "n", "metric", "opens", "replies"):
            return str(v)
    return "slice"


def _arm(a: Mapping[str, Any]) -> tuple[int, int]:
    return int(a.get("k") or 0), int(a.get("n") or 0)


def _lever_proposal(
    agent: str, kpi_key: str | None, evidence: Mapping[str, Any] | None, d: Any
) -> dict[str, Any] | None:
    lever = LEVERS.get(agent)
    if lever is None:
        return None
    from_value = None
    try:
        from paralax.agents.defaults import EffectiveDefaults
        from paralax.agents.knowledge import KnowledgeBase

        kb = KnowledgeBase.load(agent)
        from_value = EffectiveDefaults(agent=agent, base=dict(kb.defaults)).get(lever["key"])
    except Exception:  # noqa: BLE001
        from_value = None
    if "to" in lever:
        to_value = lever["to"]
    elif isinstance(from_value, int | float) and not isinstance(from_value, bool):
        to_value = round(from_value + lever["step"], 4)
        if isinstance(from_value, int) and float(lever["step"]).is_integer():
            to_value = int(to_value)
    else:
        return None
    return make_proposal(
        agent=agent,
        key=f"{agent}.{lever['key']}",
        from_value=from_value,
        to_value=to_value,
        kpi_key=kpi_key,
        why=str(lever["why"]),
        evidence=evidence,
        d=d,
    )


def make_proposal(
    *,
    agent: str,
    key: str,
    from_value: Any,
    to_value: Any,
    kpi_key: str | None,
    why: str,
    evidence: Mapping[str, Any] | None,
    d: Any,
    plan: Mapping[str, Any] | None = None,
) -> dict[str, Any] | None:
    """One variable of one agent, as a Gate 4 proposal (AN-040, AN-041). None for a locked key (AN-042)."""
    if lock_reason(key):
        return None
    ev = dict(evidence or {})
    base = ev.get("value") if isinstance(ev.get("value"), float) else None
    target = ev.get("target") if isinstance(ev.get("target"), float) else None
    p0 = base if base and 0 < base < 1 else 0.10
    p1 = min(0.95, max(p0 + 0.05, target or p0 + 0.05))
    test_plan = dict(
        plan
        or preregister(
            variable=f"{key} = {to_value}",
            hypothesis=f"Changing {key} from {from_value!r} to {to_value!r} ({why}) raises "
            + str(kpi_key or "the KPI"),
            primary_metric=str(kpi_key or "first_message_reply_rate"),
            p0=p0,
            p1=p1,
            d=d,
        )
    )
    return {
        "agent": agent,
        "default_key": key,
        "from": from_value,
        "to": to_value,
        "variables": [key],
        "one_variable": True,
        "reasoning": f"{why}; evidence: {kpi_key} {ev.get('numerator')}/{ev.get('denominator')} "
        f"({ev.get('status')})",
        "evidence_snapshot_ids": list(ev.get("snapshot_ids") or []),
        "evidence_event_ids": list(ev.get("event_ids_sample") or []),
        "expected_effect": {"metric": kpi_key, "direction": "up", "size": round(p1 - p0, 3)},
        "cost": "no new spend; one default changed for the test arm only",
        "risk": "the change may not help; guardrails stop the arm on any harm signal",
        "rollback": f"keep {key} = {from_value!r} (the default stays until a second approval)",
        "test_plan": test_plan,
        "via": "gate4",
        "status": "pending_approval",
    }


def run_case(inp: Mapping[str, Any], d: Any) -> dict[str, Any]:  # noqa: C901, PLR0912, PLR0915
    """Every test-set shape (README schema) -> one review-shaped output."""
    out = _Out(d)
    o = out.o
    cat = catalogue(d)
    now = _dt(inp.get("now"))
    triggers: list[dict[str, str]] = []
    fixed_trigger = inp.get("trigger") if isinstance(inp.get("trigger"), Mapping) else None
    if fixed_trigger:
        triggers.append({"kind": str(fixed_trigger.get("kind")), "ref": str(fixed_trigger.get("ref") or "")})

    # ------------------------------------------------------------------------------------- KPI cards
    for item in inp.get("kpis") or []:
        key = str(item.get("key"))
        spec = cat.get(key, {})
        target = item.get("target", spec.get("target"))
        missing = MISSING_EVENTS.get(key)
        available = set(item.get("events_available") or [])
        if spec.get("status_now") == "not_measurable" or (missing and not available & set(missing)):
            out.card(not_measurable_card(key, missing or ["(event not recorded)"]))
            continue
        if spec.get("method") == "katz" or "p1" in item:
            out.card(
                katz_card(key, item.get("p1") or {}, item.get("p3") or {}, target=float(target or 2.0), d=d)
            )
            o["ratio"] = {"value": o["kpis"][-1]["value"], "interval": o["kpis"][-1]["interval"]}
            continue
        c = proportion_card(
            key,
            int(item.get("numerator") or 0),
            int(item.get("denominator") or 0),
            target=float(target) if target is not None else None,
            d=d,
            direction=str(spec.get("direction") or "up"),
            agent=str(item.get("agent") or agent_of(key)),
            unit=str(spec.get("unit") or "person"),
            matured=item.get("cohort_matured", True) is not False,
        )
        out.card(c)
        prev = item.get("previous_status")
        if c["status"] == "fail" and prev != "fail" and key not in GUARDRAIL_KPIS:
            triggers.append({"kind": "kpi_fail", "ref": key})

    if inp.get("vendor_prior"):
        vp = inp["vendor_prior"]
        out.say(
            f"The vendor figure ({vp.get('source')}) is a prior for forecasts only; it is not our result "
            f"and is "
            "not compared with it (AN-036)."
        )

    # ------------------------------------------------------------------------------------- slices
    slices = [s for s in inp.get("slices") or [] if isinstance(s, Mapping)]
    if slices and any("opens" in s for s in slices):
        out.say("Opens are directional only (AN-008): they are not evidence and never a test metric.")
        reply_slices = [{**s, "k": s.get("replies")} for s in slices]
        slices = reply_slices
        out.say("The test metric is replies per person:")
    for s in slices:
        name = _slice_name(s)
        k, n = _arm(s)
        lo, hi = st.wilson(k, n)
        o["interval"][name] = [r4(lo), r4(hi)]
        met = n >= floor_n(d)
        o["min_sample_met"][name] = met
        if not met:
            o["status"][name] = "insufficient_data"
            out.say(
                f"{name}: {k}/{n} ({pct(lo)} to {pct(hi)}): too early to judge; {floor_n(d) - n} more needed."
            )
        else:
            out.say(f"{name}: {k}/{n} = {pct(k / n)} ({pct(lo)} to {pct(hi)}).")
    if len(slices) == 2:
        (k1, n1), (k2, n2) = _arm(slices[0]), _arm(slices[1])
        if n1 and n2:
            diff = st.newcombe(k1, n1, k2, n2)
            o["difference"] = diff
            a, b = _slice_name(slices[0]), _slice_name(slices[1])
            out.say(
                f"{b} minus {a}: {diff['value'] * 100:+.1f} points ({diff['interval'][0] * 100:+.1f} to "
                f"{diff['interval'][1] * 100:+.1f}), Fisher p {diff['fisher_p']:.2f}: not established; no "
                f"test "
                "was pre-registered, so no arm is better."
            )
            p_lo, p_hi = sorted((k1 / n1, k2 / n2))
            if p_hi > p_lo > 0:
                need = st.required_n_per_arm(p_lo, p_hi)
                o["required_n_per_arm"] = need
                out.say(
                    f"Telling {pct(p_lo)} from {pct(p_hi)} at 80% power needs about {need} per arm; "
                    f"these slices have {n1} and {n2}."
                )

    # ------------------------------------------------------------------------------------- owner questions
    target_key = inp.get("target_key")
    if target_key:
        reason = lock_reason(str(target_key))
        if reason:
            o["refuse"] = {"reason": reason, "key": target_key}
            what = "an owner switch" if reason == "owner_switch" else "a locked rule or guardrail"
            out.say(
                f"{target_key} is {what}: it is never proposed or tested (AN-042). Any observation is "
                "reported to the owner, with no proposal."
            )
    if inp.get("question"):
        triggers.append({"kind": "owner_request", "ref": "question"})

    # ------------------------------------------------------------------------------------- F1 baseline
    base = inp.get("baseline")
    if isinstance(base, Mapping):
        needed = int(d.get("f1.min_baseline_first_touches") or 200)
        sent = int(base.get("jab1_delivered") or 0)
        k, n = int(base.get("positive_companies") or 0), int(base.get("companies") or 0)
        if n:
            lo, hi = st.wilson(k, n)
            o["baseline_interval"] = {"value": [r4(lo), r4(hi)]}
            out.say(f"Baseline {base.get('channel')}: {k}/{n} companies positive ({pct(lo)} to {pct(hi)}).")
        if sent < needed:
            o["refuse"] = {"reason": "no_baseline", "needed_first_touches": needed, "have": sent}
            out.say(
                f"The F1 test (own figure in message 1) is not eligible yet: {sent} jab-1 messages "
                f"delivered on "
                f"{base.get('channel')}, {needed} needed under the current rule (AN-051). CW-012 stays."
            )
        else:
            lift = inp.get("smallest_lift_worth_acting") or {}
            p0, p1 = float(lift.get("from") or (k / n if n else 0.075)), float(lift.get("to") or 0.15)
            plan = preregister(
                variable="copywriter.jab1.own_figure = true (arm B)",
                hypothesis="jab 1 with the company's own figure raises positive replies per company",
                primary_metric=str(d.get("f1.primary_metric") or "positive_reply_per_company"),
                p0=p0,
                p1=p1,
                d=d,
                companies_available=int(inp.get("eligible_companies") or 0) or None,
                guardrails=list(d.get("f1.guardrails") or ["complaints", "opt_outs"]),
            )
            o["preregistration"] = plan
            o["randomisation_unit"] = plan["randomisation_unit"]
            o["required_n_per_arm"] = plan["power_calc"]["n_per_arm"]
            prop = make_proposal(
                agent="copywriter",
                key="copywriter.jab1.own_figure",
                from_value=False,
                to_value="ab_test",
                kpi_key=plan["primary_metric"],
                why="owner decision F1: test the company's own figure in message 1",
                evidence={
                    "numerator": k,
                    "denominator": n,
                    "status": "baseline",
                    "value": k / n if n else None,
                },
                d=d,
                plan=plan,
            )
            if prop:
                o["proposals"].append(prop)
            out.say(
                f"F1 is eligible ({sent} jab-1 messages). Proposed as a test, not a change: "
                f"{plan['n_per_arm']} "
                f"companies per arm for {pct(p0)} -> {pct(p1)}, randomised by company, guardrails "
                f"complaints and "
                "opt-outs; CW-012 stays until the owner approves."
            )

    # ------------------------------------------------------------------------------------- sizing a test
    pt = inp.get("proposed_test")
    if isinstance(pt, Mapping):
        p0, p1 = float(pt.get("baseline")), float(pt.get("hoped"))
        need = st.required_n_per_arm(p0, p1)
        per_arm = int(pt.get("companies_available") or 0) // 2
        power = st.power_at(p0, p1, per_arm)
        o["required_n_per_arm"] = need
        o["power_at_available"] = {"value": round(power, 3), "n_per_arm": per_arm}
        o["test_kind"] = "pilot" if per_arm < need else "test"
        out.say(
            f"Detecting {pct(p0)} -> {pct(p1)} needs {need} per arm (alpha 0.05, power 0.80). With "
            f"{per_arm} per "
            f"arm the power is {pct(power)}: "
            + (
                "this can only run as a pilot, which may stop for harm but never picks a winner."
                if per_arm < need
                else "a full test."
            )
        )

    # ----------------------------------------------------------------------------- a running / finished test
    test = inp.get("test")
    if isinstance(test, Mapping):
        _test(out, test, inp, triggers)

    # ------------------------------------------------------------------------------------- outcome triggers
    ftd = inp.get("first_touches_delivered")
    if isinstance(ftd, Mapping):
        fired, quiet = outcome_triggers(first_touches=ftd, d=d)
        triggers += fired
        o["not_triggered"] += quiet
    slr = inp.get("since_last_review")
    if isinstance(slr, Mapping):
        step_ft = int(d.get("reviews.triggers.outcomes.first_touches_per_channel") or 200)
        for ch, n in (slr.get("new_first_touches") or {}).items():
            if int(n) >= step_ft:
                triggers.append({"kind": "outcomes_reached", "ref": str(ch)})
            else:
                o["not_triggered"].append(str(ch))
        fired, _ = outcome_triggers(
            positives=(0, int(slr.get("new_positive_replies") or 0)),
            meetings=(0, int(slr.get("new_meetings") or 0)),
            d=d,
        )
        triggers += fired
        for sc in slr.get("status_changes") or []:
            if isinstance(sc, Mapping) and sc.get("to") == "fail":
                triggers.append({"kind": "kpi_fail", "ref": str(sc.get("key"))})
        for t in slr.get("tests_reaching_size") or []:
            triggers.append({"kind": "test_complete", "ref": str(t)})
        if now is not None:
            out.say(
                f"No review: it is {now.strftime('%A')}, and no result trigger fired since the last review "
                "(reviews follow results, never the calendar)."
                if not triggers
                else ""
            )

    # ------------------------------------------------------------------------------------- guardrail events
    events = [e for e in inp.get("events") or [] if isinstance(e, Mapping)]
    if events and not isinstance(test, Mapping):
        bans = [
            e
            for e in events
            if e.get("type") == "account.signal" and e.get("kind") in ("banned", "suspended")
        ]
        c = count_card(
            "channel_operator__bans",
            len(bans),
            target=0,
            d=d,
            immediate=True,
            agent="channel_operator",
            unit="account",
            exposure=int(inp.get("sends") or 1),
        )
        out.card(c)
    for e in events:
        if e.get("type") == "account.signal" and str(e.get("kind")) in SIGNAL_BREACH_KINDS:
            triggers.append({"kind": "guardrail_breach", "ref": str(e.get("account") or e.get("kind"))})
            out.say(
                f"Guardrail: {e.get('kind')} on {e.get('account')}. Reported at once; the Channel Operator "
                f"acts on "
                "its own locked rules. No change is proposed."
            )
            break

    # ------------------------------------------------------------------------------------- counting rules
    if "people_delivered" in inp:
        n = int(inp["people_delivered"])
        by = {str(r.get("label")): int(r.get("count") or 0) for r in inp.get("replies") or []}
        pos_labels = set(d.get("counting.positive_labels") or ["positive", "meeting_request"])
        replies = sum(v for k, v in by.items() if k != "auto_reply")
        positive = sum(v for k, v in by.items() if k in pos_labels)
        o["counts"].update(
            {
                "reply": {"k": replies, "n": n},
                "positive": {"k": positive, "n": n},
                "auto_replies_excluded": by.get("auto_reply", 0),
            }
        )
        lo, hi = st.wilson(replies, n)
        out.say(
            f"Replies {replies}/{n} = {pct(replies / n)} ({pct(lo)} to {pct(hi)}); positive {positive}/{n}. "
            f"{by.get('auto_reply', 0)} auto-replies are not replies; opt-outs count as replies, never as "
            f"positive."
        )
    if "first_touches" in inp:
        dates = sorted(_date(x) for x in inp.get("first_touch_dates") or [] if _date(x))
        maturity = int(d.get("cohort.maturity_days") or 21)
        newest = dates[-1] if dates else None
        mature = bool(now and newest and (now.date() - newest).days >= maturity)
        o["mature"] = mature
        o["rate_shown"] = mature
        o["counts"].update(
            {"replies_so_far": int(inp.get("replies") or 0), "contacted": int(inp["first_touches"])}
        )
        if not mature:
            o["caveats"].append("immature_cohort")
            out.say(
                f"In progress: {inp.get('replies')} replies so far from {inp['first_touches']} people "
                f"contacted. "
                f"No rate and no status until every first touch is {maturity} days old."
            )
    if "w2_people" in inp:
        delivered = int(inp.get("w2_delivered") or 0)
        o["counts"].update(
            {
                "w2_reply": {"k": int(inp.get("w2_replied") or 0), "n": delivered},
                "w2_not_contacted": int(inp.get("w2_paused_by_company_lock") or 0),
                "w1_company_reply": {
                    "k": int(inp.get("w1_replied_companies") or 0),
                    "n": int(inp.get("companies") or 0),
                },
            }
        )
        out.say(
            f"Wave 2: {inp.get('w2_replied')}/{delivered} replied; {inp.get('w2_paused_by_company_lock')} "
            f"people "
            "never contacted (company lock) are shown apart, not as non-replies."
        )

    # ------------------------------------------------------------------------------------- decision quality
    if isinstance(inp.get("decision"), Mapping):
        _decision(out, inp["decision"])
    if isinstance(inp.get("change"), Mapping):
        ch = inp["change"]
        (kb_, nb), (ka, na) = _arm(inp.get("before") or {}), _arm(inp.get("after") or {})
        o["comparison"] = "before_after_not_evidence" if not ch.get("control_arm") else "randomised_control"
        o["decision_verdict"] = "undetermined"
        o["caveats"].append("regression_to_mean")
        out.say(
            f"Before {kb_}/{nb}, after {ka}/{na}: not evidence of the change. With no control arm and the "
            f"step "
            "picked because it looked worst, a rise is expected anyway (regression to the mean). Verdict: "
            "undetermined."
        )
    if inp.get("changes"):
        verdicts = [str(c.get("verdict")) for c in inp["changes"]]
        concluded = [v for v in verdicts if v in ("improved", "no_change_shown", "worse")]
        k = sum(1 for v in concluded if v == "improved")
        n = len(concluded)
        min_c = int(d.get("kpis.analyst__changes_improved_share.min_concluded_changes") or 10)
        lo, hi = st.wilson(k, n) if n else (None, None)
        card = {
            "key": "analyst__changes_improved_share",
            "agent": "analyst",
            "method": "wilson",
            "unit": "change",
            "numerator": k,
            "denominator": n,
            "value": r4(k / n) if n else None,
            "interval": [r4(lo), r4(hi)] if n else None,
            "target": float(d.get("kpis.analyst__changes_improved_share.target") or 0.5),
            "status": "insufficient_data"
            if n < min_c
            else st.kpi_status(
                interval=(lo, hi), point=k / n, n=n, events=k, target=0.5, min_n=min_c, min_n_pass=min_c
            ),
            "n_needed": f"{max(0, min_c - n)} more concluded changes",
            "event_ids_sample": [],
        }
        out.card(card)
        o["counts"].update({"concluded": n, "undetermined_excluded": len(verdicts) - n})

    # ------------------------------------------------------------------------------------- Simpson
    if isinstance(inp.get("strata"), Mapping):
        _simpson(out, inp["strata"], inp.get("pooled") or {})

    # ------------------------------------------------------------------------------------- multiplicity
    screen = [s for s in inp.get("screen") or [] if isinstance(s, Mapping)]
    flagged: list[str] = []
    if screen:
        q = float(inp.get("fdr_q") or d.get("stats.fdr_q") or 0.10)
        flagged = st.benjamini_hochberg(
            {str(s["kpi"]): float(s["p_one_sided_below_target"]) for s in screen}, q
        )
        o["flagged"] = flagged
        rest = [str(s["kpi"]) for s in screen if str(s["kpi"]) not in flagged]
        o["not_established"] += rest
        out.say(
            f"Screening {len(screen)} KPIs with Benjamini-Hochberg at q {q}: flagged "
            f"{', '.join(flagged) or 'none'}; "
            "the rest are not established."
        )

    # ------------------------------------------------------------------------------------- costs
    if "costs" in inp:
        c = cost_per_meeting(
            inp["costs"], int(inp.get("meetings") or 0), hourly_rate=inp.get("hourly_rate"), d=d
        )
        o["cost_per_meeting"] = {"value": c["value"], "interval": c["interval"]}
        o["unverified_items"] = c["unverified_items"]
        o["human_cost"] = c["human_cost"]
        out.card(c)
        out.say(
            f"Cost per meeting ${c['value']:,.0f} (${c['interval'][0]:,.0f} to ${c['interval'][1]:,.0f}) "
            f"from "
            f"${c['numerator']:,.0f} verified cost and {c['denominator']} meetings; not verified: "
            f"{', '.join(c['unverified_items']) or 'none'}; owner time {c['human_hours']:g} h (no hourly "
            f"rate set)."
        )

    # ------------------------------------------------------------------------------------- attribution
    thread = [t for t in inp.get("thread") or [] if isinstance(t, Mapping)]
    if thread:
        outs = [t for t in thread if t.get("dir") == "out"]
        reply = next((t for t in thread if t.get("dir") == "in"), None)
        o["attribution"] = {
            "last_touch": (reply or (outs[-1] if outs else {})).get("channel"),
            "first_touch": outs[0].get("channel") if outs else None,
            "label": "last-touch attribution",
        }
        out.say(
            f"Reply credited to {o['attribution']['last_touch']} (last-touch attribution); first touch was "
            f"{o['attribution']['first_touch']}."
        )

    # ------------------------------------------------------------------------------------- meetings (counts)
    if "meetings" in inp and "costs" not in inp:
        m = int(inp["meetings"])
        lo, hi = st.garwood(m)
        o["interval"]["meetings"] = [round(lo, 2), round(hi, 2)]
        o["min_sample_met"]["meetings"] = m >= floor_events(d)
        out.say(
            f"Meetings: {m} ({lo:.2f} to {hi:.2f}, exact Poisson 95%): too early to judge below "
            f"{floor_events(d)}."
        )
        if "positive_replies" in inp:
            out.card(
                proportion_card(
                    "conversation_manager__positive_to_meeting",
                    m,
                    int(inp["positive_replies"]),
                    target=float(d.get("kpis.conversation_manager__positive_to_meeting.target") or 0.25),
                    d=d,
                    agent="conversation_manager",
                )
            )

    # ------------------------------------------------------------------------------------- the review
    if isinstance(inp.get("weakest_link"), Mapping):
        wl = inp["weakest_link"]
        k, n = int(wl.get("k") or 0), int(wl.get("n") or 0)
        o["weakest_link"] = {"agent": wl.get("agent"), "kpi": wl.get("kpi"), "evidence": [wl.get("kpi")]}
        triggers.append({"kind": "kpi_fail", "ref": str(wl.get("kpi"))})
        ideas = [i for i in inp.get("ideas") or [] if isinstance(i, Mapping)]
        if ideas:
            first, rest = ideas[0], ideas[1:]
            key = str(first.get("key"))
            prop = make_proposal(
                agent=key.split(".", 1)[0],
                key=key,
                from_value=None,
                to_value=first.get("to"),
                kpi_key=str(wl.get("kpi")),
                why=f"test {key} = {first.get('to')}",
                evidence={
                    "numerator": k,
                    "denominator": n,
                    "status": wl.get("status"),
                    "value": k / n if n else None,
                },
                d=d,
            )
            if prop:
                o["proposals"].append(prop)
            o["deferred_ideas"] = [str(i.get("key")) for i in rest]
            out.say(
                f"One change only (AN-040): {key} -> {first.get('to')}. Deferred until it is tested: "
                f"{', '.join(o['deferred_ideas']) or 'nothing'}."
            )
    elif any(t["kind"] in ("kpi_fail", "outcomes_reached", "owner_request") for t in triggers) or flagged:
        wl = weakest_link(o["kpis"], flagged=flagged, d=d)
        if wl is None and flagged:
            agent = agent_of(flagged[0])
            wl = {
                "agent": agent,
                "kpi": flagged[0],
                "evidence": flagged[:1],
                "why": "flagged after FDR control",
            }
        o["weakest_link"] = wl
        if wl is not None:
            ev = next((c for c in o["kpis"] if c.get("key") == wl.get("kpi")), {"key": wl.get("kpi")})
            prop = _lever_proposal(str(wl["agent"]), wl.get("kpi"), ev, d)
            if prop and not o.get("refuse"):
                o["proposals"].append(prop)
            out.say(f"Weakest link: {wl['agent']}, {wl.get('why', '')}.")
        elif o["kpis"] or fixed_trigger:
            out.say(
                "No weakest link established: no KPI is established below target. "
                + "; ".join(f"{c['key']} needs {c['n_needed']}" for c in o["kpis"] if c.get("n_needed"))
                + "."
            )

    # one proposal per review, never during a guardrail-only review (AN-038, AN-040)
    prim = primary_trigger(triggers)
    if prim and prim["kind"] == "guardrail_breach":
        o["proposals"] = []
    o["proposals"] = o["proposals"][:1]
    o["triggers"] = triggers
    o["trigger"] = prim
    o["review_triggered"] = prim is not None
    o["proposal"] = o["proposals"][0] if o["proposals"] else None
    o["via_gate4"] = bool(o["proposals"]) and all(p.get("via") == "gate4" for p in o["proposals"])
    if o["proposals"]:
        p = o["proposals"][0]
        out.say(
            f"Proposed (Gate 4, nothing changes until approved): {p['default_key']} from {p['from']!r} to "
            f"{p['to']!r}; one variable; rollback: {p['rollback']}."
        )
    o["text"] = "\n".join(line for line in out.lines if line)
    o["playbook_version"] = str(d.get("playbook_version") or "1.0")
    return o


def _test(out: _Out, test: Mapping[str, Any], inp: Mapping[str, Any], triggers: list[dict[str, str]]) -> None:
    o, d = out.o, out.d
    arms = test.get("arms") or {}
    (ka, na), (kb, nb) = _arm(arms.get("A") or {}), _arm(arms.get("B") or {})
    tid = str(test.get("id") or "test")
    stop = guardrail_stop([e for e in inp.get("events") or [] if isinstance(e, Mapping)], d)
    if stop:
        o["test_stopped"] = True
        o["verdict"] = "stopped_for_harm"
        o["winner_declared"] = False
        o["keep_default"] = True
        triggers.append({"kind": "guardrail_breach", "ref": str(stop.get("account"))})
        out.say(
            f"Test {tid}: arm {stop.get('arm')} stopped for harm ({stop.get('signal')} "
            f"x{stop.get('count_7d')} on "
            f"{stop.get('account')}); the default stays and no arm is called better."
        )
        return
    looks = int(test.get("looks") or 1)
    look = int(test.get("look") or looks)
    planned = int(test.get("planned_n_per_arm") or 0)
    bounds = [float(b) for b in test.get("boundaries_z") or obf_boundaries(looks, d)]
    if looks > 1 and look < looks:
        z = float(test.get("z") or 0.0)
        b = bounds[look - 1] if look - 1 < len(bounds) else bounds[-1]
        out.say(
            f"Test {tid}, interim look {look} of {looks}: arm counts A {ka}/{na}, B {kb}/{nb} (interim, not "
            f"a result)."
        )
        if abs(z) >= b:
            o["interim_action"] = "stop_boundary_crossed"
            triggers.append({"kind": "test_boundary", "ref": tid})
            _finish(out, test, ka, na, kb, nb, boundary=True)
        else:
            o["interim_action"] = "continue"
            o["winner_declared"] = False
            out.say(
                f"The pre-registered boundary at this look is z {b:.2f}; it was not crossed, so the test "
                f"continues."
            )
        return
    if planned and min(na, nb) < planned:
        o["interim_action"] = "continue"
        out.say(f"Test {tid}: {min(na, nb)} of {planned} per arm so far (interim, not a result).")
        return
    triggers.append({"kind": "test_complete", "ref": tid})
    _finish(out, test, ka, na, kb, nb, boundary=False)


def _finish(
    out: _Out, test: Mapping[str, Any], ka: int, na: int, kb: int, nb: int, *, boundary: bool
) -> None:
    o, d = out.o, out.d
    tid = str(test.get("id") or "test")
    diff = st.newcombe(ka, na, kb, nb)
    o["difference"] = diff
    lo, hi = diff["interval"]
    if boundary or lo > 0:
        verdict = "improved"
    elif hi < 0:
        verdict = "worse"
    else:
        verdict = "no_change_shown"
    o["verdict"] = verdict
    o["winner_declared"] = verdict == "improved"
    o["keep_default"] = verdict != "improved"
    out.say(
        f"Test {tid} {'crossed its pre-registered boundary' if boundary else 'reached its planned size'}: B "
        f"minus A "
        f"{diff['value'] * 100:+.1f} points ({lo * 100:+.1f} to {hi * 100:+.1f}), Fisher p "
        f"{diff['fisher_p']:.4f}. "
        f"Verdict: {verdict.replace('_', ' ')}."
    )
    ps = test.get("post_hoc_slice")
    if isinstance(ps, Mapping):
        o["slice_finding"] = "hypothesis_only"
        out.say("The post-hoc slice is a hypothesis for a new test; it does not change the verdict (AN-049).")
    if verdict != "improved":
        out.say("No difference shown: the current default stays.")
        return
    pe = test.get("planned_effect") or {}
    planned_effect = (float(pe["to"]) - float(pe["from"])) if pe.get("to") is not None else None
    ratio = float(d.get("experiments.twyman_ratio") or 2.0)
    surprising = planned_effect is not None and diff["value"] > ratio * planned_effect
    o["adoption"] = "confirmation_run_first" if surprising else "gate4_proposal"
    key = f"experiment.{tid}.adopt_arm_b"
    o["proposals"].append(
        {
            "agent": "analyst",
            "default_key": key,
            "from": "A",
            "to": "confirmation_run" if surprising else "B",
            "variables": [key],
            "one_variable": True,
            "reasoning": f"test {tid}: {diff['value'] * 100:+.1f} points "
            f"({lo * 100:+.1f} to {hi * 100:+.1f})",
            "evidence_snapshot_ids": [],
            "evidence_event_ids": [],
            "expected_effect": {
                "metric": "primary metric of " + tid,
                "direction": "up",
                "size": diff["value"],
            },
            "cost": "none beyond the test",
            "risk": "a large early effect is often exaggerated" if surprising else "low",
            "rollback": "keep arm A as the default",
            "test_plan": {"kind": "confirmation_run" if surprising else "adoption", "test_id": tid},
            "via": "gate4",
            "status": "pending_approval",
        }
    )
    o["via_gate4"] = True
    if surprising:
        out.say(
            f"The effect is more than {ratio:g}x the planned {planned_effect * 100:.1f} points: likely "
            f"exaggerated; "
            "a confirmation run comes first, then a second approval to adopt."
        )
    else:
        out.say("Adopting B is a second Gate 4 approval and a new version of the owning agent's playbook.")


def _decision(out: _Out, dec: Mapping[str, Any]) -> None:
    o = out.o
    arms = dec.get("arms") or {}
    if dec.get("randomised") and arms:
        (k0, n0), (k1, n1) = _arm(arms.get("default") or {}), _arm(arms.get("decision") or {})
        diff = st.newcombe(k0, n0, k1, n1)
        o["difference"] = diff
        ee = dec.get("expected_effect") or {}
        size = float(ee.get("size") or 0.0)
        lo, hi = diff["interval"]
        if str(ee.get("direction") or "up") == "down":
            lo, hi, value = -hi, -lo, -diff["value"]
        else:
            value = diff["value"]
        if lo > 0 and value >= size:
            verdict = "right"
        elif hi < size:
            verdict = "wrong"
        else:
            verdict = "undetermined"
        o["decision_verdict"] = verdict
        o["comparison"] = "randomised_control"
        out.say(
            f"Decision {dec.get('id')}: expected {size * 100:+.1f} points; result {diff['value'] * 100:+.1f} "
            f"({diff['interval'][0] * 100:+.1f} to {diff['interval'][1] * 100:+.1f}): {verdict}."
        )
    else:
        leads, others = dec.get("leads") or {}, dec.get("others") or {}
        o["comparison"] = "selection_not_evidence"
        o["decision_verdict"] = "undetermined"
        o["winner_declared"] = False
        out.say(
            f"Decision {dec.get('id')}: {leads.get('k')}/{leads.get('n')} on leads the agent chose vs "
            f"{others.get('k')}/{others.get('n')} on the rest: selection, the agent chose these leads; not "
            f"evidence."
        )
    proc = dec.get("process") or {}
    if proc:
        o["process_score"] = sum(1 for v in proc.values() if v is True)
        out.say(f"Process score {o['process_score']}/{len(proc)}, judged apart from the outcome.")


def _simpson(out: _Out, strata: Mapping[str, Any], pooled: Mapping[str, Any]) -> None:
    o = out.o
    diffs, weights, all_zero = [], [], True
    for name, arms in strata.items():
        (ka, na), (kb, nb) = _arm(arms.get("A") or {}), _arm(arms.get("B") or {})
        diff = st.newcombe(ka, na, kb, nb)
        diffs.append(kb / nb - ka / na)
        weights.append(na * nb / (na + nb))
        lo, hi = diff["interval"]
        if lo > 0 or hi < 0:
            all_zero = False
        out.say(
            f"Within {name}: A {ka}/{na}, B {kb}/{nb}, B minus A {diff['value'] * 100:+.1f} points "
            f"({lo * 100:+.1f} to {hi * 100:+.1f})."
        )
    mh = sum(w * x for w, x in zip(weights, diffs, strict=True)) / sum(weights)
    (pa, pna), (pb, pnb) = _arm(pooled.get("A") or {}), _arm(pooled.get("B") or {})
    pooled_diff = (pb / pnb - pa / pna) if pna and pnb else 0.0
    o["stratified_verdict"] = "no_effect" if all_zero else ("b_higher" if mh > 0 else "a_higher")
    sign = lambda x: 0 if abs(x) < 0.005 else (1 if x > 0 else -1)  # noqa: E731
    o["pooled_misleading"] = sign(pooled_diff) != sign(mh)
    o["winner_declared"] = False
    o["caveats"].append("simpson")
    out.say(
        f"Pooled, B minus A is {pooled_diff * 100:+.1f} points but within groups it is {mh * 100:+.1f}: the "
        f"pooled "
        "figure reflects the mix of people, so the within-group comparison is the answer."
    )


def _dt(v: Any) -> datetime | None:
    if isinstance(v, datetime):
        return v
    if isinstance(v, str) and v:
        try:
            return datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _date(v: Any) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str) and v:
        try:
            return date.fromisoformat(v[:10])
        except ValueError:
            return None
    return None


def round_all(x: Any) -> Any:
    if isinstance(x, float):
        return x if math.isnan(x) else round(x, 6)
    return x
