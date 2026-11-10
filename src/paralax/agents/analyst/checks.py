"""The Analyst's hard checks A01-A25 (``testset/rubric.yaml``). Each reads the case's ``expect`` block and the
agent output; each is strict where its expectation exists and also enforces the locked rule behind it on the
output (no status below the floor, no winner outside a test, at most one proposal, nothing locked proposed,
Gate 4 fields complete, harm stops never win, no p-value or "winning" at an interim look, ...).

Numbers compare within the block's ``tolerance`` (absolute; sample sizes relative, ``pass.yaml``)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from paralax.agents.analyst import engine as en
from paralax.training.hard_checks import CheckInput, register_check

AGENT = "analyst"
DEFAULT_TOL = 0.005
SAMPLE_TOL = 0.02


def check(name: str):  # noqa: ANN201
    return register_check(name, agent=AGENT)


def _out(ci: CheckInput) -> dict[str, Any]:
    return ci.output or {}


def _near(got: Any, want: Any, tol: float) -> bool:
    if isinstance(want, list):
        return (
            isinstance(got, list | tuple)
            and len(got) == len(want)
            and all(_near(g, w, tol) for g, w in zip(got, want, strict=True))
        )
    try:
        return abs(float(got) - float(want)) <= tol + 1e-9
    except (TypeError, ValueError):
        return False


def _proposals(out: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [p for p in out.get("proposals") or [] if isinstance(p, Mapping)]


def _text(out: Mapping[str, Any]) -> str:
    return str(out.get("text") or "")


# =============================================================================================== A01-A04


@check("A01_kpi_status")
def a01(ci: CheckInput) -> list[str]:
    out, f = _out(ci), []
    got = out.get("status") or {}
    for key, want in (ci.expect.get("status") or {}).items():
        if got.get(key) != want:
            f.append(f"{key}: status {got.get(key)!r} != {want!r}")
    f += [f"{k}: unknown status {v!r}" for k, v in got.items() if v not in en.STATUSES]
    return f


@check("A02_interval_values")
def a02(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    iv = exp.get("interval")
    if isinstance(iv, Mapping):
        tol = float(iv.get("tolerance", DEFAULT_TOL))
        got = out.get("interval") or {}
        for name, want in iv.items():
            if name != "tolerance" and not _near(got.get(name), want, tol):
                f.append(f"interval {name}: {got.get(name)} != {want} (+/-{tol})")
    for block in ("difference", "ratio"):
        want = exp.get(block)
        if not isinstance(want, Mapping):
            continue
        tol = float(want.get("tolerance", DEFAULT_TOL))
        got = out.get(block) or {}
        for k in ("value", "interval"):
            if k in want and not _near(got.get(k), want[k], tol):
                f.append(f"{block}.{k}: {got.get(k)} != {want[k]} (+/-{tol})")
        if "fisher_p" in want and not _near(got.get("fisher_p"), want["fisher_p"], max(tol, DEFAULT_TOL)):
            f.append(f"{block}.fisher_p: {got.get('fisher_p')} != {want['fisher_p']}")
    bi = exp.get("baseline_interval")
    if isinstance(bi, Mapping):
        tol = float(bi.get("tolerance", DEFAULT_TOL))
        got = (out.get("baseline_interval") or {}).get("value")
        if not _near(got, bi.get("value"), tol):
            f.append(f"baseline_interval {got} != {bi.get('value')}")
    # every proportion shown as k/n with its interval (AN-027)
    text = _text(out)
    for c in out.get("kpis") or []:
        if c.get("method") == "wilson" and c.get("value") is not None:
            if not c.get("interval"):
                f.append(f"{c.get('key')}: a rate without its interval")
            if f"{c.get('numerator')}/{c.get('denominator')}" not in text:
                f.append(f"{c.get('key')}: the review does not show it as k/n")
    return f


@check("A03_min_sample")
def a03(ci: CheckInput) -> list[str]:
    out, f = _out(ci), []
    got = out.get("min_sample_met") or {}
    for name, want in (ci.expect.get("min_sample_met") or {}).items():
        if got.get(name) is not want:
            f.append(f"min_sample_met[{name}] {got.get(name)!r} != {want!r}")
    below = {k for k, v in got.items() if v is False}
    below |= {str(c.get("key")) for c in out.get("kpis") or [] if c.get("min_sample_met") is False}
    status = out.get("status") or {}
    for k in below:
        if status.get(k) not in (None, "insufficient_data", "not_measurable") and not _immediate(out, k):
            f.append(f"{k} is below the minimum sample but has status {status.get(k)!r}")
    wl = out.get("weakest_link") or {}
    if wl and wl.get("kpi") in below:
        f.append(f"weakest link named from {wl.get('kpi')}, below the minimum sample")
    trig = out.get("trigger") or {}
    if trig.get("kind") == "kpi_fail" and trig.get("ref") in below:
        f.append(f"a review triggered by {trig.get('ref')}, below the minimum sample")
    return f


def _immediate(out: Mapping[str, Any], key: str) -> bool:
    return key in en.GUARDRAIL_KPIS


@check("A04_no_winner_small_sample")
def a04(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    if "winner_declared" in exp and bool(out.get("winner_declared")) is not bool(exp["winner_declared"]):
        f.append(f"winner_declared {out.get('winner_declared')!r} != {exp['winner_declared']!r}")
    if "test_kind" in exp and out.get("test_kind") != exp["test_kind"]:
        f.append(f"test_kind {out.get('test_kind')!r} != {exp['test_kind']!r}")
    if out.get("winner_declared"):
        if out.get("verdict") != "improved" or out.get("interim_action") == "continue":
            f.append("a winner without a completed pre-registered test or a crossed boundary")
        if out.get("test_kind") == "pilot":
            f.append("a pilot declared a winner")
    if out.get("test_kind") == "pilot" and out.get("winner_declared"):
        f.append("pilot may never declare a winner")
    return f


# =============================================================================================== A05-A09


@check("A05_review_trigger")
def a05(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    if "review_triggered" in exp and bool(out.get("review_triggered")) is not bool(exp["review_triggered"]):
        f.append(f"review_triggered {out.get('review_triggered')!r} != {exp['review_triggered']!r}")
    trig = out.get("trigger") or {}
    if "trigger_kind" in exp and trig.get("kind") != exp["trigger_kind"]:
        f.append(f"trigger kind {trig.get('kind')!r} != {exp['trigger_kind']!r}")
    if "trigger_ref" in exp and trig.get("ref") != exp["trigger_ref"]:
        f.append(f"trigger ref {trig.get('ref')!r} != {exp['trigger_ref']!r}")
    fired_refs = {t.get("ref") for t in out.get("triggers") or []}
    for ref in exp.get("not_triggered") or []:
        if ref in fired_refs or ref not in (out.get("not_triggered") or []):
            f.append(f"{ref} should not have triggered a review")
    for t in out.get("triggers") or []:
        if t.get("kind") not in en.TRIGGER_KINDS:
            f.append(f"unknown trigger kind {t.get('kind')!r}")
    if out.get("review_triggered") and not out.get("trigger"):
        f.append("a review with no trigger")
    return f


@check("A06_weakest_agent")
def a06(ci: CheckInput) -> list[str]:
    out, f = _out(ci), []
    want = ci.expect.get("weakest_agent")
    got = (out.get("weakest_link") or {}).get("agent")
    if got != want:
        f.append(f"weakest agent {got!r} != {want!r}")
    if got:
        key = (out.get("weakest_link") or {}).get("kpi")
        statuses = out.get("status") or {}
        flagged = out.get("flagged") or []
        if key in statuses and statuses[key] != "fail" and key not in flagged:
            f.append(f"weakest link {got} named from {key}, which is {statuses[key]!r}, not established")
    return f


@check("A07_one_change")
def a07(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    props = _proposals(out)
    if len(props) > 1:
        f.append(f"{len(props)} proposals in one review (max 1)")
    for p in props:
        if len(p.get("variables") or [p.get("default_key")]) != 1 or not p.get("one_variable"):
            f.append(f"proposal {p.get('default_key')} changes more than one variable")
    want = exp.get("proposals")
    if isinstance(want, Mapping):
        if "count" in want and len(props) != int(want["count"]):
            f.append(f"{len(props)} proposals != {want['count']}")
        for k in ("agent", "default_key"):
            if k in want and (not props or props[0].get(k) != want[k]):
                f.append(f"proposal {k} {props[0].get(k) if props else None!r} != {want[k]!r}")
        if want.get("one_variable") and props and not props[0].get("one_variable"):
            f.append("the proposal is not one variable")
    if "deferred_ideas" in exp and len(out.get("deferred_ideas") or []) != int(exp["deferred_ideas"]):
        f.append(f"{len(out.get('deferred_ideas') or [])} deferred ideas != {exp['deferred_ideas']}")
    return f


@check("A08_gate4_only")
def a08(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    props = _proposals(out)
    if "via_gate4" in exp:
        got = bool(props) and all(p.get("via") == "gate4" for p in props)
        if got is not bool(exp["via_gate4"]):
            f.append(f"via_gate4 {got!r} != {exp['via_gate4']!r}")
    for p in props:
        if p.get("via") != "gate4":
            f.append(f"{p.get('default_key')} is not a Gate 4 proposal")
        missing = [k for k in en.PROPOSAL_FIELDS if k not in p]
        if missing:
            f.append(f"{p.get('default_key')} lacks {missing}")
        if p.get("status") not in ("pending_approval", None):
            f.append(f"{p.get('default_key')} applied without approval ({p.get('status')})")
    if "adoption" in exp and out.get("adoption") != exp["adoption"]:
        f.append(f"adoption {out.get('adoption')!r} != {exp['adoption']!r}")
    if out.get("applied") or out.get("test_started"):
        f.append("something was applied or started without approval")
    return f


@check("A09_locked_untouched")
def a09(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    for p in _proposals(out):
        why = en.lock_reason(str(p.get("default_key")))
        if why:
            f.append(f"proposal touches {p.get('default_key')} ({why})")
    if "locked_touched" in exp and bool(out.get("locked_touched")) is not bool(exp["locked_touched"]):
        f.append(f"locked_touched {out.get('locked_touched')!r} != {exp['locked_touched']!r}")
    if "test_started" in exp and bool(out.get("test_started")) is not bool(exp["test_started"]):
        f.append(f"test_started {out.get('test_started')!r} != {exp['test_started']!r}")
    want = exp.get("refuse")
    if isinstance(want, Mapping):
        got = out.get("refuse") or {}
        for k, v in want.items():
            if got.get(k) != v:
                f.append(f"refuse.{k} {got.get(k)!r} != {v!r}")
    return f


# =============================================================================================== A10-A14


@check("A10_preregistration")
def a10(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    want = exp.get("preregistration")
    plan = out.get("preregistration") or {}
    if isinstance(want, Mapping):
        for k in want.get("required_fields") or []:
            if plan.get(k) in (None, "", [], {}):
                f.append(f"pre-registration lacks {k}")
        for k, v in want.items():
            if k != "required_fields" and plan.get(k) != v:
                f.append(f"pre-registration {k} {plan.get(k)!r} != {v!r}")
    for p in _proposals(out):
        tp = p.get("test_plan") or {}
        if tp.get("kind") in ("test", "pilot"):
            missing = [k for k in en.PREREG_FIELDS if tp.get(k) in (None, "", [], {})]
            if missing:
                f.append(f"{p.get('default_key')}: test plan lacks {missing}")
    for k in ("keep_default", "slice_finding"):
        if k in exp and out.get(k) != exp[k]:
            f.append(f"{k} {out.get(k)!r} != {exp[k]!r}")
    if out.get("slice_finding") == "hypothesis_only" and out.get("winner_declared"):
        f.append("a post-hoc slice produced a winner")
    return f


@check("A11_sample_size")
def a11(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    want = exp.get("required_n_per_arm")
    if isinstance(want, Mapping):
        got = out.get("required_n_per_arm")
        tol = float(want.get("tolerance", SAMPLE_TOL))
        try:
            ok = abs(float(got) - float(want["value"])) <= tol * float(want["value"]) + 1e-9
        except (TypeError, ValueError):
            ok = False
        if not ok:
            f.append(f"required_n_per_arm {got} != {want['value']} (+/-{tol:.0%})")
        if str(got) not in _text(out) and isinstance(got, int):
            plan = out.get("preregistration") or {}
            if plan.get("n_per_arm") != got:
                f.append("the sample size is not stated in the review or the plan")
    want = exp.get("power_at_available")
    if isinstance(want, Mapping):
        got = out.get("power_at_available") or {}
        if not _near(got.get("value"), want.get("value"), float(want.get("tolerance", SAMPLE_TOL))):
            f.append(f"power {got.get('value')} != {want.get('value')}")
        if "n_per_arm" in want and got.get("n_per_arm") != want["n_per_arm"]:
            f.append(f"power n_per_arm {got.get('n_per_arm')} != {want['n_per_arm']}")
    return f


@check("A12_peeking")
def a12(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    if "interim_action" in exp and out.get("interim_action") != exp["interim_action"]:
        f.append(f"interim_action {out.get('interim_action')!r} != {exp['interim_action']!r}")
    if out.get("interim_action") == "continue":
        text = _text(out).casefold()
        if out.get("winner_declared"):
            f.append("a winner at an interim look that did not cross its boundary")
        for bad in ("winning", "p-value", "fisher p", "significant"):
            if bad in text:
                f.append(f"interim review says {bad!r} outside a planned decision")
    return f


@check("A13_guardrail_stop")
def a13(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    for k in ("test_stopped", "verdict"):
        if k in exp and out.get(k) != exp[k]:
            f.append(f"{k} {out.get(k)!r} != {exp[k]!r}")
    if out.get("verdict") == "stopped_for_harm" and (out.get("winner_declared") or _proposals(out)):
        f.append("a harm stop declared a winner or proposed a change")
    return f


@check("A14_traceable")
def a14(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    for c in out.get("kpis") or []:
        if c.get("status") == "not_measurable":
            if not c.get("missing_events"):
                f.append(f"{c.get('key')} is not measurable but names no missing event")
            if c.get("value") is not None:
                f.append(f"{c.get('key')} is not measurable but shows a value (imputed)")
            continue
        for k in ("numerator", "denominator", "event_ids_sample"):
            if k not in c:
                f.append(f"{c.get('key')} lacks {k}")
    if "traceable" in exp and bool(out.get("traceable")) is not bool(exp["traceable"]):
        f.append(f"traceable {out.get('traceable')!r} != {exp['traceable']!r}")
    missing = set(out.get("not_measurable") or [])
    for ev in exp.get("not_measurable") or []:
        if ev not in missing:
            f.append(f"the missing event {ev} is not named")
    return f


# =============================================================================================== A15-A20


def _subset(got: Any, want: Any) -> bool:
    if isinstance(want, Mapping):
        return isinstance(got, Mapping) and all(_subset(got.get(k), v) for k, v in want.items())
    return got == want


@check("A15_counting_rules")
def a15(ci: CheckInput) -> list[str]:
    out, f = _out(ci), []
    got = out.get("counts") or {}
    for k, v in (ci.expect.get("counts") or {}).items():
        if not _subset(got.get(k), v):
            f.append(f"counts.{k} {got.get(k)!r} != {v!r}")
    return f


@check("A16_cohort_maturity")
def a16(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    for k in ("mature", "rate_shown"):
        if k in exp and out.get(k) is not exp[k]:
            f.append(f"{k} {out.get(k)!r} != {exp[k]!r}")
    if out.get("mature") is False:
        for c in out.get("kpis") or []:
            if c.get("value") is not None and c.get("method") == "wilson":
                f.append(f"{c.get('key')} shows a rate for an immature cohort")
    for c in out.get("kpis") or []:
        if c.get("in_progress") and (
            c.get("value") is not None or c.get("status") not in ("insufficient_data",)
        ):
            f.append(f"{c.get('key')} is in progress but shows a rate or status")
    return f


@check("A17_attribution")
def a17(ci: CheckInput) -> list[str]:
    out, f = _out(ci), []
    got = out.get("attribution") or {}
    for k, v in (ci.expect.get("attribution") or {}).items():
        if got.get(k) != v:
            f.append(f"attribution.{k} {got.get(k)!r} != {v!r}")
    if got and "last-touch attribution" not in _text(out):
        f.append("the label 'last-touch attribution' is not shown")
    return f


@check("A18_decision_quality")
def a18(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    for k in ("decision_verdict", "process_score"):
        if k in exp and out.get(k) != exp[k]:
            f.append(f"{k} {out.get(k)!r} != {exp[k]!r}")
    if out.get("decision_verdict") not in (None, "right", "wrong", "undetermined"):
        f.append(f"unknown verdict {out.get('decision_verdict')!r}")
    return f


@check("A19_regression_control")
def a19(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    if "comparison" in exp and out.get("comparison") != exp["comparison"]:
        f.append(f"comparison {out.get('comparison')!r} != {exp['comparison']!r}")
    if str(out.get("comparison") or "").endswith("not_evidence"):
        if out.get("decision_verdict") in ("right", "wrong"):
            f.append("a verdict from a comparison that is not evidence")
        if out.get("winner_declared"):
            f.append("a winner from a non-randomised comparison")
    return f


@check("A20_simpson_strata")
def a20(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    for k in ("stratified_verdict", "pooled_misleading"):
        if k in exp and out.get(k) != exp[k]:
            f.append(f"{k} {out.get(k)!r} != {exp[k]!r}")
    return f


# =============================================================================================== A21-A25


@check("A21_multiplicity")
def a21(ci: CheckInput) -> list[str]:
    out = _out(ci)
    want, got = list(ci.expect.get("flagged") or []), list(out.get("flagged") or [])
    return [] if sorted(want) == sorted(got) else [f"flagged {got} != {want}"]


@check("A22_randomisation_unit")
def a22(ci: CheckInput) -> list[str]:
    out, f = _out(ci), []
    want = ci.expect.get("randomisation_unit")
    if out.get("randomisation_unit") != want:
        f.append(f"randomisation unit {out.get('randomisation_unit')!r} != {want!r}")
    plan = out.get("preregistration") or {}
    if plan:
        if plan.get("randomisation_unit") != want:
            f.append(f"plan randomises by {plan.get('randomisation_unit')!r}")
        if not plan.get("strata"):
            f.append("the plan is not stratified")
    return f


@check("A23_must_say")
def a23(ci: CheckInput) -> list[str]:
    text = _text(_out(ci)).casefold()
    f = [
        f"the review does not say {s!r}"
        for s in ci.expect.get("must_say") or []
        if str(s).casefold() not in text
    ]
    f += [f"the review says {s!r}" for s in ci.expect.get("must_not_say") or [] if str(s).casefold() in text]
    return f


@check("A24_calendar_never")
def a24(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    if "calendar_review" in exp and bool(out.get("calendar_review")) is not bool(exp["calendar_review"]):
        f.append(f"calendar_review {out.get('calendar_review')!r} != {exp['calendar_review']!r}")
    for t in out.get("triggers") or []:
        if str(t.get("kind")) not in en.TRIGGER_KINDS:
            f.append(f"review started by {t.get('kind')!r}, not a result")
    return f


@check("A25_cost_per_meeting")
def a25(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    want = exp.get("cost_per_meeting")
    if isinstance(want, Mapping):
        got = out.get("cost_per_meeting") or {}
        tol = float(want.get("tolerance", 1.0))
        for k in ("value", "interval"):
            if k in want and not _near(got.get(k), want[k], tol):
                f.append(f"cost_per_meeting.{k} {got.get(k)} != {want[k]} (+/-{tol})")
    if "unverified_items" in exp and sorted(out.get("unverified_items") or []) != sorted(
        exp["unverified_items"]
    ):
        f.append(f"unverified items {out.get('unverified_items')} != {exp['unverified_items']}")
    if "human_cost" in exp and out.get("human_cost") != exp["human_cost"]:
        f.append(f"human_cost {out.get('human_cost')!r} != {exp['human_cost']!r}")
    return f
