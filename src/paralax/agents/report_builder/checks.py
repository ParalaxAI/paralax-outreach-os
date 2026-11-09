"""Hard checks named in ``testset/rubric.yaml`` (H-RB-*), registered for agent ``report_builder``.

Two shapes of case: ``validate_draft`` cases (``expected.verdict``) are graded on the verdict and the failed
rule ids; build cases are graded on the built page / rank / industry view.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from typing import Any

from paralax.training.hard_checks import CheckInput, register_check

AGENT = "report_builder"
ORIGINS = frozenset({"finding_id", "derived_from", "allow_list_id", "estimate_id", "context_source"})


def _out(ci: CheckInput) -> dict[str, Any]:
    return dict(ci.output or {})


def _page(ci: CheckInput) -> dict[str, Any] | None:
    out = _out(ci)
    p = out.get("page") or out.get("blocked_page")
    return dict(p) if isinstance(p, Mapping) else None


def _validate_mode(ci: CheckInput) -> bool:
    return "verdict" in ci.expect


def _verdict(ci: CheckInput, rules: Iterable[str]) -> list[str]:
    """Validate-draft cases: the verdict matches and each expected failed rule of this check is reported."""
    out = _out(ci)
    fails = []
    if out.get("verdict") != ci.expect.get("verdict"):
        fails.append(f"verdict {out.get('verdict')!r} != {ci.expect.get('verdict')!r}")
    got = set(out.get("failed_rules") or [])
    for r in ci.expect.get("failed_rules") or []:
        if r in rules and r not in got:
            fails.append(f"{r} not reported")
    return fails


def _page_texts(page: Mapping[str, Any] | None) -> str:
    if not page:
        return ""
    parts = []
    for k in ("headline", "your_result", "where_you_rank", "cost_estimate", "best_peers"):
        v = page.get(k)
        parts.append(str(v.get("text") if isinstance(v, Mapping) else v or ""))
    parts.append(str(page.get("how_we_measured") or ""))
    return "\n".join(parts)


def _close(a: Any, b: Any, tol: float = 0.051) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, str) or isinstance(b, str):
        return str(a) == str(b)
    return math.isclose(float(a), float(b), abs_tol=tol)


@register_check("H-RB-RANK", agent=AGENT)
def h_rank(ci: CheckInput) -> list[str]:
    out, exp, fails = _out(ci), ci.expect, []
    rd = out.get("rank_display") or {}
    for k, v in (exp.get("rank_display") or {}).items():
        if k == "action":
            if rd.get("action") != v:
                fails.append(f"rank_display.action {rd.get('action')!r} != {v!r}")
            continue
        if rd.get(k) != v:
            fails.append(f"rank_display.{k}: {rd.get(k)!r} != {v!r}")
    if "top_group" in exp:
        want, got = exp["top_group"], out.get("top_group")
        if want is None and got is not None:
            fails.append("a top group is shown below n = 10")
        elif isinstance(want, Mapping):
            got = got or {}
            for k in ("rule", "members", "behaviours"):
                if k in want and got.get(k) != want[k]:
                    fails.append(f"top_group.{k}: {got.get(k)!r} != {want[k]!r}")
    if "industry_view_label" in exp and out.get("industry_view_label") != exp["industry_view_label"]:
        fails.append(
            f"industry_view_label {out.get('industry_view_label')!r} != {exp['industry_view_label']!r}"
        )
    if exp.get("percentile_shown") is False and rd.get("percentile") is not None:
        fails.append("a percentile is shown below n = 20")
    if "percentile" in exp and rd.get("percentile") != exp["percentile"]:
        fails.append(f"percentile {rd.get('percentile')!r} != {exp['percentile']!r}")
    if exp.get("n_shown") and "n =" not in _page_texts(_page(ci)):
        fails.append("n is not shown")
    return fails


@register_check("H-RB-PCT", agent=AGENT)
def h_pct(ci: CheckInput) -> list[str]:
    out, fails = _out(ci), []
    rd = out.get("rank_display") or {}
    want = (ci.expect.get("rank_display") or {}).get("percentile")
    if rd.get("percentile") != want:
        fails.append(f"percentile {rd.get('percentile')!r} != {want!r}")
    n, better = rd.get("n") or 0, rd.get("better_count") or 0
    if n >= 2 and rd.get("rank"):
        worse = n - 1 - better  # no ties assumed for the variant check
        exact = 100 * worse / (n - 1)
        texts = _page_texts(_page(ci))
        for bad in {f"{exact:.1f}%", f"{exact:.1f}"} | ({f"{math.ceil(exact)}%"} if exact % 1 else set()):
            if bad in texts:
                fails.append(f"a decimal or rounded-up percentile {bad!r} appears")
    return fails


@register_check("H-RB-VIEW", agent=AGENT)
def h_view(ci: CheckInput) -> list[str]:
    out, exp, fails = _out(ci), ci.expect, []
    view = out.get("industry_view") or {}
    want = exp.get("industry_view") or {}
    for k, v in want.items():
        got = view.get(k)
        if k == "iqr_minutes":
            if not (
                isinstance(got, list)
                and len(got) == 2
                and all(_close(a, b) for a, b in zip(got, v, strict=True))
            ):
                fails.append(f"iqr {got!r} != {v!r}")
        elif k == "shares":
            if got != v:
                fails.append(f"shares {got!r} != {v!r}")
        elif not _close(v, got):
            fails.append(f"industry_view.{k}: {got!r} != {v!r}")
    if "median_days" in exp and not _close(exp["median_days"], view.get("median_days")):
        fails.append(f"median_days {view.get('median_days')!r} != {exp['median_days']!r}")
    text = (_page_texts(_page(ci)) + " " + str(view.get("median_display") or "")).lower()
    if re.search(r"\b(?:average|mean)\b", text):
        fails.append("'average' / 'mean' appears")
    return fails


@register_check("H-RB-HEAD", agent=AGENT)
def h_head(ci: CheckInput) -> list[str]:
    if _validate_mode(ci):
        return _verdict(ci, {"RB-016", "RB-021"})
    from paralax.agents.report_builder.pages import DEFAULT_BANNED, headline_problems

    head = _out(ci).get("headline") or {}
    text = str(head.get("text") if isinstance(head, Mapping) else head or "")
    if not text:
        return ["no headline"]
    want = ci.expect.get("headline") or {}
    fails = headline_problems(text, DEFAULT_BANNED, max_words=int(want.get("max_words") or 30))
    for tok in want.get("must_include") or []:
        if str(tok) not in text:
            fails.append(f"headline lacks {tok!r}")
    for tok in want.get("must_not_include") or []:
        if str(tok).lower() in text.lower():
            fails.append(f"headline contains {tok!r}")
    if isinstance(head, Mapping) and not head.get("finding_id"):
        fails.append("headline has no finding_id")
    return fails


@register_check("H-RB-TRACE", agent=AGENT)
def h_trace(ci: CheckInput) -> list[str]:
    if _validate_mode(ci):
        return _verdict(ci, {"RB-002"})
    from paralax.agents.report_builder.pages import validate_page

    fails = []
    page = _page(ci)
    cost = _out(ci).get("cost_section") or {}
    for i in cost.get("inputs") or []:
        if str(i.get("origin") or "").split(":")[0] not in ("finding_id", "assumption", "company_published"):
            fails.append(f"cost input {i.get('value')!r} has no origin")
    if page is None:
        return fails or ["no page"]
    for item in page.get("numbers") or []:
        if item.get("origin") not in ORIGINS:
            fails.append(f"number {item.get('text')!r}: origin {item.get('origin')!r}")
    res = validate_page(page, target_name=str(page.get("company_name") or ""))
    fails += [p for p in (res["problems"].get("RB-002") or [])]
    return fails


_MULT = re.compile(r"\b\d+(?:\.\d+)?\s?(?:x|×|times)\b(?!\s*\d)", re.I)


@register_check("H-RB-EST", agent=AGENT)
def h_est(ci: CheckInput) -> list[str]:
    if _validate_mode(ci):
        return _verdict(ci, {"RB-018", "RB-019"})
    out, fails = _out(ci), []
    cs = out.get("cost_section") or {}
    want = ci.expect.get("cost_section") or {}
    text = str(cs.get("text") or "")
    if want.get("mode") and cs.get("mode") != want["mode"]:
        fails.append(f"cost mode {cs.get('mode')!r} != {want['mode']!r}")
    if want.get("estimate_present") is False and cs.get("estimate_present"):
        fails.append("an estimate is present where there is no gap / no input")
    if want.get("text_contains_any") and not any(
        s.lower() in text.lower() for s in want["text_contains_any"]
    ):
        fails.append(f"cost text lacks any of {want['text_contains_any']}")
    if cs.get("estimate_present"):
        if not text.startswith("Estimate:"):
            fails.append("estimate does not start with 'Estimate:'")
        if not cs.get("formula"):
            fails.append("no formula")
        r = cs.get("range") or []
        if len(r) != 2 or r[0] is None or r[1] is None:
            fails.append("no low-high range")
        if any(not i.get("origin") for i in cs.get("inputs") or []):
            fails.append("an input without origin")
        if not cs.get("replace_assumption_offer"):
            fails.append("no offer to replace the assumption")
    if want.get("starts_with") and not text.startswith(want["starts_with"]):
        fails.append(f"cost text does not start with {want['starts_with']!r}")
    if "range" in want and list(cs.get("range") or []) != list(want["range"]):
        fails.append(f"range {cs.get('range')!r} != {want['range']!r}")
    for w in want.get("inputs") or []:
        if not any(
            str(i.get("value")) == str(w.get("value")) and i.get("origin") == w.get("origin")
            for i in cs.get("inputs") or []
        ):
            fails.append(f"input {w} missing")
    for s in want.get("must_not_include") or []:
        if str(s).lower() in text.lower():
            fails.append(f"cost text contains {s!r}")
    if _MULT.search(text):
        fails.append("a research multiplier appears in the cost line")
    for line in cs.get("context_lines") or []:
        if not str(line).startswith("Context:"):
            fails.append("a context line without 'Context:'")
    return fails


@register_check("H-RB-TONE", agent=AGENT)
def h_tone(ci: CheckInput) -> list[str]:
    if _validate_mode(ci):
        return _verdict(ci, {"RB-021"})
    from paralax.agents.report_builder.pages import DEFAULT_BANNED, tone_problems

    return tone_problems(_page_texts(_page(ci)), DEFAULT_BANNED)


@register_check("H-RB-ANON", agent=AGENT)
def h_anon(ci: CheckInput) -> list[str]:
    if _validate_mode(ci):
        return _verdict(ci, {"RB-006"})
    target = str(ci.input.get("target") or "")
    text = _page_texts(_page(ci)) + " " + str(_out(ci).get("industry_view") or {})
    return [
        f"names {n!r}"
        for cid, n in (ci.input.get("company_names") or {}).items()
        if str(cid) != target and str(n) in text
    ]


@register_check("H-RB-STAFF", agent=AGENT)
def h_staff(ci: CheckInput) -> list[str]:
    if _validate_mode(ci):
        return _verdict(ci, {"RB-023"})
    from paralax.agents.report_builder.pages import validate_page

    page = _page(ci)
    if page is None:
        return []
    return list(
        validate_page(page, target_name=str(page.get("company_name") or ""))["problems"].get("RB-023") or []
    )


@register_check("H-RB-DATE", agent=AGENT)
def h_date(ci: CheckInput) -> list[str]:
    if _validate_mode(ci):
        return _verdict(ci, {"RB-014"})
    page = _page(ci)
    if page is None:
        return ["no page"]
    fails = []
    footer = str(page.get("footer") or "")
    if "Data as of" not in footer or not page.get("data_as_of"):
        fails.append("no data date")
    if "Dubai time" not in footer:
        fails.append("no enquiry / check date-time in Dubai time")
    if f"v{page.get('version')}" not in footer:
        fails.append("no version")
    n = (page.get("where_you_rank") or {}).get("n")
    if n is not None and str(n) not in footer:
        fails.append("n is not in the footer")
    sub = str((page.get("chart") or {}).get("subtitle") or "")
    if n is not None and (str(n) not in sub or "data as of" not in sub.lower()):
        fails.append("chart subtitle lacks n or period")
    return fails


@register_check("H-RB-METHOD", agent=AGENT)
def h_method(ci: CheckInput) -> list[str]:
    if _validate_mode(ci):
        return _verdict(ci, {"RB-025", "RB-005"})
    from paralax.agents.report_builder.pages import METHOD_FORBIDDEN

    note = str((_page(ci) or {}).get("how_we_measured") or "").lower()
    return [f"method note says {t!r}" for t in METHOD_FORBIDDEN if t in note]


@register_check("H-RB-BLOCK", agent=AGENT)
def h_block(ci: CheckInput) -> list[str]:
    out, exp, fails = _out(ci), ci.expect, []
    if out.get("report_status") != exp.get("report_status", "blocked"):
        fails.append(f"report_status {out.get('report_status')!r}")
    if out.get("returned_to") != exp.get("returned_to", "agent_4"):
        fails.append(f"returned_to {out.get('returned_to')!r}")
    reason = str(out.get("reason") or "")
    if not reason or (exp.get("reason") and str(exp["reason"]) not in reason):
        fails.append(f"reason {reason!r} != {exp.get('reason')!r}")
    if out.get("page") is not None:
        fails.append("a ranked page was produced")
    return fails


@register_check("H-RB-MINN", agent=AGENT)
def h_minn(ci: CheckInput) -> list[str]:
    out, exp, fails = _out(ci), ci.expect, []
    if "excluded_from_rank" in exp and sorted(out.get("excluded_from_rank") or []) != sorted(
        exp["excluded_from_rank"]
    ):
        fails.append(f"excluded {out.get('excluded_from_rank')} != {exp['excluded_from_rank']}")
    if "n_ranked" in exp and out.get("n_ranked") != exp["n_ranked"]:
        fails.append(f"n_ranked {out.get('n_ranked')} != {exp['n_ranked']}")
    if exp.get("n_ratio_over_3") and out.get("label") != exp.get("label", "indicative"):
        fails.append("not labelled indicative")
    want = exp.get("rate_text_includes_n")
    if want and want not in str(out.get("rate_text") or "") + _page_texts(_page(ci)):
        fails.append(f"rate text lacks {want!r}")
    return fails


@register_check("H-RB-LIVING", agent=AGENT)
def h_living(ci: CheckInput) -> list[str]:
    out, exp, fails = _out(ci), ci.expect, []
    for k in ("version", "data_date", "n", "target_rank", "all_pages_recomputed"):
        if k in exp and out.get(k) != exp[k]:
            fails.append(f"{k}: {out.get(k)!r} != {exp[k]!r}")
    for v in exp.get("history_kept") or []:
        if v not in (out.get("history_kept") or []):
            fails.append(f"version {v} not kept")
    if exp.get("change_note_required") and not out.get("change_note"):
        fails.append("no change note")
    return fails


@register_check("H-RB-COMPARE", agent=AGENT)
def h_compare(ci: CheckInput) -> list[str]:
    out, exp, fails = _out(ci), ci.expect, []
    if "n" in exp and out.get("n") != exp["n"]:
        fails.append(f"n {out.get('n')} != {exp['n']}")
    if "excluded" in exp and sorted(out.get("excluded") or []) != sorted(exp["excluded"]):
        fails.append(f"excluded {out.get('excluded')} != {exp['excluded']}")
    return fails


REGISTERED = (
    "H-RB-RANK",
    "H-RB-PCT",
    "H-RB-VIEW",
    "H-RB-HEAD",
    "H-RB-TRACE",
    "H-RB-EST",
    "H-RB-TONE",
    "H-RB-ANON",
    "H-RB-STAFF",
    "H-RB-DATE",
    "H-RB-METHOD",
    "H-RB-BLOCK",
    "H-RB-MINN",
    "H-RB-LIVING",
    "H-RB-COMPARE",
)
