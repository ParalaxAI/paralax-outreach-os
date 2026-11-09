"""The Qualifier KPI and its recalibration triggers (QL-033 to QL-036). Pure functions.

KPI = positive-reply rate of P1 / positive-reply rate of P3, with a 95% Katz (log) interval; Haldane +0.5 on
every cell when any cell is 0. The difference gets a Newcombe hybrid-score interval.
- insufficient_data: a group below ``calibration.min_contacted_per_group`` contacted, or fewer than
  ``calibration.min_positive_total`` positives in total;
- pass: RR >= target and the lower bound > 1;
- fail: the upper bound < target, or RR < 1 with at least the minimum positives;
- inconclusive: anything else (the report says how many more contacts are needed).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from paralax.agents.market_mapper.stats import wilson_interval, z_for


def katz_rr(a: int, n1: int, c: int, n2: int, *, level: float) -> dict[str, Any]:
    haldane = 0 in (a, c, n1 - a, n2 - c)
    if haldane:
        a_, n1_, c_, n2_ = a + 0.5, n1 + 1.0, c + 0.5, n2 + 1.0
    else:
        a_, n1_, c_, n2_ = float(a), float(n1), float(c), float(n2)
    rr = (a_ / n1_) / (c_ / n2_)
    se = math.sqrt(1 / a_ - 1 / n1_ + 1 / c_ - 1 / n2_)
    z = z_for(level)
    return {"rr": rr, "ci": [rr * math.exp(-z * se), rr * math.exp(z * se)], "haldane": haldane}


def newcombe_difference(a: int, n1: int, c: int, n2: int, *, level: float) -> list[float]:
    p1, p2 = a / n1, c / n2
    l1, u1 = wilson_interval(a, n1, level)
    l2, u2 = wilson_interval(c, n2, level)
    d = p1 - p2
    return [d - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2), d + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)]


def _bump(version: str) -> str:
    parts = [int(x) for x in str(version).lstrip("v").split(".") if x.isdigit()] or [1, 0]
    while len(parts) < 2:
        parts.append(0)
    parts[1] += 1
    return ".".join(str(x) for x in parts[:2])


def sample_size_needed(
    p3_rate: float, contacted_min: int, table: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    if not table:
        return {"per_group": None, "more_per_group": None}
    row = min(table, key=lambda r: abs(float(r["p3"]) - p3_rate))
    need = int(row["n_per_group"])
    return {
        "assumed_p3": row["p3"],
        "assumed_p1": row["p1"],
        "per_group": need,
        "more_per_group": max(0, need - contacted_min),
    }


def evaluate(
    p1: Mapping[str, Any],
    p3: Mapping[str, Any],
    cfg: Any,
    *,
    playbook_version: str,
    signal_lift: Sequence[Mapping[str, Any]] = (),
    handover_reject_rate: float | None = None,
) -> dict[str, Any]:
    """The KPI report and, on a trigger, a one-variable recalibration proposal (as data)."""
    level = float(cfg.get("calibration.ci_level"))
    target = float(cfg.get("calibration.target_ratio"))
    min_group = int(cfg.get("calibration.min_contacted_per_group"))
    min_pos = int(cfg.get("calibration.min_positive_total"))
    lift_min = int(cfg.get("calibration.signal_lift_min_group"))
    reject_max = float(cfg.get("calibration.handover_reject_max"))
    n1, a = int(p1.get("contacted") or 0), int(p1.get("positive_replies", p1.get("positive")) or 0)
    n2, c = int(p3.get("contacted") or 0), int(p3.get("positive_replies", p3.get("positive")) or 0)
    out: dict[str, Any] = {
        "type": "calibration",
        "metric": cfg.get("calibration.metric"),
        "p1": {"contacted": n1, "positive_replies": a},
        "p3": {"contacted": n2, "positive_replies": c},
        "target_ratio": target,
    }
    if n1 <= 0 or n2 <= 0:
        out.update(
            {
                "status": "insufficient_data",
                "rr": None,
                "rr_ci95_katz": None,
                "recalibration_triggered": False,
                "triggers": [],
                "report": {"reason": "no contacts in a group"},
            }
        )
        return out
    k = katz_rr(a, n1, c, n2, level=level)
    rr, (lo, hi) = k["rr"], k["ci"]
    positives = a + c
    if min(n1, n2) < min_group or positives < min_pos:
        status = "insufficient_data"
    elif rr >= target and lo > 1:
        status = "pass"
    elif hi < target or (rr < 1 and positives >= min_pos):
        status = "fail"
    else:
        status = "inconclusive"
    out.update(
        {
            "rate_p1": round(a / n1, 4),
            "rate_p3": round(c / n2, 4),
            "rr": round(rr, 4),
            "rr_ci95_katz": [round(lo, 4), round(hi, 4)],
            "haldane_correction": k["haldane"],
            "difference": round(a / n1 - c / n2, 4),
            "difference_ci95_newcombe": [round(x, 4) for x in newcombe_difference(a, n1, c, n2, level=level)],
            "status": status,
        }
    )
    need = sample_size_needed(c / n2, min(n1, n2), cfg.get("calibration.sample_size_table") or [])
    triggers: list[str] = []
    no_lift: list[str] = []
    if status == "fail":
        triggers.append("kpi_fail")
    for s in signal_lift:
        w, wo = s.get("with") or {}, s.get("without") or {}
        nw, nwo = int(w.get("contacted") or 0), int(wo.get("contacted") or 0)
        if nw >= lift_min and nwo >= lift_min:
            if int(w.get("positive") or 0) / nw <= int(wo.get("positive") or 0) / nwo:
                no_lift.append(str(s.get("signal")))
    if no_lift:
        triggers.append("signal_no_lift")
    if handover_reject_rate is not None and handover_reject_rate > reject_max:
        triggers.append("handover_rejects")
    out["recalibration_triggered"] = bool(triggers)
    out["triggers"] = triggers
    if triggers:
        if no_lift:
            variable, change = f"signal_map.{no_lift[0]}", "demote from hard 2 to a soft +1 trigger"
        elif "kpi_fail" in triggers:
            variable = "priority.hard_if_hard_gte"
            change = (
                f"raise to {int(cfg.get('priority.hard_if_hard_gte')) + 1} (only exact-role evidence is hard)"
            )
        else:
            variable, change = "freshness.job_post_fresh_days", "tighten evidence freshness"
        out["proposal"] = {
            "variables_changed": [variable],
            "variables_changed_count": 1,
            "change": change,
            "current_playbook_version": str(playbook_version),
            "new_playbook_version": _bump(playbook_version),
            "reason": ", ".join(triggers),
        }
    next_step = {
        "pass": "keep the rules; keep measuring",
        "fail": "recalibrate one variable (QL-035) and re-measure on new contacts",
        "inconclusive": f"keep sending: about {need.get('more_per_group')} more contacted per group",
        "insufficient_data": f"keep sending: at least {min_group} contacted per group and {min_pos} "
        "positives",
    }[status]
    out["report"] = {
        "sample_size_needed": need,
        "next_step": next_step,
        "interval_meaning": "the ratio is shown with its 95% interval; a pass needs the whole interval "
        "above 1 and the point at the target",
    }
    return out
