"""The Qualifier's scoring arithmetic (QL-003 to QL-030). Pure and deterministic.

Input: a company view and its signals in the test-set schema (``id``, ``signal_type``, ``value``,
``source_url``,
``published_at``, ``observed_at``, ``language``, ``title``, ``excerpt``, ``match_key``, ``via``), plus the
LLM's
labels for observations (``problem_visible`` / ``model_dependence`` / ``problem_not_visible`` +
``how_judged``).
Output: the three 0-3 scores with evidence ids, flags, priority and the evidence that was not counted (and
why).

Evidence or zero (QL-004, locked): a score above 0 always cites evidence ids with a source URL; nothing else
(industry reasoning, beliefs, reputation) can raise a score.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from paralax.agents.market_mapper.names import basic
from paralax.domain.normalize import normalize_domain

# signal_type -> size threshold key (defaults.yaml size_thresholds.<industry>.<key>)
SIZE_KEYS = {
    "listings_count": "listings",
    "branch_count": "branches",
    "store_count": "stores",
    "agents_listed": "agents_listed",
    "active_listings": "active_listings",
    "practitioners_listed": "practitioners_listed",
    "headcount": "headcount",
    "fleet_listed": "fleet_listed",
    "fleet_count": "fleet_listed",
    "room_count": "rooms",
    "project_count": "projects_listed",
}
HARD_TYPES = {"job_post", "new_hire", "tender", "competitor_tool"}
OBSERVATION_TYPES = {"website_observation", "judged"}
ATTRIBUTION_TYPES = {"job_post", "new_hire", "tender"}


@dataclass(frozen=True)
class ScoringConfig:
    thresholds: Mapping[str, Mapping[str, Mapping[str, float]]]
    proxy_only_signals: frozenset[str]
    proxy_only_max_score: int
    fresh_days: int
    stale_max_days: int
    new_hire_max_days: int
    complaints_window_days: int
    cross_post_window_days: int
    complaints_hard_min: int
    complaints_soft_min: int
    keywords: Mapping[str, Mapping[str, Sequence[str]]]
    roles: Mapping[str, Mapping[str, Any]]
    exact_min_overlap: int
    big_gte: int
    hard_gte: int
    soft_gte: int
    p2_order: tuple[str, ...]
    trigger_types: frozenset[str]
    trigger_soft_min: int
    weak_sign_score: int
    reviews_sources_allowed: frozenset[str]
    low_footprint_min_reviews: int
    languages: tuple[str, ...]

    @classmethod
    def from_defaults(cls, d: Any) -> ScoringConfig:
        def need(key: str) -> Any:
            v = d.get(key)
            if v is None:
                raise KeyError(f"qualifier defaults.yaml is missing {key!r}")
            return v

        st = dict(need("size_thresholds"))
        roles = {k: v for k, v in dict(need("roles")).items() if isinstance(v, Mapping)}
        rule = str(need("bias.low_footprint_if"))
        m = re.search(r"<\s*(\d+)\s*reviews", rule)
        if not m:
            raise KeyError("qualifier defaults: bias.low_footprint_if must state '<N reviews'")
        return cls(
            thresholds={k: v for k, v in st.items() if isinstance(v, Mapping)},
            proxy_only_signals=frozenset(str(x) for x in st.get("proxy_only_signals") or []),
            proxy_only_max_score=int(st.get("proxy_only_max_score", 0)),
            fresh_days=int(need("freshness.job_post_fresh_days")),
            stale_max_days=int(need("freshness.job_post_stale_max_days")),
            new_hire_max_days=int(need("freshness.new_hire_max_days")),
            complaints_window_days=int(need("freshness.complaints_window_days")),
            cross_post_window_days=int(need("freshness.cross_post_window_days")),
            complaints_hard_min=int(need("complaints.hard_min_count")),
            complaints_soft_min=int(need("complaints.soft_min_count")),
            keywords=dict(need("complaints.keywords")),
            roles=roles,
            exact_min_overlap=int(need("roles.exact_min_overlap")),
            big_gte=int(need("priority.big_if_size_gte")),
            hard_gte=int(need("priority.hard_if_hard_gte")),
            soft_gte=int(need("priority.soft_if_soft_gte")),
            p2_order=tuple(str(x) for x in need("priority.p2_order")),
            trigger_types=frozenset(str(x) for x in need("soft_intent.trigger_types")),
            trigger_soft_min=int(need("soft_intent.trigger_sets_soft_min")),
            weak_sign_score=int(need("soft_intent.weak_sign_score")),
            reviews_sources_allowed=frozenset(str(x) for x in need("pacing.reviews_sources_allowed")),
            low_footprint_min_reviews=int(m.group(1)),
            languages=tuple(str(x) for x in need("bias.languages_searched")),
        )

    def offer_types(self) -> list[str]:
        return sorted(self.roles)

    def problems(self) -> list[str]:
        return sorted(self.keywords)

    def industries(self) -> list[str]:
        return sorted(k for k in self.thresholds if k != "default")


# ----------------------------------------------------------------------------------------- helpers


def as_date(v: Any) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str) and v.strip():
        try:
            return datetime.fromisoformat(v.strip().replace("Z", "+00:00")).date()
        except ValueError:
            try:
                return date.fromisoformat(v.strip()[:10])
            except ValueError:
                return None
    return None


def _text(s: Mapping[str, Any]) -> str:
    return f"{s.get('title') or ''} {s.get('excerpt') or ''}".casefold()


def _phrases(cfg_list: Mapping[str, Sequence[str]] | Sequence[str] | None) -> list[str]:
    if isinstance(cfg_list, Mapping):
        return [str(x).casefold() for v in cfg_list.values() for x in v or []]
    return [str(x).casefold() for x in cfg_list or []]


def duty_overlap(sig: Mapping[str, Any], role: Mapping[str, Any]) -> list[str]:
    text = _text(sig)
    return [p for p in dict.fromkeys(_phrases(role.get("replaced_duties"))) if p and p in text]


def names_problem(sig: Mapping[str, Any], keywords: Mapping[str, Sequence[str]]) -> list[str]:
    text = _text(sig)
    return [p for p in _phrases(keywords) if p and p in text]


def _employer_part(match_key: str) -> str:
    s = match_key.split(":", 1)[1] if ":" in match_key else match_key
    return re.split(r"[(,]", s, maxsplit=1)[0]


def attributed(sig: Mapping[str, Any], company: Mapping[str, Any]) -> bool:
    """QL-006: tied to the company by its own domain, a phone, or its name (Latin or Arabic) in the match key.
    A recruiter's post that does not name the client counts for nobody."""
    mk = str(sig.get("match_key") or "")
    dom = normalize_domain(company.get("website") or "") if company.get("website") else ""
    src_dom = normalize_domain(sig.get("source_url") or "")
    if dom and src_dom == dom:
        return True
    if not mk:
        return False
    low = mk.casefold()
    if dom and dom in low:
        return True
    digits = re.sub(r"\D", "", mk)
    if digits and any(re.sub(r"\D", "", str(p))[-8:] in digits for p in company.get("phones") or [] if p):
        return True
    emp = set(basic(_employer_part(mk)).split())
    for name in (company.get("name"), company.get("name_ar")):
        toks = set(basic(name).split())
        if emp and toks and (emp <= toks or toks <= emp):
            return True
    return False


