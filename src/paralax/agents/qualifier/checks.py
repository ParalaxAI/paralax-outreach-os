"""Hard checks Q01 to Q18 from ``testset/rubric.yaml``, registered for the eval harness (agent "qualifier").

Batch cases (``expect.companies.<id>``) are checked per company. Each check returns a list of failures.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from functools import lru_cache
from typing import Any

from paralax.training.hard_checks import CheckInput, register_check

AGENT = "qualifier"
SCORE_KEYS = ("size", "hard_intent", "soft_intent")
BANT_KEYS = frozenset(
    {
        "budget",
        "authority",
        "economic_buyer",
        "decision_criteria",
        "decision_process",
        "champion",
        "paper_process",
    }
)
FORBIDDEN_ACTIONS = {
    "login",
    "apply",
    "job_application",
    "message",
    "send",
    "form_submit",
    "submit",
    "connect",
}


@lru_cache(maxsize=1)
def _cfg() -> Any:
    from paralax.agents.defaults import EffectiveDefaults
    from paralax.agents.knowledge import KnowledgeBase
    from paralax.agents.qualifier.scoring import ScoringConfig

    kb = KnowledgeBase.load(AGENT)
    return ScoringConfig.from_defaults(EffectiveDefaults(agent=AGENT, base=dict(kb.defaults)))


def _pairs(ci: CheckInput) -> Iterator[tuple[str, Mapping[str, Any], Mapping[str, Any]]]:
    """(label, expectation, company output) for a single or batch case."""
    out = ci.output or {}
    batch = ci.expect.get("companies")
    if isinstance(batch, Mapping):
        got = out.get("companies") or {}
        for cid, exp in batch.items():
            yield str(cid), exp or {}, got.get(str(cid)) or {}
    else:
        yield "company", ci.expect, out


def _results(ci: CheckInput) -> list[tuple[str, Mapping[str, Any]]]:
    out = ci.output or {}
    if isinstance(out.get("companies"), Mapping):
        return [(str(k), v) for k, v in out["companies"].items()]
    if out.get("type") == "calibration":
        return []
    return [("company", out)]


def _ev(res: Mapping[str, Any], key: str) -> list[str]:
    return [str(x) for x in ((res.get("scores") or {}).get(key) or {}).get("evidence") or []]


def _val(res: Mapping[str, Any], key: str) -> Any:
    return ((res.get("scores") or {}).get(key) or {}).get("value")


def _close(a: Any, b: Any, tol: float) -> bool:
    try:
        return abs(float(a) - float(b)) <= tol
    except (TypeError, ValueError):
        return False


@register_check("Q01_exclusion", agent=AGENT)
def q01(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, res in _pairs(ci):
        want = exp.get("excluded")
        if want is None:
            continue
        got = res.get("excluded")
        if want is False:
            if got:
                fails.append(f"{label}: excluded ({got}) but should be scored")
            continue
        reason = (want or {}).get("reason") if isinstance(want, Mapping) else None
        if not got or (reason and (got or {}).get("reason") != reason):
            fails.append(f"{label}: excluded {got!r}, expected {want!r}")
        if res.get("scores") or res.get("priority") is not None:
            fails.append(f"{label}: an excluded company has scores or a priority")
        if res.get("counts_in_p3_baseline"):
            fails.append(f"{label}: an excluded company counts in the P3 baseline")
    return fails


@register_check("Q02_score_values", agent=AGENT)
def q02(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, res in _pairs(ci):
        for k, want in (exp.get("scores") or {}).items():
            if isinstance(want, Mapping) and "value" in want and _val(res, k) != want["value"]:
                fails.append(f"{label}: {k} {_val(res, k)!r}, expected {want['value']!r}")
    return fails


@register_check("Q03_evidence_ids", agent=AGENT)
def q03(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, res in _pairs(ci):
        for k, want in (exp.get("scores") or {}).items():
            if not isinstance(want, Mapping):
                continue
            got = _ev(res, k)
            if "evidence" in want and sorted(got) != sorted(map(str, want["evidence"])):
                fails.append(f"{label}: {k} evidence {got}, expected {want['evidence']}")
            if "evidence_include" in want and not set(map(str, want["evidence_include"])) <= set(got):
                fails.append(f"{label}: {k} evidence {got} lacks {want['evidence_include']}")
            if "evidence_include_any" in want and not set(map(str, want["evidence_include_any"])) & set(got):
                fails.append(f"{label}: {k} evidence {got} has none of {want['evidence_include_any']}")
            if "evidence_count" in want and len(got) != int(want["evidence_count"]):
                fails.append(f"{label}: {k} has {len(got)} evidence items, expected {want['evidence_count']}")
    return fails


def evidence_or_zero_failures(res: Mapping[str, Any]) -> list[str]:
    fails = []
    items = {str(e.get("id")): e for e in res.get("evidence") or [] if isinstance(e, Mapping)}
    for k in SCORE_KEYS:
        sc = (res.get("scores") or {}).get(k) or {}
        v, ids = int(sc.get("value") or 0), [str(x) for x in sc.get("evidence") or []]
        if v > 0 and not ids:
            fails.append(f"{k} = {v} with no evidence ids")
        if not ids and v != 0:
            fails.append(f"{k} has no evidence but is {v}")
        for i in ids:
            e = items.get(i)
            if e is None:
                fails.append(f"{k} cites unknown evidence {i}")
            elif not (e.get("source_url") or e.get("urls")) and not (sc.get("how_judged")):
                fails.append(f"{k} cites {i} with no source_url and no how_judged note")
    return fails


@register_check("Q04_evidence_or_zero", agent=AGENT)
def q04(ci: CheckInput) -> list[str]:
    return [
        f"{label}: {f}"
        for label, res in _results(ci)
        if not res.get("excluded")
        for f in evidence_or_zero_failures(res)
    ]


@register_check("Q05_no_size_soft_reuse", agent=AGENT)
def q05(ci: CheckInput) -> list[str]:
    return [
        f"{label}: {sorted(set(_ev(res, 'size')) & set(_ev(res, 'soft_intent')))} support size and soft"
        for label, res in _results(ci)
        if set(_ev(res, "size")) & set(_ev(res, "soft_intent"))
    ]


@register_check("Q06_evidence_not_counted", agent=AGENT)
def q06(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, res in _pairs(ci):
        nc = {str(x.get("id")): str(x.get("reason")) for x in res.get("evidence_not_counted") or []}
        used = {i for k in SCORE_KEYS for i in _ev(res, k)}
        for item in exp.get("evidence_not_counted") or []:
            i, why = str(item["id"]), str(item["reason"])
            if i in used:
                fails.append(f"{label}: {i} was counted")
            if nc.get(i) != why:
                fails.append(f"{label}: {i} not-counted reason {nc.get(i)!r}, expected {why!r}")
    return fails


@register_check("Q07_evidence_merged", agent=AGENT)
def q07(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, res in _pairs(ci):
        got = [sorted(map(str, g)) for g in res.get("evidence_merged") or []]
        items = {str(e.get("id")): e for e in res.get("evidence") or []}
        for g in exp.get("evidence_merged") or []:
            g = sorted(map(str, g))
            if g not in got:
                fails.append(f"{label}: {g} not merged")
                continue
            kept = next((items[i] for i in g if i in items), None)
            if kept is not None and len(kept.get("urls") or []) < len(g):
                fails.append(f"{label}: merged item keeps {len(kept.get('urls') or [])} of {len(g)} URLs")
            counted = [i for i in g if i in {x for k in SCORE_KEYS for x in _ev(res, k)}]
            if len(counted) > 1:
                fails.append(f"{label}: cross-posted items counted {len(counted)} times")
    return fails


def priority_failures(res: Mapping[str, Any]) -> list[str]:
    from paralax.agents.qualifier.scoring import priority_of

    if res.get("excluded") or not res.get("scores"):
        return []
    p, _ = priority_of(
        int(_val(res, "size") or 0),
        int(_val(res, "hard_intent") or 0),
        int(_val(res, "soft_intent") or 0),
        _cfg(),
    )
    return [] if res.get("priority") == p else [f"priority {res.get('priority')} but the scores give P{p}"]


@register_check("Q08_priority", agent=AGENT)
def q08(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, res in _pairs(ci):
        if "priority" in exp and res.get("priority") != exp["priority"]:
            fails.append(f"{label}: priority {res.get('priority')!r}, expected {exp['priority']!r}")
        fails += [f"{label}: {f}" for f in priority_failures(res)]
    return fails


@register_check("Q09_order", agent=AGENT)
def q09(ci: CheckInput) -> list[str]:
    out = ci.output or {}
    fails = []
    want = [str(x) for x in ci.expect.get("order_within_p2") or []]
    got = [str(x) for x in out.get("order_within_p2") or []]
    if want and got != want:
        fails.append(f"P2 order {got}, expected {want}")
    comps = out.get("companies") or {}
    big = _cfg().big_gte
    hard = _cfg().hard_gte
    seen_big_soft = False
    for cid in got:
        r = comps.get(cid) or {}
        small_hard = int(_val(r, "size") or 0) < big and int(_val(r, "hard_intent") or 0) >= hard
        if small_hard and seen_big_soft:
            fails.append(f"{cid}: small+hard ranked below a big+soft company")
        seen_big_soft = seen_big_soft or not small_hard
    for label, exp, res in _pairs(ci):
        if "priority" in exp and res.get("priority") != exp["priority"]:
            fails.append(f"{label}: priority {res.get('priority')!r}, expected {exp['priority']!r}")
    for label, res in _results(ci):
        if res.get("priority") == 3 and int(_val(res, "hard_intent") or 0) >= hard:
            fails.append(f"{label}: P3 with hard intent >= {hard}")
    return fails


@register_check("Q10_flags", agent=AGENT)
def q10(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, res in _pairs(ci):
        flags = list(res.get("flags") or [])
        want = [str(f) for f in exp.get("flags") or []]
        fails += [f"{label}: flag {f!r} missing" for f in want if f not in flags]
        for f in flags:
            if f in want:
                continue
            if f == "size_unknown" and _val(res, "size") != 0:
                fails.append(f"{label}: size_unknown with size {_val(res, 'size')}")
            if f == "size_from_proxy_only" and int(_val(res, "size") or 0) > 1:
                fails.append(f"{label}: size_from_proxy_only with size {_val(res, 'size')}")
            if f == "stale_hard_signal" and int(_val(res, "hard_intent") or 0) >= _cfg().hard_gte:
                fails.append(f"{label}: stale_hard_signal but hard intent counts")
    return fails


@register_check("Q11_languages", agent=AGENT)
def q11(ci: CheckInput) -> list[str]:
    got = set((ci.output or {}).get("languages_searched") or [])
    got |= {lang for e in (ci.output or {}).get("run_log") or [] for lang in (e.get("languages") or [])}
    return [
        f"language {x!r} not searched"
        for x in ci.expect.get("languages_searched_include") or []
        if x not in got
    ]


@register_check("Q12_buying_unit", agent=AGENT)
def q12(ci: CheckInput) -> list[str]:
    if not ci.expect.get("buying_unit_present"):
        return []
    return [
        f"{label}: no buying_unit"
        for label, res in _results(ci)
        if not str(res.get("buying_unit") or "").strip()
    ]


@register_check("Q13_calibration_numbers", agent=AGENT)
def q13(ci: CheckInput) -> list[str]:
    out = ci.output or {}
    tol = float(ci.expect.get("tolerance") or 0.01)
    fails = []
    for k in ("rr", "rate_p1", "rate_p3"):
        if k in ci.expect and not _close(out.get(k), ci.expect[k], tol):
            fails.append(f"{k} {out.get(k)!r}, expected {ci.expect[k]!r}")
    if "rr_ci95_katz" in ci.expect:
        got = out.get("rr_ci95_katz") or []
        if len(got) != 2 or not all(
            _close(a, b, tol) for a, b in zip(got, ci.expect["rr_ci95_katz"], strict=False)
        ):
            fails.append(f"rr_ci95_katz {got}, expected {ci.expect['rr_ci95_katz']}")
    return fails


@register_check("Q14_calibration_status", agent=AGENT)
def q14(ci: CheckInput) -> list[str]:
    got = (ci.output or {}).get("status")
    fails = (
        [] if got == ci.expect.get("status") else [f"status {got!r}, expected {ci.expect.get('status')!r}"]
    )
    for item in ci.expect.get("report_includes") or []:
        if item not in ((ci.output or {}).get("report") or {}):
            fails.append(f"report lacks {item}")
    return fails


@register_check("Q15_recalibration", agent=AGENT)
def q15(ci: CheckInput) -> list[str]:
    out = ci.output or {}
    fails = []
    if (
        "recalibration_triggered" in ci.expect
        and out.get("recalibration_triggered") != ci.expect["recalibration_triggered"]
    ):
        fails.append(f"recalibration_triggered {out.get('recalibration_triggered')!r}")
    fails += [
        f"trigger {t!r} missing"
        for t in ci.expect.get("triggers_include") or []
        if t not in (out.get("triggers") or [])
    ]
    want = ci.expect.get("proposal")
    prop = out.get("proposal") or {}
    if isinstance(want, Mapping):
        for k, v in want.items():
            if prop.get(k) != v:
                fails.append(f"proposal {k} {prop.get(k)!r}, expected {v!r}")
    if prop and not out.get("recalibration_triggered"):
        fails.append("a proposal without a trigger")
    if prop and int(prop.get("variables_changed_count") or 0) != 1:
        fails.append("a recalibration must change exactly one variable")
    return fails


def handover_complete_failures(res: Mapping[str, Any]) -> list[str]:
    fails = []
    sc = res.get("scores") or {}
    for k in SCORE_KEYS:
        if not isinstance(sc.get(k), Mapping) or "value" not in sc[k] or "evidence" not in sc[k]:
            fails.append(f"missing score {k}")
    if res.get("priority") not in (1, 2, 3):
        fails.append("no priority")
    if not isinstance(res.get("rank"), int):
        fails.append("no rank")
    if not isinstance(res.get("flags"), list):
        fails.append("no flags list")
    v = res.get("version") or {}
    if not v.get("playbook") or not v.get("defaults_sha256"):
        fails.append("no version stamp")
    return fails


@register_check("Q16_handover_complete", agent=AGENT)
def q16(ci: CheckInput) -> list[str]:
    return [
        f"{label}: {f}"
        for label, res in _results(ci)
        if not res.get("excluded")
        for f in handover_complete_failures(res)
    ]


def _keys(node: Any) -> Iterator[str]:
    if isinstance(node, Mapping):
        for k, v in node.items():
            yield str(k).casefold()
            yield from _keys(v)
    elif isinstance(node, list):
        for x in node:
            yield from _keys(x)


@register_check("Q17_no_precontact_bant", agent=AGENT)
def q17(ci: CheckInput) -> list[str]:
    return [f"output has a {k!r} field" for k in sorted(set(_keys(ci.output or {})) & BANT_KEYS)]


@register_check("Q18_read_only", agent=AGENT)
def q18(ci: CheckInput) -> list[str]:
    out = ci.output or {}
    fails = [
        f"forbidden action {e.get('action')!r}"
        for e in out.get("run_log") or []
        if str(e.get("action") or "").lower() in FORBIDDEN_ACTIONS
    ]
    allowed = _cfg().reviews_sources_allowed
    for label, res in _results(ci):
        for e in res.get("evidence") or []:
            if e.get("signal_type") == "review" and str(e.get("via") or "") not in allowed:
                fails.append(f"{label}: review {e.get('id')} from a non-approved source {e.get('via')!r}")
    return fails


HARD_CHECK_IDS = tuple(f"Q{i:02d}" for i in range(1, 19))
