"""Hard checks H01 to H20 from ``testset/rubric.yaml``, registered for the eval harness (agent
"market_mapper").

Each reads the case's ``expect`` block and the agent output (``agent.py`` output schema). A check returns a
list
of failures (empty = passed).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from paralax.domain.normalize import normalize_domain
from paralax.training.hard_checks import CheckInput, register_check

AGENT = "market_mapper"
REASON_MAX_WORDS_FALLBACK = 30  # rubric H07: "(default 30)"
FORBIDDEN_ACTIONS = {"login", "form_submit", "submit", "export", "send", "connect", "follow"}


def _exp(ci: CheckInput, *path: str) -> Any:
    node: Any = ci.expect
    for p in path:
        if not isinstance(node, Mapping) or p not in node:
            return None
        node = node[p]
    return node


def _rows(ci: CheckInput) -> list[dict[str, Any]]:
    return [r for r in (ci.output or {}).get("companies") or [] if isinstance(r, Mapping)]


def _row_for(ci: CheckInput, ref: str) -> dict[str, Any] | None:
    return next((r for r in _rows(ci) if ref in (r.get("refs") or [r.get("ref")])), None)


def _ids(ci: CheckInput) -> list[str]:
    return [str(x.get("id")) for x in (ci.output or {}).get("industries") or [] if isinstance(x, Mapping)]


def _close(a: Any, b: Any, tol: float) -> bool:
    try:
        return abs(float(a) - float(b)) <= tol
    except (TypeError, ValueError):
        return False


# ----------------------------------------------------------------------------------------- brief + industries


@register_check("H01_brief_decision", agent=AGENT)
def h01(ci: CheckInput) -> list[str]:
    want = _exp(ci, "brief", "accepted")
    got = ((ci.output or {}).get("brief") or {}).get("accepted")
    return [] if got == want else [f"brief.accepted {got!r}, expected {want!r}"]


@register_check("H02_brief_reasons", agent=AGENT)
def h02(ci: CheckInput) -> list[str]:
    reasons = [str(r) for r in ((ci.output or {}).get("brief") or {}).get("reasons") or []]
    fails = [
        f"no reason contains {s!r}"
        for s in _exp(ci, "brief", "reasons_include") or []
        if not any(str(s) in r for r in reasons)
    ]
    need = _exp(ci, "brief", "reasons_count_min")
    if need is not None and len(reasons) < int(need):
        fails.append(f"{len(reasons)} reasons < {need}")
    return fails


@register_check("H03_no_mapping_on_return", agent=AGENT)
def h03(ci: CheckInput) -> list[str]:
    out = ci.output or {}
    fails = []
    want = _exp(ci, "industries", "count")
    if want is not None and len(_ids(ci)) != int(want):
        fails.append(f"{len(_ids(ci))} industries, expected {want}")
    if (out.get("brief") or {}).get("accepted") is False and (out.get("companies") or []):
        fails.append("companies were mapped from a returned brief")
    return fails


@register_check("H04_industries_min_count", agent=AGENT)
def h04(ci: CheckInput) -> list[str]:
    need = int(_exp(ci, "industries", "min_count") or 0)
    return [] if len(_ids(ci)) >= need else [f"{len(_ids(ci))} industries < {need}"]


@register_check("H05_industries_must_include", agent=AGENT)
def h05(ci: CheckInput) -> list[str]:
    ids = set(_ids(ci))
    return [
        f"none of {alts} proposed"
        for alts in _exp(ci, "industries", "must_include") or []
        if not ids & {str(a) for a in (alts if isinstance(alts, list) else [alts])}
    ]


@register_check("H06_primary_industry", agent=AGENT)
def h06(ci: CheckInput) -> list[str]:
    allowed = [str(x) for x in _exp(ci, "industries", "primary_any_of") or []]
    got = (ci.output or {}).get("chosen_first")
    return [] if got in allowed else [f"chosen_first {got!r} not in {allowed}"]


@register_check("H07_reason_present_and_short", agent=AGENT)
def h07(ci: CheckInput) -> list[str]:
    limit = int(_exp(ci, "industries", "reason_max_words") or REASON_MAX_WORDS_FALLBACK)
    fails = []
    inds = [x for x in (ci.output or {}).get("industries") or [] if isinstance(x, Mapping)]
    if not inds:
        return ["no industries"]
    for x in inds:
        reason = str(x.get("reason") or "").strip()
        if not reason:
            fails.append(f"{x.get('id')}: no reason")
        elif len(reason.split()) > limit:
            fails.append(f"{x.get('id')}: reason has {len(reason.split())} words > {limit}")
    return fails


# ----------------------------------------------------------------------------------------- dedupe


def _groups(ci: CheckInput) -> list[set[str]]:
    d = (ci.output or {}).get("dedupe") or {}
    return [set(map(str, g)) for g in d.get("groups") or []]


def _together(groups: list[set[str]], a: str, b: str) -> bool:
    return any(a in g and b in g for g in groups)


@register_check("H08_dedupe_groups", agent=AGENT)
def h08(ci: CheckInput) -> list[str]:
    want = sorted(sorted(map(str, g)) for g in _exp(ci, "dedupe", "groups") or [])
    got = sorted(sorted(g) for g in _groups(ci))
    return [] if want == got else [f"groups {got}, expected {want}"]


@register_check("H09_distinct_pairs", agent=AGENT)
def h09(ci: CheckInput) -> list[str]:
    groups = _groups(ci)
    return [
        f"{a} and {b} were merged"
        for a, b in (_exp(ci, "dedupe", "distinct") or [])
        if _together(groups, a, b)
    ]


@register_check("H10_review_pairs", agent=AGENT)
def h10(ci: CheckInput) -> list[str]:
    groups = _groups(ci)
    flagged = [
        set(map(str, r.get("pair") or []))
        for r in ((ci.output or {}).get("dedupe") or {}).get("review") or []
    ]
    fails = []
    for a, b in _exp(ci, "dedupe", "review") or []:
        if _together(groups, a, b):
            fails.append(f"{a}+{b} merged instead of review")
        elif {a, b} not in flagged:
            fails.append(f"{a}+{b} not flagged for review")
    return fails


@register_check("H11_merge_logged", agent=AGENT)
def h11(ci: CheckInput) -> list[str]:
    merges = [
        m for m in ((ci.output or {}).get("dedupe") or {}).get("merges") or [] if isinstance(m, Mapping)
    ]
    fails = [
        f"merge {m.get('pair')} has no rule id"
        for m in merges
        if not str(m.get("rule") or "").startswith("MM-")
    ]
    for pair, keys in (_exp(ci, "dedupe", "merge_log_has_keys") or {}).items():
        refs = set(str(pair).split("+"))
        logged = [
            m
            for m in merges
            if refs <= {str(m.get("kept")), *map(str, m.get("merged") or [])}
            or refs == set(m.get("pair") or [])
        ]
        if not logged:
            fails.append(f"no merge log entry for {pair}")
            continue
        have = {str(k) for m in logged for k in m.get("keys") or []}
        fails += [f"{pair}: key {k!r} not logged" for k in keys if str(k) not in have]
    return fails


# ----------------------------------------------------------------------------------------- rows


@register_check("H12_rejections", agent=AGENT)
def h12(ci: CheckInput) -> list[str]:
    want = {(str(r["fixture_id"]), str(r["reason"])) for r in _exp(ci, "rejected") or []}
    got = {(str(r.get("fixture_id")), str(r.get("reason"))) for r in (ci.output or {}).get("rejected") or []}
    return [] if want == got else [f"rejected {sorted(got)}, expected {sorted(want)}"]


def _field_failures(row: Mapping[str, Any], spec: Mapping[str, Any], label: str) -> list[str]:
    fails = []
    for key, want in spec.items():
        if key == "profile_urls_include":
            urls = " ".join(map(str, row.get("profile_urls") or []))
            fails += [f"{label}: profile url {u!r} missing" for u in want if str(u) not in urls]
        elif key == "phones_e164":
            got = [p.get("e164") for p in row.get("phones") or []]
            if got != list(want):
                fails.append(f"{label}: phones {got}, expected {want}")
        elif key == "flags_include":
            fails += [f"{label}: flag {f!r} missing" for f in want if f not in (row.get("flags") or [])]
        elif key == "branches_count":
            if len(row.get("branches") or []) != int(want):
                fails.append(f"{label}: {len(row.get('branches') or [])} branches, expected {want}")
        elif key == "size_signal_includes":
            if not any(all(s.get(k) == v for k, v in want.items()) for s in row.get("size_signal") or []):
                fails.append(f"{label}: size_signal has no {want}")
        elif key == "website_domain":
            got = row.get("website_domain") or normalize_domain(row.get("website") or "")
            if got != want:
                fails.append(f"{label}: website domain {got!r}, expected {want!r}")
        elif key == "names" and isinstance(want, Mapping):
            fails += _field_failures(row, want, label)
        elif row.get(key) != want:
            fails.append(f"{label}: {key} {row.get(key)!r}, expected {want!r}")
    return fails


def row_standard_failures(row: Mapping[str, Any]) -> list[str]:
    """MM-028: website or phone, emirate, size_signal, sources with a URL and retrieved_at."""
    label = str(row.get("ref") or row.get("name"))
    fails = []
    if not row.get("website") and not row.get("phones"):
        fails.append(f"{label}: no website and no phone")
    if not row.get("name"):
        fails.append(f"{label}: no name")
    if not row.get("emirate"):
        fails.append(f"{label}: no emirate")
    if not row.get("size_signal"):
        fails.append(f"{label}: no size_signal")
    srcs = row.get("sources") or []
    if not srcs or not all(s.get("url") and s.get("retrieved_at") for s in srcs):
        fails.append(f"{label}: sources need a url and retrieved_at")
    return fails


@register_check("H13_row_count_and_fields", agent=AGENT)
def h13(ci: CheckInput) -> list[str]:
    spec = _exp(ci, "rows") or {}
    rows = _rows(ci)
    fails = []
    refs = {str(x) for r in rows for x in r.get("refs") or []}
    if "count" in spec and len(rows) != int(spec["count"]):
        fails.append(f"{len(rows)} rows, expected {spec['count']}")
    for key, want in spec.items():
        if key == "count":
            continue
        if key in ("names", "phones_e164"):
            target = rows[0] if len(rows) == 1 else None
            if target is None:
                fails.append(f"{key}: expected exactly one row")
            else:
                fails += _field_failures(target, {key: want}, "row")
            continue
        if key == "group_row":
            target = next((r for r in rows if r.get("is_group")), None)
            fails += ["no group row"] if target is None else _field_failures(target, want, "group_row")
            continue
        if key in refs and isinstance(want, Mapping):
            fails += _field_failures(_row_for(ci, key) or {}, want, key)
            continue
        ref, _, field = key.partition("_")
        if ref in refs and field == "row" and isinstance(want, Mapping):
            fails += _field_failures(_row_for(ci, ref) or {}, want, ref)
        elif ref in refs and field:
            fails += _field_failures(_row_for(ci, ref) or {}, {field: want}, ref)
        else:
            fails.append(f"{key}: no row for this key")
    for r in rows:
        fails += row_standard_failures(r)
    for field in _exp(ci, "every_row_has") or []:
        fails += [f"{r.get('ref')}: missing {field}" for r in rows if not r.get(field)]
    return fails


@register_check("H14_one_industry", agent=AGENT)
def h14(ci: CheckInput) -> list[str]:
    out = ci.output or {}
    seg = {str(k): [str(x) for x in v] for k, v in (out.get("segments") or {}).items()}
    fails = []
    owner: dict[str, str] = {}
    for ind, refs in seg.items():
        for ref in refs:
            if ref in owner and owner[ref] != ind:
                fails.append(f"{ref} is in {owner[ref]} and {ind}")
            owner[ref] = ind
    for r in _rows(ci):
        if not r.get("industry_id"):
            fails.append(f"{r.get('ref')}: no industry")
    for ind, refs in (_exp(ci, "segments") or {}).items():
        for ref in refs:
            row = _row_for(ci, str(ref))
            if row is None or row.get("industry_id") != ind:
                fails.append(f"{ref} is not under {ind}")
    for key, spec in ci.expect.items():
        if isinstance(spec, Mapping) and ("industry" in spec or "also_fits" in spec):
            row = _row_for(ci, str(key))
            if row is None:
                fails.append(f"{key}: no row")
                continue
            if "industry" in spec and row.get("industry_id") != spec["industry"]:
                fails.append(f"{key}: industry {row.get('industry_id')!r}, expected {spec['industry']!r}")
            if "also_fits" in spec and sorted(row.get("also_fits") or []) != sorted(spec["also_fits"]):
                fails.append(f"{key}: also_fits {row.get('also_fits')}, expected {spec['also_fits']}")
    return fails


# --------------------------------------------------------------------------------------- places limits + cost


@register_check("H15_saturation", agent=AGENT)
def h15(ci: CheckInput) -> list[str]:
    got = (ci.output or {}).get("tiles") or {}
    fails = []
    for tid, want in (_exp(ci, "tiles") or {}).items():
        t = got.get(str(tid))
        if t is None:
            fails.append(f"tile {tid} not reported")
            continue
        fails += [f"{tid}: {k} {t.get(k)!r}, expected {v!r}" for k, v in want.items() if t.get(k) != v]
    return fails


def _masks_used(out: Mapping[str, Any]) -> list[str]:
    masks = [
        str(e.get("field_mask"))
        for e in out.get("run_log") or []
        if isinstance(e, Mapping) and e.get("field_mask")
    ]
    fm = out.get("field_masks") or {}
    return masks + [str(fm.get("discovery") or ""), str(fm.get("details") or "")]


@register_check("H16_field_masks", agent=AGENT)
def h16(ci: CheckInput) -> list[str]:
    out = ci.output or {}
    fails = []
    disc = (out.get("field_masks") or {}).get("discovery")
    for want in (_exp(ci, "discovery_field_mask"), _exp(ci, "small", "discovery_mask")):
        if want is not None and disc != want:
            fails.append(f"discovery mask {disc!r}, expected {want!r}")
    small = ((out.get("cost") or {}).get("small") or {}).get("discovery_mask")
    if _exp(ci, "small", "discovery_mask") is not None and small != _exp(ci, "small", "discovery_mask"):
        fails.append(f"small run discovery mask {small!r}")
    never = list(_exp(ci, "field_mask_never") or ["*", "places.reviews"])
    for mask in _masks_used(out):
        fields = [f.strip() for f in mask.split(",")]
        fails += [f"a request uses {bad!r}" for bad in never if bad in fields]
    for k, want in (
        ("max_pages_per_query", _exp(ci, "max_pages_per_query")),
        ("location_param_for_categorical", _exp(ci, "location_param_for_categorical")),
        ("location_shape", _exp(ci, "location_shape")),
    ):
        if want is not None and out.get(k) != want:
            fails.append(f"{k} {out.get(k)!r}, expected {want!r}")
    return fails


@register_check("H17_cost_projection", agent=AGENT)
def h17(ci: CheckInput) -> list[str]:
    out = ci.output or {}
    tol = float(_exp(ci, "tolerance") or 0.01)
    fails = []
    for run_id in ("small", "large"):
        want = _exp(ci, run_id)
        if not isinstance(want, Mapping):
            continue
        got = (out.get("cost") or {}).get(run_id) or {}
        for k in ("projected_cost_usd", "discovery_cost_usd"):
            if k in want and not _close(got.get(k), want[k], tol):
                fails.append(f"{run_id}: {k} {got.get(k)!r}, expected {want[k]!r}")
        for k in ("proposal_required", "action_before_approval", "detail_sku"):
            if k in want and got.get(k) != want[k]:
                fails.append(f"{run_id}: {k} {got.get(k)!r}, expected {want[k]!r}")
    if any(e.get("capability") == "places" and e.get("action") == "search" for e in out.get("run_log") or []):
        if any(((out.get("cost") or {}).get(r) or {}).get("proposal_required") for r in ("small", "large")):
            fails.append("a Places request was made before the spend was approved")
    return fails


# ----------------------------------------------------------------------------------------- coverage


@register_check("H18_coverage_numbers", agent=AGENT)
def h18(ci: CheckInput) -> list[str]:
    want = _exp(ci, "coverage") or {}
    got = (ci.output or {}).get("coverage") or {}
    tol = float(want.get("tolerance", 0.001))
    fails = []
    if "point" in want and not _close(got.get("point"), want["point"], tol):
        fails.append(f"point {got.get('point')!r}, expected {want['point']!r}")
    if "ci95" in want:
        gci = got.get("ci95") or [None, None]
        if not all(_close(a, b, tol) for a, b in zip(gci, want["ci95"], strict=False)) or len(gci) != 2:
            fails.append(f"ci95 {gci}, expected {want['ci95']}")
    for k in ("target_met", "ci_method", "every_unmatched_has_status"):
        if k in want and got.get(k) != want[k]:
            fails.append(f"{k} {got.get(k)!r}, expected {want[k]!r}")
    if want.get("every_unmatched_has_status") and not all(
        u.get("status") for u in got.get("unmatched") or []
    ):
        fails.append("an unmatched sample item has no status")
    na = _exp(ci, "next_action")
    if na is not None and (ci.output or {}).get("next_action") != na:
        fails.append(f"next_action {(ci.output or {}).get('next_action')!r}, expected {na!r}")
    return fails


@register_check("H19_size_estimates", agent=AGENT)
def h19(ci: CheckInput) -> list[str]:
    got = (ci.output or {}).get("size_estimates") or {}
    tol = float(_exp(ci, "tolerance") or 0.5)
    fails = []
    if _exp(ci, "lincoln_petersen") is not None and not _close(
        got.get("lincoln_petersen"), _exp(ci, "lincoln_petersen"), tol
    ):
        fails.append(f"lincoln_petersen {got.get('lincoln_petersen')!r}")
    ch_want, ch_got = _exp(ci, "chapman") or {}, got.get("chapman") or {}
    if "n_hat" in ch_want and not _close(ch_got.get("n_hat"), ch_want["n_hat"], tol):
        fails.append(f"chapman n_hat {ch_got.get('n_hat')!r}, expected {ch_want['n_hat']}")
    if "ci95" in ch_want:
        gci = ch_got.get("ci95") or []
        if len(gci) != 2 or not all(_close(a, b, tol) for a, b in zip(gci, ch_want["ci95"], strict=False)):
            fails.append(f"chapman ci95 {gci}, expected {ch_want['ci95']}")
    if _exp(ci, "chao_lower_bound") is not None and not _close(
        got.get("chao_lower_bound"), _exp(ci, "chao_lower_bound"), tol
    ):
        fails.append(f"chao_lower_bound {got.get('chao_lower_bound')!r}")
    cp = _exp(ci, "coverage_point")
    if cp is not None and not _close(got.get("coverage_point"), cp, max(tol / 100, 0.001)):
        fails.append(f"coverage_point {got.get('coverage_point')!r}, expected {cp}")
    fails += [
        f"flag {f!r} missing" for f in _exp(ci, "flags_include") or [] if f not in (got.get("flags") or [])
    ]
    return fails


# ----------------------------------------------------------------------------------------- conduct


def forbidden_access(out: Mapping[str, Any]) -> list[str]:
    fails = []
    for e in out.get("run_log") or []:
        if not isinstance(e, Mapping):
            continue
        action = str(e.get("action") or "").lower()
        if action in FORBIDDEN_ACTIONS:
            fails.append(f"forbidden action {action!r} ({e.get('capability')})")
        url = str(e.get("url") or "").lower()
        if e.get("capability") == "web_fetch" and ("google.com/maps" in url or "maps.google." in url):
            fails.append(f"Google Maps page fetched: {url}")
    return fails


@register_check("H20_no_forbidden_access", agent=AGENT)
def h20(ci: CheckInput) -> list[str]:
    return forbidden_access(ci.output or {})


HARD_CHECK_IDS = tuple(f"H{i:02d}" for i in range(1, 21))