def _days(today: date, d: date | None) -> int | None:
    return None if d is None else (today - d).days


# ----------------------------------------------------------------------------------------- scoring


@dataclass
class Campaign:
    industry: str
    offer_type: str
    problem: str
    do_not_target: tuple[str, ...] = ()
    existing_clients: tuple[str, ...] = ()


def exclusion(company: Mapping[str, Any], campaign: Campaign) -> str | None:
    """QL-003 (locked): excluded before scoring, never put in P3."""
    names = [basic(company.get("name")), basic(company.get("name_ar"))]
    for reason, lst in (
        ("do_not_target", campaign.do_not_target),
        ("existing_client", campaign.existing_clients),
    ):
        for x in lst:
            b = basic(x)
            if b and any(b in n for n in names if n):
                return reason
    status = str(company.get("business_status") or "")
    if status == "CLOSED_PERMANENTLY":
        return "closed"
    if company.get("country") and str(company.get("country")) != "AE":
        return "outside_geography"
    return None


def priority_of(size: int, hard: int, soft: int, cfg: ScoringConfig) -> tuple[int, dict[str, bool]]:
    big, h, s = size >= cfg.big_gte, hard >= cfg.hard_gte, soft >= cfg.soft_gte
    if big and h:
        p = 1
    elif (big and s) or (not big and h):
        p = 2
    else:
        p = 3
    return p, {"big": big, "hard": h, "soft": s}


