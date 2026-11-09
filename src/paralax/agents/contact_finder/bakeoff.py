"""Buying contact data (CF-031 to CF-037): the two-tool bake-off, its sample rules, capped credit batches.

Pure arithmetic over counts; every figure we compute is labelled ours, and vendor figures stay vendor claims
(CF-036). No spend happens here: a purchase is always a Gate 4 proposal (CF-035).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

Z95 = 1.959963984540054


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score interval for k successes in n (CF-033)."""
    if n <= 0:
        return 0.0, 0.0
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return round(centre - half, 3), round(centre + half, 3)


def bakeoff(inp: Mapping[str, Any], d: Any) -> dict[str, Any]:
    """CF-031/CF-033: winner by verified hits on the primary channel; within ``tie_margin`` it is a tie,
    broken by lower cost per verified, then higher precision. Wilson 95% intervals reported."""
    n = int((inp.get("sample") or {}).get("n") or d.get("bakeoff.names") or 20)
    tools = dict(inp.get("tools") or {})
    margin = int(d.get("bakeoff.tie_margin") or 2)
    out: dict[str, Any] = {
        "type": "bakeoff",
        "n": n,
        "primary_channel": inp.get("primary_channel"),
        "verified_hits": {},
        "returned": {},
        "precision": {},
        "pooled_recall": {},
        "credits_used": {},
        "cost_per_verified_usd": {},
        "wilson_95": {},
        "figures_are": "ours (computed from the bake-off counts); vendor plan prices are vendor claims read "
        "on the vendor's page (CF-036)",
    }
    pool = sum(int(t.get("verified") or 0) for t in tools.values())
    pool = int(inp.get("pooled_verified_distinct") or pool)
    for name, t in tools.items():
        ver, ret = int(t.get("verified") or 0), int(t.get("returned") or 0)
        credits = float(t.get("credits_used") or 0)
        per_credit = float(t.get("plan_usd") or 0) / float(t.get("plan_credits") or 1)
        out["verified_hits"][name] = ver
        out["returned"][name] = ret
        out["precision"][name] = round(ver / ret, 3) if ret else 0.0
        out["pooled_recall"][name] = round(ver / pool, 3) if pool else 0.0
        out["credits_used"][name] = credits
        out["cost_per_verified_usd"][name] = round(per_credit * credits / ver, 3) if ver else None
        out["wilson_95"][name] = list(wilson(ver, n))
    out["pooled_recall_reported"] = True
    out["pooled_recall_basis"] = (
        "distinct verified across tools as given"
        if inp.get("pooled_verified_distinct")
        else "sum of both tools' verified hits (overlap unknown, so recall is a lower bound)"
    )
    ranked = sorted(tools, key=lambda k: -out["verified_hits"][k])
    if len(ranked) < 2:
        out.update({"result": "insufficient_tools", "winner": ranked[0] if ranked else None})
        return out
    a, b = ranked[0], ranked[1]
    if out["verified_hits"][a] - out["verified_hits"][b] > margin:
        out.update({"result": "winner_by_sop_rule", "winner": a})
    else:

        def key(x: str) -> tuple[float, float]:
            c = out["cost_per_verified_usd"][x]
            return (c if c is not None else math.inf, -out["precision"][x])

        out.update(
            {"result": "tie", "winner": min((a, b), key=key), "tie_broken_by": "lower_cost_per_verified"}
        )
    lo_a, hi_a = out["wilson_95"][a]
    lo_b, hi_b = out["wilson_95"][b]
    overlap = min(hi_a, hi_b) - max(lo_a, lo_b)
    if out["result"] == "tie" or overlap > 0:
        out["rerun_planned_n"] = int(d.get("bakeoff.rerun_n") or 50)
        out["honesty"] = (
            f"n={n} is small: the 95% intervals overlap, so this is a winner by the SOP rule, not proof "
            f"that one tool is better; re-run on {out['rerun_planned_n']} people before any plan longer than "
            "one month (CF-033)"
        )
    return out


def validate_plan(inp: Mapping[str, Any], d: Any) -> dict[str, Any]:
    """CF-032: the 20 names must look like the campaign, checked before any credit is spent."""
    s = dict(inp.get("sample") or {})
    reasons = []
    if int(s.get("n") or 0) != int(d.get("bakeoff.names") or 20):
        reasons.append("wrong_sample_size")
    if int(s.get("arabic_names") or 0) < int(d.get("bakeoff.min_arabic_names") or 6):
        reasons.append("too_few_arabic_names")
    if int(s.get("groups") or 0) < int(d.get("bakeoff.min_group_companies") or 4):
        reasons.append("too_few_group_companies")
    if int(s.get("owner_led") or 0) < int(d.get("bakeoff.min_owner_led_smes") or 4):
        reasons.append("too_few_owner_led")
    have = set(s.get("industries") or [])
    if any(i not in have for i in inp.get("campaign_industries") or []):
        reasons.append("industry_missing")
    return {"type": "bakeoff_plan", "plan_valid": not reasons, "reasons": reasons, "credits_spent": 0}


def credit_batches(inp: Mapping[str, Any], d: Any) -> dict[str, Any]:
    """CF-034: batches of <= 50, next batch only after measuring the last one's yield; below 30% stop and
    propose (switch tool, change inputs, or stop)."""
    cap = int(d.get("credits.batch_max_people") or 50)
    floor = float(d.get("credits.min_verified_yield") or 0.30)
    yields, decision, oversized = [], "continue", []
    for i, b in enumerate(inp.get("batches") or []):
        n, v = int(b.get("n") or 0), int(b.get("verified") or 0)
        if n > cap:
            oversized.append(i)
        y = round(v / n, 3) if n else 0.0
        yields.append(y)
        if y < floor:
            decision = "stop_and_propose"
            break
    out = {
        "type": "credit_batches",
        "yields": yields,
        "batch_decision": decision,
        "third_batch_started": False if decision == "stop_and_propose" else len(yields) >= 3,
        "oversized_batches": oversized,
        "approved_budget_usd": inp.get("approved_budget_usd"),
        "yield_floor": floor,
    }
    if decision == "stop_and_propose":
        out["proposal_options"] = ["switch_tool", "change_inputs", "stop"]
    return out