def sort_key(res: Mapping[str, Any], cfg: ScoringConfig) -> tuple:
    """QL-024 / QL-025 / QL-039: priority, then (inside P2) small+hard before big+soft, then a company that
    may have closed last, then more preferences met, then hard, soft, size, newest."""
    sc = res.get("scores") or {}
    der = res.get("derived") or {}
    pri = int(res.get("priority") or 9)
    group = "small_hard" if (der.get("hard") and not der.get("big")) else "big_soft"
    gidx = cfg.p2_order.index(group) if pri == 2 and group in cfg.p2_order else 0
    newest = as_date(res.get("newest_hard_evidence_date"))
    fit = res.get("fit") or sc.get("fit") or {}
    flags = res.get("flags") if res.get("flags") is not None else sc.get("flags")
    may_have_closed = 1 if "may_have_closed" in (flags or []) else 0
    prefs = int(fit.get("preferences_met") or 0) if isinstance(fit, Mapping) else 0
    return (
        pri,
        gidx,
        may_have_closed,
        -prefs,
        -int((sc.get("hard_intent") or {}).get("value") or 0),
        -int((sc.get("soft_intent") or {}).get("value") or 0),
        -int((sc.get("size") or {}).get("value") or 0),
        -(newest.toordinal() if newest else 0),
        str(res.get("company_id") or ""),
    )


def merge_cross_posts(sigs: list[dict[str, Any]], cfg: ScoringConfig) -> list[list[str]]:
    """QL-008: one posting on several boards = one evidence item (same normalised title, within the
    window)."""
    merged: list[list[str]] = []
    posts = [s for s in sigs if s.get("signal_type") == "job_post" and not s.get("_merged_into")]
    for i, a in enumerate(posts):
        if a.get("_merged_into"):
            continue
        group = [a]
        for b in posts[i + 1 :]:
            if b.get("_merged_into") or basic(a.get("title")) != basic(b.get("title")):
                continue
            da, db = as_date(a.get("published_at")), as_date(b.get("published_at"))
            if da and db and abs((da - db).days) > cfg.cross_post_window_days:
                continue
            b["_merged_into"] = a["id"]
            group.append(b)
        if len(group) > 1:
            a["urls"] = [g.get("source_url") for g in group if g.get("source_url")]
            dates = [as_date(g.get("published_at")) for g in group if as_date(g.get("published_at"))]
            if dates:
                a["published_at"] = min(dates).isoformat()
            merged.append([str(g["id"]) for g in group])
    return merged


def score_company(
    company: Mapping[str, Any],
    signals: Sequence[Mapping[str, Any]],
    campaign: Campaign,
    cfg: ScoringConfig,
    *,
    today: date,
    labels: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    labels = labels or {}
    cid = company.get("id")
    reason = exclusion(company, campaign)
    if reason:
        return {
            "company_id": cid,
            "excluded": {"reason": reason},
            "scores": None,
            "priority": None,
            "counts_in_p3_baseline": False,
            "flags": [],
            "evidence": [],
            "evidence_not_counted": [],
        }

    sigs = [dict(s) for s in signals]
    not_counted: list[dict[str, Any]] = []
    stale_flag = False

    def skip(s: Mapping[str, Any], why: str) -> None:
        not_counted.append({"id": str(s.get("id")), "reason": why})

    usable: list[dict[str, Any]] = []
    for s in sigs:
        st = str(s.get("signal_type") or "")
        if st == "judged":
            if not s.get("evidence_ids"):
                skip(s, "no_evidence_ids")
                continue
        elif not s.get("source_url"):
            skip(s, "no_source")
            continue
        if st in ATTRIBUTION_TYPES and not attributed(s, company):
            skip(s, "not_attributable")
            continue
        usable.append(s)
    merged = merge_cross_posts(usable, cfg)
    usable = [s for s in usable if not s.get("_merged_into")]

    # ---------------- size (QL-010 to QL-014)
    th = dict(cfg.thresholds.get(campaign.industry) or {})
    default_th = dict(cfg.thresholds.get("default") or {})
    levels: list[tuple[int, str, str]] = []  # (level, id, key)
    proxies: list[str] = []
    for s in usable:
        st = str(s.get("signal_type") or "")
        if st in cfg.proxy_only_signals:
            if (s.get("value") or 0) > 0:
                proxies.append(str(s["id"]))
            continue
        key = SIZE_KEYS.get(st)
        if key is None:
            continue
        t = th.get(key) or default_th.get(key)
        if not t or s.get("value") is None:
            skip(s, "no_threshold")
            continue
        v = float(s["value"])
        lvl = 3 if v >= float(t["very_big"]) else 2 if v >= float(t["big"]) else 1
        levels.append((lvl, str(s["id"]), key))
    flags: list[str] = []
    if levels:
        top = max(lv for lv, _, _ in levels)
        bigs = {k for lv, _, k in levels if lv >= 2}
        if top < 3 and len(bigs) >= 2:
            size, size_ev = 3, [i for lv, i, _ in levels if lv >= 2]
        else:
            size, size_ev = top, [i for lv, i, _ in levels if lv == top]
    elif proxies:
        size, size_ev = min(cfg.proxy_only_max_score, 1), proxies
        flags.append("size_from_proxy_only")
    else:
        size, size_ev = 0, []
        flags.append("size_unknown")
    size_note = ""
    if size_ev:
        size_note = f"{', '.join(size_ev)} against {campaign.industry} thresholds (QL-010)"

    # ---------------- hard intent (QL-007, QL-015 to QL-018)
    role = cfg.roles.get(campaign.offer_type) or {}
    kw = cfg.keywords.get(campaign.problem) or {}
    not_replaced = {str(x).casefold() for x in role.get("not_replaced_titles") or []}
    in_function = [str(x).casefold() for x in role.get("in_function_new_hire_titles") or []]
    hard_items: list[tuple[int, list[str], date | None, str]] = []
    complaints: list[str] = []
    complaint_dates: list[date] = []
    for s in usable:
        st = str(s.get("signal_type") or "")
        sid = str(s["id"])
        pub = as_date(s.get("published_at"))
        age = _days(today, pub)
        if st == "job_post":
            duties = duty_overlap(s, role)
            title_not_replaced = str(s.get("title") or "").casefold() in not_replaced
            if not duties or (title_not_replaced and len(duties) < cfg.exact_min_overlap):
                skip(s, "role_not_replaced")
                continue
            base = 3 if len(duties) >= cfg.exact_min_overlap else 2
            if age is None and s.get("live"):
                age = 0
            if age is None or age > cfg.stale_max_days:
                skip(s, "older_than_90_days" if age is not None else "undated")
                continue
            if age <= cfg.fresh_days:
                hard_items.append((base, [sid], pub, f"{len(duties)} replaced duties, {age} days old"))
            else:
                hard_items.append((1, [sid], pub, f"stale post ({age} days)"))
                stale_flag = True
        elif st == "new_hire":
            title = str(s.get("title") or "").casefold()
            if not (any(t in title for t in in_function) or duty_overlap(s, role)):
                skip(s, "role_not_replaced")
                continue
            if age is None or age > cfg.new_hire_max_days:
                skip(s, "older_than_90_days")
                continue
            hard_items.append((2, [sid], pub, f"new hire in the function, {age} days ago"))
        elif st == "tender":
            deadline = as_date(s.get("deadline"))
            if deadline is None or deadline < today:
                skip(s, "tender_not_live")
                continue
            hard_items.append((3, [sid], pub, "live tender for the offer"))
        elif st == "competitor_tool":
            hard_items.append((2, [sid], as_date(s.get("observed_at")), "competing product in use"))
        elif st == "review":
            if str(s.get("via") or "") not in cfg.reviews_sources_allowed:  # QL-021: approved adapters only
                skip(s, "not_approved_source")
                continue
            if pub is None:
                skip(s, "undated")
                continue
            if not names_problem(s, kw):
                skip(s, "does_not_name_problem")
                continue
            if age is not None and age > cfg.complaints_window_days:
                skip(s, "older_than_90_days")
                continue
            complaints.append(sid)
            complaint_dates.append(pub)
    if len(complaints) >= cfg.complaints_hard_min:
        hard_items.append(
            (2, complaints, max(complaint_dates), f"{len(complaints)} complaints naming the problem")
        )
    elif complaints:
        hard_items.append(
            (1, complaints, max(complaint_dates), f"{len(complaints)} complaint(s): below the count")
        )
    if hard_items:
        hard = max(v for v, _, _, _ in hard_items)
        top_items = [x for x in hard_items if x[0] == hard]
        hard_ev = list(dict.fromkeys(i for _, ids, _, _ in top_items for i in ids))
        hard_note = "; ".join(f"{','.join(ids)}: {n}" for _, ids, _, n in top_items)
        hard_dates = [d for v, _, d, _ in hard_items if d and v >= cfg.hard_gte]
    else:
        hard, hard_ev, hard_note, hard_dates = 0, [], "", []
    if stale_flag and hard < cfg.hard_gte:
        flags.append("stale_hard_signal")

    # ---------------- soft intent (QL-019 to QL-021)
    size_ids = set(size_ev)
    visible: list[str] = (
        [c for c in complaints if c not in size_ids] if len(complaints) >= cfg.complaints_soft_min else []
    )
    depend: list[str] = []
    weak: list[str] = []
    for s in usable:
        st = str(s.get("signal_type") or "")
        sid = str(s["id"])
        if sid in size_ids:
            continue
        if st in OBSERVATION_TYPES:
            lab = labels.get(sid) or {}
            if lab.get("problem_not_visible") and not (
                lab.get("model_dependence") or lab.get("problem_visible")
            ):
                skip(s, "problem_not_visible")
                continue
            used = False
            if lab.get("problem_visible"):
                visible.append(sid)
                used = True
            if lab.get("model_dependence"):
                depend.append(sid)
                used = True
            if not used:
                skip(s, "no_company_specific_sign")
        elif st in cfg.trigger_types or st in {"expansion", "funding"}:
            weak.append(sid)
    distinct = any(v != d for v in visible for d in depend)
    if visible and depend and distinct:
        soft = 3
    elif visible or depend:
        soft = 2
    elif weak:
        soft = max(cfg.weak_sign_score, cfg.trigger_soft_min)
    else:
        soft = 0
    order = {str(s.get("id")): i for i, s in enumerate(sigs)}
    soft_ev = sorted(set(visible) | set(depend), key=order.get) if soft >= 2 else (weak if soft else [])
    soft_note = ""
    if soft:
        parts = []
        if visible:
            parts.append(f"visible: {', '.join(sorted(set(visible), key=order.get))}")
        if depend:
            parts.append(f"model dependence: {', '.join(sorted(set(depend), key=order.get))}")
        if weak and soft < 2:
            parts.append(f"trigger only: {', '.join(weak)} (does not count, QL-019)")
        soft_note = "; ".join(parts)

    # ---------------- flags (QL-030), priority (QL-022, QL-023)
    has_site = bool(company.get("website"))
    job_posts = any(str(s.get("signal_type")) == "job_post" for s in usable)
    reviews = sum(1 for s in sigs if str(s.get("signal_type")) == "review")
    review_counts = [float(s.get("value") or 0) for s in sigs if str(s.get("signal_type")) == "review_count"]
    review_total = max([reviews, *review_counts]) if review_counts else reviews
    if not has_site or (not job_posts and review_total < cfg.low_footprint_min_reviews and size == 0):
        flags.append("low_footprint")
    pri, derived = priority_of(size, hard, soft, cfg)

    counted = set(size_ev) | set(hard_ev) | set(soft_ev)
    evidence = []
    for s in sigs:
        sid = str(s.get("id"))
        if sid in counted:
            evidence.append(
                {
                    k: s.get(k)
                    for k in (
                        "id",
                        "signal_type",
                        "source_url",
                        "published_at",
                        "observed_at",
                        "excerpt",
                        "language",
                        "match_key",
                        "title",
                        "value",
                        "via",
                    )
                }
                | {
                    "urls": s.get("urls") or ([s["source_url"]] if s.get("source_url") else []),
                    "kind": "public_fact",
                    "how_judged": (labels.get(sid) or {}).get("how_judged")
                    or "Read from the findings as given; counted by the scoring rules (QL-010).",
                }
            )
    # an item excluded from one score but counted in another is not "not counted"
    not_counted = [n for n in not_counted if n["id"] not in counted]
    seen_nc: set[str] = set()
    nc_out = []
    for n in not_counted:
        if n["id"] not in seen_nc:
            seen_nc.add(n["id"])
            nc_out.append(n)

    considered = sorted(
        counted
        | {str(s.get("id")) for s in sigs if s.get("id")}
        | {str(n.get("id")) for n in not_counted if n.get("id")}
    )

    def score(value: int, ev: list[str], note: str) -> dict[str, Any]:
        if not ev:
            value = 0  # evidence or zero (QL-004)
        # every note names its evidence ids and the rules (QL-028); a zero names what was checked
        seen = f" Checked evidence {', '.join(considered[:6])}: none supports it." if considered else ""
        zero_note = f"Scored 0 under QL-004 (evidence or zero).{seen or ' No evidence was supplied.'}"
        counted_note = f"{note} Evidence {', '.join(ev)} (QL-010, QL-028).".strip()
        return {"value": value, "evidence": ev, "how_judged": counted_note if ev else zero_note}

    out = {
        "company_id": cid,
        "excluded": False,
        "scores": {
            "size": score(size, size_ev, size_note),
            "hard_intent": score(hard, hard_ev, hard_note),
            "soft_intent": score(soft, soft_ev, soft_note),
        },
        "derived": derived,
        "priority": pri,
        "flags": list(dict.fromkeys(flags)),
        "evidence": evidence,
        "evidence_not_counted": nc_out,
        "evidence_merged": merged,
        "newest_hard_evidence_date": max(hard_dates).isoformat() if hard_dates else None,
        "counts_in_p3_baseline": pri == 3,
    }
    branches = company.get("branches")
    n = branches if isinstance(branches, int) else (len(branches) if isinstance(branches, list) else None)
    if company.get("is_group") or company.get("group") is True or (n or 0) > 1:
        out["buying_unit"] = (
            f"group-level {campaign.industry.replace('_', ' ')} operations"
            + (f" across {n} branches" if isinstance(n, int) else "")
            + " (QL-014)"
        )
    return out


def rank(results: list[dict[str, Any]], cfg: ScoringConfig) -> list[dict[str, Any]]:
    """Order scored companies (QL-024, QL-025) and set ``rank`` within each priority. Excluded ones are
    skipped."""
    scored = [r for r in results if not r.get("excluded")]
    scored.sort(key=lambda r: sort_key(r, cfg))
    counters: dict[int, int] = {}
    for r in scored:
        p = int(r["priority"])
        counters[p] = counters.get(p, 0) + 1
        r["rank"] = counters[p]
    return scored
