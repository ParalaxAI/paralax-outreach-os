"""Build the industry view and one page per company (RB-005 to RB-025), plus the draft validator (RB-028).

Everything on a page is computed from the findings handed in: no number appears that the research did not
measure (RB-001). Every number token is registered with exactly one origin (RB-002): ``finding_id``,
``derived_from``, ``allow_list_id``, ``estimate_id`` or ``context_source``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from paralax.agents.proxy_researcher.working_hours import display_minutes
from paralax.agents.report_builder import stats as st
from paralax.domain.evidence import extract_numbers

PEERS = {
    "used_car_dealers": ("dealer", "dealers", "dealers"),
    "clinics": ("clinic", "clinics", "clinics"),
    "real_estate_brokers": ("broker", "brokers", "brokers"),
    "jewellery_accounting": ("brand", "brands", "jewellery brands"),
    "accounting_firms": ("firm", "firms", "accounting firms"),
}
RANKED_METRICS = (
    "first_human_reply_working_minutes",
    "booking_next_available_days",
    "owner_response_rate",
    "owner_response_days_median",
    "social_enquiry_reply_share",
)
METRIC_PLAIN = {
    "first_human_reply_working_minutes": "First human reply to our enquiry",
    "booking_next_available_days": "Earliest slot shown by online booking",
    "owner_response_rate": "Share of Google reviews answered by the owner",
    "website_check": "How buyers can reach the company on its website (website check only)",
    "owner_response_days_median": "Median days to an owner reply on Google reviews",
    "social_enquiry_reply_share": "Share of public enquiry comments answered",
}
COUNT_VERB = {
    "first_human_reply_working_minutes": "replied faster",
    "booking_next_available_days": "showed an earlier slot",
    "owner_response_rate": "answered a larger share of their reviews",
    "owner_response_days_median": "answered reviews sooner",
    "social_enquiry_reply_share": "answered a larger share of enquiry comments",
}
REVIEW_METRICS = frozenset({"owner_response_rate", "owner_response_days_median"})
PRESENCE_METRICS = ("whatsapp_click_to_chat", "live_chat_widget", "online_booking", "contact_form")
PRESENCE_PLAIN = {
    "whatsapp_click_to_chat": "WhatsApp click-to-chat",
    "live_chat_widget": "a live-chat widget",
    "online_booking": "online booking",
    "contact_form": "a contact form",
}
SCOPE_PHRASES = ("our enquiry", "our buyer enquiry", "our message", "our check", "our count", "our request")
DEFAULT_BANNED = (
    "shocking",
    "shockingly",
    "terrible",
    "awful",
    "embarrassing",
    "failing",
    "failed",
    "fail",
    "worst",
    "pathetic",
    "lazy",
    "ignored you",
    "left them waiting",
    "disaster",
    "unacceptable",
    "ignored",
)
METHOD_FORBIDDEN = ("market research", "research study", "mystery shopping research", "on average")


def possessive(name: str) -> str:
    return f"{name}'" if name.endswith("s") else f"{name}'s"


def peers_label(industry: str) -> tuple[str, str, str]:
    return PEERS.get(industry, ("company", "companies", "companies"))


def fmt_day(d: datetime | None, tz: Any = None) -> str:
    if d is None:
        return ""
    local = d.astimezone(tz) if tz is not None else d
    return f"{local.day} {local.strftime('%b %Y')}"


# --------------------------------------------------------------------------------------------- numbers


@dataclass
class Numbers:
    items: list[dict[str, Any]] = field(default_factory=list)
    labels: list[dict[str, Any]] = field(default_factory=list)  # dates and clocks: not counted numbers

    def reg(self, fragment: str, origin: str, ref: Any) -> str:
        for n in extract_numbers(strip_dates(fragment)):
            self.items.append({"text": n.raw, "value": n.value, "origin": origin, "ref": ref})
        return fragment

    def context(self, fragment: str, ref: str) -> str:
        """A number that comes from a rule or a setting (a minimum n, a margin), not from a finding."""
        return self.reg(fragment, "context_source", ref)

    def value(self, value: float | None, origin: str, ref: Any, where: str) -> None:
        """A number shown outside the text, e.g. a chart point, with its origin (RB-002)."""
        if value is None or math.isinf(value):
            return
        item = {"text": f"{value:g}", "value": float(value), "origin": origin, "ref": ref, "where": where}
        self.items.append(item)

    def label(self, text: str, origin: str, ref: Any, where: str) -> None:
        """A dated or clock label (no countable number): its origin, for a reader checking the page."""
        if text:
            self.labels.append({"text": text, "origin": origin, "ref": ref, "where": where})


_DATE_RX = re.compile(
    r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:[+-]\d{2}:\d{2}|Z)?)?\b"
    r"|\b\d{1,2} (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w* \d{4}\b"
    r"|\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w* \d{1,2} (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\b"
    r"|\b\d{1,2}:\d{2}\b|\bv\d+\b|\b\d{1,2} (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b",
)


def strip_dates(text: str) -> str:
    return _DATE_RX.sub(" ", text or "")


# --------------------------------------------------------------------------------------------- values


def fmt_value(metric: str, value: float, *, censored: bool = False, window: float | None = None) -> str:
    if metric in st.LATENCY_METRICS:
        if censored:
            return f"no human reply after {display_minutes(window)}" if window else "no human reply"
        return display_minutes(value)
    if metric == "booking_next_available_days":
        v = int(round(value))
        return f"{v} day{'s' if v != 1 else ''}"
    if metric in ("owner_response_rate", "social_enquiry_reply_share"):
        return f"{int(round(value))}%"
    if metric == "owner_response_days_median":
        v = int(round(value))
        return f"{v} day{'s' if v != 1 else ''}"
    return f"{st.clean_num(value)}"


def fmt_median(metric: str, med: float | None, window: float | None) -> str:
    if med is None:
        return (
            f"more than {display_minutes(window)}"
            if (metric in st.LATENCY_METRICS and window)
            else "not defined"
        )
    return fmt_value(metric, med)


# --------------------------------------------------------------------------------------------- sets


def comparable_set(
    findings: Sequence[Mapping[str, Any]], metric: str, target: str | None
) -> tuple[list[dict[str, Any]], list[str]]:
    """RB-003: same metric, script/version, archetype, channel, time band; comparable and rankable."""
    same = [
        dict(f) for f in findings if f.get("metric") == metric and f.get("kind", "measured") == "measured"
    ]
    ok, excluded = [], []
    for f in same:
        if f.get("comparable") is False or f.get("rankable") is False:
            excluded.append(str(f.get("company_id")))
        else:
            ok.append(f)
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for f in ok:
        key = (f.get("script"), f.get("archetype_id"), f.get("channel"), f.get("time_band"))
        groups.setdefault(key, []).append(f)
    if not groups:
        return [], excluded
    chosen = next((g for g in groups.values() if any(str(f.get("company_id")) == target for f in g)), None)
    if chosen is None:
        chosen = max(groups.values(), key=len)
    for g in groups.values():
        if g is not chosen:
            excluded += [str(f.get("company_id")) for f in g]
    # one finding per company (the latest)
    by_company: dict[str, dict[str, Any]] = {}
    for f in chosen:
        by_company[str(f.get("company_id"))] = f
    return list(by_company.values()), excluded


# --------------------------------------------------------------------------------------------- industry view


def industry_view(
    pts: Sequence[st.Point], metric: str, direction: str, cfg: Mapping[str, Any], *, label_n: bool = True
) -> dict[str, Any] | None:
    n = len(pts)
    iv = dict(cfg.get("industry_view") or {})
    if n < int(iv.get("early_read_min_n", 5)):
        return None
    vals = sorted(p.value for p in pts) if direction == "lower_better" else sorted(-p.value for p in pts)
    window = next((p.window for p in pts if p.censored and p.window), None)
    sign = 1 if direction == "lower_better" else -1
    med = st.quantile(vals, 0.5)
    p25, p75 = st.quantile(vals, 0.25), st.quantile(vals, 0.75)
    if sign < 0:  # higher is better: quantiles on the negated values
        med = None if med is None else -med
        p25, p75 = (None if p75 is None else -p75), (None if p25 is None else -p25)
    observed = [p.value for p in pts if not p.censored]
    out: dict[str, Any] = {
        "metric": metric,
        "n": n,
        "n_replied": len(observed),
        "non_replies": n - len(observed),
        "median": med,
        "median_display": fmt_median(metric, med, window),
        "iqr": [st.round1(p25), st.round1(p75)],
        "fastest": st.clean_num(min(observed) if direction == "lower_better" else max(observed))
        if observed
        else None,
        "slowest": st.clean_num(max(observed) if direction == "lower_better" else min(observed))
        if observed
        else None,
        "label": None,
        "window": window,
    }
    if metric in st.LATENCY_METRICS:
        out["median_minutes"] = None if med is None else round(med, 1)
        out["iqr_minutes"] = out["iqr"]
        out["fastest_minutes"] = out["fastest"]
        shares = {}
        for t in iv.get("thresholds_minutes") or [60, 480]:
            c = sum(1 for p in pts if p.value >= t)
            shares[f">={t}"] = {"count": c, "percent": st.pct(c, n)}
        out["shares"] = shares
    if metric == "booking_next_available_days" and med is not None:
        out["median_days"] = st.clean_num(round(med, 1))
    if n < int(iv.get("min_n_publish", 10)) and label_n:
        out["label"] = str(iv.get("early_read_label", "Early read (n = {n})")).format(n=n)
    return out


# --------------------------------------------------------------------------------------------- rank display


def rank_display(
    r: st.Rank | None, metric: str, direction: str, cfg: Mapping[str, Any], industry: str
) -> dict[str, Any]:
    rd = dict(cfg.get("rank_display") or {})
    single, plural, _ = peers_label(industry)
    if r is None:
        return {
            "mode": "none",
            "n": 0,
            "rank": None,
            "ordinal": None,
            "percentile": None,
            "text": "No rank: no comparable measured result.",
            "action": "return_to_agent_4",
        }
    if r.n < int(rd.get("no_rank_below_n", 5)):
        return {
            "mode": "none",
            "n": r.n,
            "rank": None,
            "ordinal": None,
            "percentile": None,
            "joint": False,
            "text": f"No rank yet: only {r.n} comparable {plural if r.n != 1 else single} measured so far "
            f"(a rank needs at least {rd.get('no_rank_below_n', 5)}).",
            "action": "return_to_agent_4",
        }
    if r.n < int(rd.get("ordinal_min_n", 10)):
        verb = COUNT_VERB.get(metric, "did better")
        return {
            "mode": "count",
            "n": r.n,
            "better_count": r.better,
            "others": r.n - 1,
            "rank": None,
            "ordinal": None,
            "percentile": None,
            "joint": r.joint,
            "text": f"{r.better} of the other {r.n - 1} {plural} {verb}",
        }
    bands = rd.get(
        "quartile_band_lower_better" if direction == "lower_better" else "quartile_band_higher_better"
    )
    bands = bands or (
        ["fastest quarter", "second quarter", "third quarter", "slowest quarter"]
        if direction == "lower_better"
        else ["top quarter", "second quarter", "third quarter", "bottom quarter"]
    )
    band = bands[st.band_index(r.rank, r.n)]
    pctl = st.percentile(r) if r.n >= int(rd.get("percentile_min_n", 20)) else None
    text = f"{'joint rank' if r.joint else 'rank'} {r.rank} of {r.n} ({band})"
    out = {
        "mode": "ordinal",
        "rank": r.rank,
        "ordinal": r.rank,
        "joint": r.joint,
        "n": r.n,
        "band": band,
        "better_count": r.better,
        "percentile": pctl,
        "text": text,
    }
    if pctl is not None:
        word = (
            rd.get(
                "percentile_wording_lower_better"
                if direction == "lower_better"
                else "percentile_wording_higher_better"
            )
            or "ahead of {p}% of peers"
        )
        out["percentile_text"] = str(word).format(p=pctl)
    return out


# --------------------------------------------------------------------------------------------- top group


def top_group(pts: Sequence[st.Point], direction: str, cfg: Mapping[str, Any]) -> dict[str, Any] | None:
    tg = dict(cfg.get("top_group") or {})
    size, rule = st.top_group_size(len(pts), tg)
    if not size:
        return None
    order = st.ordered(pts, direction)
    top, rest = order[:size], order[size:]
    behaviours = []
    compared = 0  # behaviours recorded for both groups: zero means there was nothing to compare
    gap = float(tg.get("min_behaviour_gap_points", 20))
    for b in tg.get("behaviours_considered") or []:
        tv = [p.raw.get(b) for p in top if isinstance(p.raw.get(b), bool)]
        rv = [p.raw.get(b) for p in rest if isinstance(p.raw.get(b), bool)]
        if not tv or not rv:
            continue
        compared += 1
        tx, rx = sum(tv), sum(rv)
        if abs(100.0 * tx / len(tv) - 100.0 * rx / len(rv)) >= gap:
            behaviours.append({"behaviour": b, "top": f"{tx} of {len(tv)}", "rest": f"{rx} of {len(rv)}"})
    return {
        "rule": rule,
        "members": [p.company_id for p in top],
        "size": size,
        "behaviours": behaviours,
        "compared": compared,
    }


BEHAVIOUR_PLAIN = {
    "price_in_first_reply": "sent the price in their first reply",
    "whatsapp_click_to_chat": "offered WhatsApp click-to-chat on their website",
    "live_chat_widget": "had a live-chat widget",
    "arabic_language_handled": "handled an Arabic-speaking buyer in Arabic",
    "questions_answered_all": "answered every question we asked",
    "unprompted_follow_up": "followed up without being asked",
}


# --------------------------------------------------------------------------------------------- the page


@dataclass
class BuildInput:
    findings: list[dict[str, Any]]
    names: dict[str, str]
    industry: str
    cfg: Mapping[str, Any]
    country_label: str = "UAE"
    data_date: datetime | None = None
    metric: str | None = None
    role: str = "owner_or_gm"
    assumptions_allowed: list[Mapping[str, Any]] = field(default_factory=list)
    volume_findings: dict[str, Mapping[str, Any]] = field(default_factory=dict)  # company -> listings finding
    observation_window: str = ""
    clock_plain: str = ""
    version: int = 1
    tz: Any = None


def choose_metric(inp: BuildInput, target: str) -> str | None:
    if inp.metric:
        return inp.metric
    min_rank = int((inp.cfg.get("rank_display") or {}).get("no_rank_below_n", 5))
    present = []
    for m in RANKED_METRICS:
        s, _ = comparable_set(inp.findings, m, target)
        if any(str(f.get("company_id")) == target for f in s):
            present.append((m, len(s)))
    if not present:
        return None
    for m, n in present:
        if n >= min_rank:
            return m
    return present[0][0]


def _words(text: str) -> int:
    return len(text.split())


def headline_for(
    *,
    name: str,
    metric: str,
    me: st.Point,
    r: st.Rank,
    rd: Mapping[str, Any],
    view: Mapping[str, Any] | None,
    industry: str,
    country: str,
    nums: Numbers,
    ids: list[str],
    peers_txt: str,
) -> str:
    single, _, long_plural = peers_label(industry)
    group = f"{country} {long_plural}".strip()
    val = fmt_value(metric, me.value, censored=me.censored, window=me.window)
    nums.reg(val, "finding_id", me.finding_id)
    n = r.n
    nums.reg(str(n), "derived_from", ids)
    med = view.get("median_display") if view else None
    if med:
        nums.reg(med, "derived_from", ids)
    if metric in st.LATENCY_METRICS:
        lead = (
            f"Our enquiry to {name} had {val}"
            if me.censored
            else f"Our enquiry to {name} got its first human reply after {val}"
        )
        strong = rd.get("mode") == "ordinal" and rd.get("band") in ("fastest quarter", "top quarter")
        if not me.censored and (strong or r.rank == 1) and rd.get("mode") != "none":
            lead = f"Our enquiry to {name} got a human reply in {val}"
            if r.rank == 1 and not r.joint:
                tail = f", the fastest of the {n} {group} we enquired with"
            elif rd.get("percentile") is not None:
                p = rd["percentile"]
                nums.reg(f"{p}%", "derived_from", ids)
                tail = f", faster than {p}% of the {n} {group} we enquired with"
            else:
                tail = f", in the fastest quarter of the {n} {group} we enquired with"
            text = f"{lead}{tail} (median {med})." if med else f"{lead}{tail}."
            return text if _words(text) <= 30 else f"{lead}{tail}."
    elif metric == "booking_next_available_days":
        lead = f"Our check of {possessive(name)} online booking found the earliest slot {val} away"
    elif metric == "owner_response_rate":
        lead = f"In our count of {possessive(name)} Google reviews, the owner answered {val}"
    elif metric == "owner_response_days_median":
        lead = (
            f"In our count of {possessive(name)} Google reviews, the median owner reply came "
            f"{val} after the review"
        )
    else:
        lead = f"Our check of {name} found {val}"
    if rd.get("mode") == "none":
        text = (
            f"{lead}; we have measured only {n} comparable {peers_txt if n != 1 else single} so "
            f"far, too few to rank."
        )
    elif med:
        text = f"{lead}; the median across {n} {group} was {med}."
    else:
        text = f"{lead}, among {n} {group} measured the same way."
    if _words(text) > 30:
        text = f"{lead}; median across {n} {group}: {med}." if med else f"{lead}."
    return text


# Owner decision 13 Nov 2026 (demo; until review data or the mystery-shop is available): when a company has
# no comparable measured result, a "website only" page is built from our measured checks of its own website.
# It is labelled as such, carries no rank and no peer comparison, and still passes the RB-028 self-check.
WEBSITE_ONLY_METRICS = (
    "whatsapp_click_to_chat",
    "live_chat_widget",
    "online_booking",
    "contact_form",
    "phone_shown",
)


# How each website check reads in a headline: (the thing, the thing with its article)
WEBSITE_PHRASES = {
    "whatsapp_click_to_chat": ("WhatsApp click-to-chat link", "a WhatsApp click-to-chat link"),
    "live_chat_widget": ("live-chat widget", "a live-chat widget"),
    "online_booking": ("online booking option", "an online booking option"),
    "contact_form": ("contact form", "a contact form"),
    "phone_shown": ("phone number", "a phone number"),
}


def _is_present(value: Any) -> bool:
    return str(value).strip().lower() in ("present", "1", "1.0", "true")


def _listed(items: list[str], joiner: str) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + f" {joiner} " + items[-1]


def website_only_headline(name: str, findings: Sequence[Mapping[str, Any]], day: str) -> str:
    """One factual sentence for a company known only by its website check: what a buyer can use to reach it,
    or what the check did not find. Built from the checks' own results; nothing is added (RB-016, RB-025)."""
    latest: dict[str, Mapping[str, Any]] = {}
    for f in findings:
        latest[str(f.get("metric"))] = f  # findings arrive oldest first: the newest wins
    seen = [m for m in WEBSITE_ONLY_METRICS if m in latest]
    absent = [WEBSITE_PHRASES[m][0] for m in seen if not _is_present(latest[m].get("value"))]
    present = [WEBSITE_PHRASES[m][1] for m in seen if _is_present(latest[m].get("value"))]
    lead = f"Our check of {possessive(name)} website on {day}"
    if absent:
        return f"{lead} found no {_listed(absent[:3], 'or')}."
    return f"{lead} found {_listed(present[:3], 'and')}."


def peer_progress(n: int, cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Where a page stands against the rank thresholds, in plain words: how many comparable peers it has,
    what the next step needs, and what is shown now. Thresholds come from the playbook defaults (RB-010,
    RB-027)."""
    rd = cfg.get("rank_display") or {}
    first = int(rd.get("count_display_min_n", 5))
    full = int(rd.get("ordinal_min_n", 10))
    n = max(0, int(n or 0))
    if n >= full:
        stage, need, text = "ranked", 0, f"{n} comparable peers: a full rank is shown."
    elif n >= first:
        stage, need = "count", full - n
        text = f"{n} comparable peers: a count is shown; {need} more are needed for a full rank."
    else:
        stage, need = "none", first - n
        text = f"{n} comparable peers: no rank yet; {need} more are needed before any is shown."
    return {"n": n, "stage": stage, "more_needed": need, "text": text}


def website_only_page(inp: BuildInput, target: str) -> dict[str, Any] | None:
    mine = [
        f
        for f in inp.findings
        if str(f.get("company_id")) == target
        and f.get("kind") == "measured"
        and f.get("metric") in WEBSITE_ONLY_METRICS
        and f.get("text")
    ]
    if not mine:
        return None
    order = {m: i for i, m in enumerate(WEBSITE_ONLY_METRICS)}
    mine.sort(key=lambda f: order[str(f["metric"])])
    head = mine[0]
    name = inp.names.get(target) or target
    nums = Numbers()
    for f in mine:
        nums.reg(str(f["text"]), "finding_id", f.get("finding_id"))
    dates = [d for d in (_dt(f.get("observed_at")) for f in mine) if d is not None]
    data_as_of = max(dates) if dates else None
    day = fmt_day(data_as_of, inp.tz) if data_as_of else "not recorded"
    headline_text = website_only_headline(name, mine, day)
    evidence: list[dict[str, Any]] = []
    for f in mine:
        for e in f.get("evidence") or []:
            if isinstance(e, Mapping):
                evidence.append(
                    {
                        "type": e.get("type") or "page_snapshot",
                        "ref": e.get("ref") or e.get("blob_key") or "",
                        "sha256": e.get("sha256", ""),
                        "redacted": list(e.get("redacted") or ["staff_names"]),
                    }
                )
        if f.get("source_url"):
            evidence.append({"type": "source_url", "ref": f["source_url"], "redacted": ["staff_names"]})
    rank_text = "No rank yet: website check only, no comparable measured result."
    page = {
        "company_id": target,
        "company_name": name,
        "version": inp.version,
        "data_as_of": data_as_of.date().isoformat() if data_as_of else None,
        "data_date": data_as_of.date().isoformat() if data_as_of else None,
        "metric": "website_check",
        "website_only": True,
        "headline": {"text": headline_text, "finding_id": head.get("finding_id")},
        "your_result": {
            "text": " ".join(str(f["text"]) for f in mine),
            "finding_ids": [f.get("finding_id") for f in mine],
        },
        "where_you_rank": {"mode": "none", "text": rank_text, "label": "website only"},
        "evidence": evidence,
        "cost_estimate": {"text": "We haven't estimated a cost: a website check alone does not show one."},
        "best_peers": {"group_rule": "", "behaviours": [], "text": ""},
        "how_we_measured": "We read the company's own public website pages and recorded what a buyer can "
        "use to reach it: WhatsApp click-to-chat, live chat, online booking, a contact form, a phone number.",
        "chart": None,
        "footer": f"Data as of {day} · website check only · v{inp.version}",
        "numbers": nums.items,
        "industry_view": None,
    }
    return {
        "company_id": target,
        "metric": "website_check",
        "status": "website_only",
        "report_status": "website_only",
        "returned_to": None,
        "reason": "website check only: no comparable measured result yet",
        "page": page,
        "rank_display": {"mode": "none", "text": rank_text},
        "headline": page["headline"],
        "n": 0,
    }


def build_page(inp: BuildInput, target: str) -> dict[str, Any]:
    """One company: ``status`` ready | insufficient_peers | blocked, plus the page (None when blocked)."""
    cfg = inp.cfg
    single, plural, long_plural = peers_label(inp.industry)
    name = inp.names.get(target) or target
    metric = choose_metric(inp, target)
    base = {"company_id": target, "metric": metric}
    if metric is None and (fallback := website_only_page(inp, target)) is not None:
        return fallback
    if metric is None:
        return {
            **base,
            "status": "blocked",
            "report_status": "blocked",
            "returned_to": "agent_4",
            "reason": "no comparable measured finding",
            "page": None,
            "rank_display": rank_display(None, "", "lower_better", cfg, inp.industry),
        }
    direction = st.direction_of(metric, cfg.get("metric_direction")) or "lower_better"
    cset, excluded = comparable_set(inp.findings, metric, target)
    pts = st.points(cset, direction)
    me = next((p for p in pts if p.company_id == target), None)
    r = st.rank_of(pts, target, direction)
    rd = rank_display(r, metric, direction, cfg, inp.industry)
    view = industry_view(pts, metric, direction, cfg)
    ids = [p.finding_id for p in pts]
    nums = Numbers()
    if view:
        nums.reg(f"{view['median_display']} {view['n']} {view['non_replies']}", "derived_from", ids)
    tz = inp.tz
    if me is None or r is None:
        return {
            **base,
            "status": "blocked",
            "report_status": "blocked",
            "returned_to": "agent_4",
            "reason": "no comparable measured finding",
            "page": None,
            "rank_display": rd,
        }
    blocked = rd["mode"] == "none"
    data_dates = [d for d in (_dt(f.get("observed_at")) for f in cset) if d is not None]
    data_as_of = inp.data_date or (max(data_dates) if data_dates else None)
    # RB-013: review comparisons with very different n are "indicative"
    label = None
    if metric in REVIEW_METRICS:
        ns = [int(p.raw.get("n") or 0) for p in pts if p.raw.get("n")]
        if (
            ns
            and min(ns) > 0
            and max(ns) / min(ns) > float((cfg.get("reviews") or {}).get("indicative_if_n_ratio_over", 3))
        ):
            label = "indicative"

    headline = headline_for(
        name=name,
        metric=metric,
        me=me,
        r=r,
        rd=rd,
        view=view,
        industry=inp.industry,
        country=inp.country_label,
        nums=nums,
        ids=ids,
        peers_txt=plural,
    )
    # your result (RB-022: strengths first)
    target_f = next(f for f in cset if str(f.get("company_id")) == target)
    val = fmt_value(metric, me.value, censored=me.censored, window=me.window)
    rate_text = None
    if metric == "owner_response_rate" and target_f.get("n"):
        x = int(round(me.value * int(target_f["n"]) / 100.0))
        rate_text = f"{int(round(me.value))}% ({x} of {int(target_f['n'])})"
        nums.reg(rate_text, "finding_id", me.finding_id)
    strengths = strengths_for(inp, target, nums)
    result_txt = " ".join(strengths + [_result_sentence(metric, name, val, rate_text, inp.clock_plain)])
    nums.reg(result_txt, "finding_id", me.finding_id)
    # where you rank
    rank_txt = rd["text"] + (f", {rd['percentile_text']}" if rd.get("percentile_text") else "")
    rank_txt += f" (n = {r.n})" if rd["mode"] != "none" else ""
    if label:
        rank_txt += "; indicative: the peers' review counts differ widely, so read this rank as a rough guide"
    if rd["mode"] == "none":  # "only 3 measured" is from the findings; "at least 5" is the RB-010 rule
        need = str((cfg.get("rank_display") or {}).get("no_rank_below_n", 5))
        nums.reg(str(r.n), "derived_from", ids)
        nums.context(need, "rank_display.no_rank_below_n (RB-010)")
    else:
        nums.reg(rank_txt, "derived_from", ids)
    # best peers (RB-008)
    tg = top_group(pts, direction, cfg) if r.n >= 10 else None
    best = best_peers_text(tg, view, plural, nums, ids)
    # cost (RB-018 to RB-020)
    cost = cost_section(inp, target, me, view, metric, direction, nums)
    method_note = how_we_measured(metric, target_f, single, inp, data_as_of)
    nums.reg(method_note, "derived_from", ids)
    footer = footer_text(data_as_of, target_f, r.n, inp, plural, tz)
    chart = chart_spec(pts, me, metric, direction, view, name, inp, plural, data_as_of)
    # RB-002: the chart's numbers and the page's dates/clock carry their origin too, not only the text's
    for p in pts:
        nums.value(p.value, "finding_id", p.finding_id, "chart")
    nums.value(chart.get("max"), "derived_from", ids, "chart scale")
    nums.value(chart.get("median"), "derived_from", ids, "chart median")
    if data_as_of is not None:
        nums.label(fmt_day(data_as_of, tz), "derived_from", ids, "data date (latest comparable finding)")
    if inp.clock_plain and metric in st.LATENCY_METRICS:
        nums.label(inp.clock_plain, "context_source", "working-hours clock of the method (RB-025)", "clock")
    evidence = [
        {
            "type": e.get("type") or "page_snapshot",
            "ref": e.get("ref") or e.get("blob_key") or "",
            "sha256": e.get("sha256", ""),
            "redacted": list(e.get("redacted") or ["staff_names"]),
        }
        for e in target_f.get("evidence") or []
        if isinstance(e, Mapping)
    ]
    if target_f.get("source_url"):
        evidence.append({"type": "source_url", "ref": target_f["source_url"], "redacted": ["staff_names"]})
    page = {
        "company_id": target,
        "company_name": name,
        "version": inp.version,
        "data_as_of": data_as_of.date().isoformat() if data_as_of else None,
        "data_date": data_as_of.date().isoformat() if data_as_of else None,
        "metric": metric,
        "headline": {"text": headline, "finding_id": me.finding_id},
        "your_result": {"text": result_txt, "finding_ids": [me.finding_id]},
        "where_you_rank": {**rd, "text": rank_txt, "label": label},
        "evidence": evidence,
        "cost_estimate": cost,
        "best_peers": {
            "group_rule": (tg or {}).get("rule", ""),
            "behaviours": (tg or {}).get("behaviours", []),
            "text": best,
        },
        "how_we_measured": method_note,
        "chart": chart,
        "footer": footer,
        "numbers": nums.items,
        "label_origins": nums.labels,
        "industry_view": view,
    }
    status = "insufficient_peers" if blocked else "ready"
    return {
        **base,
        "status": status,
        "report_status": "blocked" if blocked else "ready",
        "returned_to": "agent_4" if blocked else None,
        "reason": f"fewer than {(cfg.get('rank_display') or {}).get('no_rank_below_n', 5)} comparable peers"
        if blocked
        else None,
        "page": page,
        "rank_display": rd,
        "industry_view": view,
        "industry_view_label": (view or {}).get("label"),
        "top_group": tg,
        "headline": page["headline"],
        "excluded": sorted(set(excluded)),
        "excluded_from_rank": sorted(set(excluded)),
        "n": r.n,
        "n_ranked": r.n,
        "rate_text": rate_text,
        "label": label,
        "n_ratio_over_3": label == "indicative",
        "data_as_of": page["data_as_of"],
        "cost_section": cost,
        "percentile": rd.get("percentile"),
    }


def _dt(v: Any) -> datetime | None:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=UTC)
    if isinstance(v, str) and v.strip():
        try:
            d = datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        return d if d.tzinfo else d.replace(tzinfo=UTC)
    return None


def _result_sentence(metric: str, name: str, val: str, rate_text: str | None, clock_plain: str) -> str:
    if metric in st.LATENCY_METRICS:
        clock = f" Times count {clock_plain}." if clock_plain else ""
        if val.startswith("no human reply"):
            return f"Our enquiry had {val}; it stays in the comparison as a non-reply.{clock}"
        return f"The first human reply to our enquiry came after {val}.{clock}"
    if metric == "booking_next_available_days":
        return f"The earliest slot {possessive(name)} public online booking showed us was {val} away."
    if metric == "owner_response_rate":
        return f"The owner answered {rate_text or val} of the Google reviews in our 12-month count."
    if metric == "owner_response_days_median":
        return f"The median owner reply to a Google review came {val} after the review."
    return f"Our result: {val}."


def strengths_for(inp: BuildInput, target: str, nums: Numbers) -> list[str]:
    """RB-022: a measured website strength most peers lack, stated before the gap."""
    out = []
    for m in PRESENCE_METRICS:
        mine = [f for f in inp.findings if f.get("metric") == m and str(f.get("company_id")) == target]
        peers = [f for f in inp.findings if f.get("metric") == m and f.get("value") in ("present", "absent")]
        if not mine or mine[0].get("value") != "present" or len(peers) < 5:
            continue
        lacking = sum(1 for f in peers if f.get("value") == "absent")
        if lacking * 2 > len(peers):
            txt = (
                f"Your website offers {PRESENCE_PLAIN[m]}, which {lacking} of the {len(peers)} "
                f"sites we checked did not."
            )
            nums.reg(txt, "derived_from", [str(f.get("finding_id")) for f in peers])
            out.append(txt)
    return out[:1]


def best_peers_text(
    tg: Mapping[str, Any] | None, view: Mapping[str, Any] | None, plural: str, nums: Numbers, ids: list[str]
) -> str:
    if not tg:
        return "Too few peers measured yet to describe what the best ones do differently."
    if not tg["behaviours"] and not tg.get("compared"):
        # RB-008: nothing observed, nothing to report ("no behaviour differed" would imply a comparison)
        return (
            f"We did not record how the {plural} handled the enquiry this time (for example whether they "
            "sent a price), so we can't yet say what the fastest ones do differently."
        )
    if not tg["behaviours"]:
        txt = (
            f"The {tg['size']} best {plural} showed no recorded behaviour that set them apart by "
            f"20 points or more."
        )
        nums.reg(str(tg["size"]), "derived_from", ids)
        nums.context("20", "best peers: a behaviour must differ by 20 points or more (RB-008)")
        return txt
    b = tg["behaviours"][0]
    tx, ty = b["top"].split(" of ")
    rx, ry = b["rest"].split(" of ")
    what = BEHAVIOUR_PLAIN.get(b["behaviour"], b["behaviour"].replace("_", " "))
    txt = f"{tx} of the best {ty} {plural} {what}; {rx} of the other {ry} did."
    return nums.reg(txt, "derived_from", ids)


def cost_section(
    inp: BuildInput,
    target: str,
    me: st.Point,
    view: Mapping[str, Any] | None,
    metric: str,
    direction: str,
    nums: Numbers,
) -> dict[str, Any]:
    est_cfg = dict(inp.cfg.get("estimate") or {})
    omit = str(est_cfg.get("omit_text") or "We haven't estimated the cost: we'd need your enquiry volume.")
    med = (view or {}).get("median")
    ahead = (
        med is not None
        and not me.censored
        and (me.value <= med if direction == "lower_better" else me.value >= med)
    )
    if ahead:
        return {
            "mode": "no_gap",
            "text": "No gap to close on this measure: your result is ahead of the peer median.",
            "estimate_present": False,
        }
    vol = inp.volume_findings.get(target)
    assumption = next((a for a in inp.assumptions_allowed if isinstance(a.get("range"), list | tuple)), None)
    if inp.role != "owner_or_gm" or vol is None or assumption is None:
        return {"mode": "omitted", "text": omit, "estimate_present": False}
    v = float(vol.get("value"))
    lo, hi = (float(x) for x in assumption["range"][:2])
    low, high = st.clean_num(v * lo), st.clean_num(v * hi)
    vtxt, atxt = st.clean_num(v), f"{st.clean_num(lo)}-{st.clean_num(hi)}"
    fid = str(vol.get("finding_id") or vol.get("id"))
    est_id = f"est_{target}_{metric}"
    text = (
        f"Estimate: {vtxt} cars listed (measured) x {atxt} {assumption.get('unit') or 'enquiries per month'} "
        f"(assumption) = about {low}-{high} enquiries a month going through the same reply process. "
        "Send us your monthly enquiry count and we'll replace the assumption."
    )
    nums.items += [
        {"text": str(vtxt), "value": v, "origin": "finding_id", "ref": fid},
        {"text": str(st.clean_num(lo)), "value": lo, "origin": "estimate_id", "ref": est_id},
        {"text": str(st.clean_num(hi)), "value": hi, "origin": "estimate_id", "ref": est_id},
        {"text": str(low), "value": float(low), "origin": "estimate_id", "ref": est_id},
        {"text": str(high), "value": float(high), "origin": "estimate_id", "ref": est_id},
    ]
    return {
        "mode": "estimate",
        "estimate_present": True,
        "id": est_id,
        "text": text,
        "formula": "listings_count x enquiries_per_listing_per_month",
        "inputs": [
            {"value": st.clean_num(v), "origin": f"finding_id:{fid}"},
            {"value": atxt, "origin": f"assumption:{assumption.get('id')}"},
        ],
        "range": [low, high],
        "assumptions": [dict(assumption)],
        "replace_assumption_offer": True,
        "context_lines": [],
    }


# RB-025: the kind of buyer the enquiry was written as (Proxy Researcher archetypes)
SCRIPT_ROLE = (
    ("rent", "a tenant"),
    ("cash", "a cash buyer"),
    ("patient", "a new patient"),
    ("invoice", "a customer asking for an invoice"),
)
SCRIPT_WHO = {
    "A1": "a cash buyer",
    "A2": "a buyer asking about finance",
    "A3": "an Arabic-speaking buyer",
    "A4": "a buyer writing in the evening",
    "B1": "a tenant",
    "C1": "a new patient",
    "G1": "a customer",
}


def how_we_measured(
    metric: str, f: Mapping[str, Any], single: str, inp: BuildInput, when: datetime | None
) -> str:
    day = fmt_day(when, inp.tz)
    if metric in st.LATENCY_METRICS:
        channel = str(f.get("channel") or "WhatsApp").replace("whatsapp", "WhatsApp")
        clock = inp.clock_plain or str(f.get("clock_plain") or "working hours")
        extra = f.get("extra") if isinstance(f.get("extra"), Mapping) else {}
        sent = _dt(extra.get("sent_at_utc")) or _dt(f.get("sent_at_utc"))
        when_txt = ""
        if sent is not None:  # RB-025: the date and time of the enquiry
            local = sent.astimezone(inp.tz) if inp.tz is not None else sent
            day = f"{local.strftime('%a')} {local.day} {local.strftime('%b')}"
            when_txt = f" on {day} at {local:%H:%M} Dubai time"
        script = str(extra.get("script") or f.get("script") or "").strip()
        # the script says what we posed as (a rental script is a tenant, whatever the archetype code says)
        who = next((w for k, w in SCRIPT_ROLE if k in script.lower()), None) or SCRIPT_WHO.get(
            str(extra.get("archetype_id") or f.get("archetype_id") or ""), "a customer"
        )
        script_txt = f", script {script}" if script else ""
        if not when_txt and day:  # RB-025: no recorded send time, so say what we do know (the data date)
            when_txt = f" (results as of {day}; exact send time not recorded)"
        return (
            f"We sent one {channel} enquiry as {who}{script_txt}{when_txt}.\n"
            f"The same enquiry went to every {single}; times count {clock}."
        )
    if metric == "booking_next_available_days":
        return (
            f"We opened each {single}'s public online booking on {day} and read the earliest slot shown, "
            "stopping before any personal details or submit step."
        )
    if metric in REVIEW_METRICS:
        # only a window the finding records (a fixed "12-month" claim was not always true: RB-002)
        extra = f.get("extra") if isinstance(f.get("extra"), Mapping) else {}
        months = f.get("window_months") or extra.get("window_months")
        span = f" from the same {int(months)}-month window" if months else ""
        on = f" on {day}" if day else ""
        return f"We counted each {single}'s public Google reviews{on}{span}, the same way for every {single}."
    return f"We checked the same public information for every {single} on {day}."


def footer_text(
    when: datetime | None, f: Mapping[str, Any], n: int, inp: BuildInput, plural: str, tz: Any
) -> str:
    data = fmt_day(when, tz) if when else "not recorded"
    sent = _dt(
        (f.get("extra") or {}).get("sent_at_utc") if isinstance(f.get("extra"), Mapping) else None
    ) or _dt(f.get("sent_at_utc"))
    is_enquiry = f.get("metric") in st.LATENCY_METRICS
    if sent is None and not is_enquiry:
        sent = _dt(f.get("observed_at")) or when
    sent_txt = "enquiry time not recorded" if (sent is None and is_enquiry) else ""
    if sent is not None:
        local = sent.astimezone(tz) if tz is not None else sent
        what = "enquiry sent" if is_enquiry else "checked"
        sent_txt = (
            f"{what} {local.strftime('%a')} {local.day} {local.strftime('%b')}, "
            f"{local.strftime('%H:%M')} Dubai time"
        )
    parts = [f"Data as of {data}", sent_txt, f"{n} {inp.country_label} {plural}".strip(), f"v{inp.version}"]
    return " · ".join(p for p in parts if p)


def chart_spec(
    pts: Sequence[st.Point],
    me: st.Point,
    metric: str,
    direction: str,
    view: Mapping[str, Any] | None,
    name: str,
    inp: BuildInput,
    plural: str,
    when: datetime | None,
) -> dict[str, Any]:
    better = sum(
        1
        for p in pts
        if p is not me and (p.value < me.value if direction == "lower_better" else p.value > me.value)
    )
    own = possessive(name)
    others = len(pts) - 1  # compare with the OTHER peers: 3 of 5 others faster is "after most", not "ahead"
    if better == 0:
        title = f"{own} result led the {plural} we measured"
    elif better * 2 > others:
        title = f"{own} result came after most {plural}'"
    elif better * 2 < others:
        title = f"{own} result was ahead of most {plural}"
    else:
        title = f"{own} result sat in the middle of the {plural} we measured"
    period = fmt_day(when, inp.tz) if when else "date not recorded"
    clock = f", {inp.clock_plain}" if (inp.clock_plain and metric in st.LATENCY_METRICS) else ""
    subtitle = (
        f"{METRIC_PLAIN.get(metric, metric)}{clock}, {len(pts)} {inp.country_label} "
        f"{plural}, data as of {period}"
    )
    finite = [p.value for p in pts if not math.isinf(p.value)]
    alt = (
        f"Dot strip of {len(pts)} {plural}: {name} is highlighted; the line marks the median "
        f"({(view or {}).get('median_display', 'not defined')})."
    )
    return {
        "type": "dot_strip",
        "title": title,
        "subtitle": subtitle,
        "alt_text": alt,
        "max": max(finite) if finite else 0,
        "median": (view or {}).get("median"),
        "points": [
            {
                "value": None if math.isinf(p.value) else p.value,
                "censored": p.censored,
                "is_target": p is me,
                "finding_id": p.finding_id,  # RB-002: every dot traces to its finding
            }
            for p in st.ordered(pts, direction)
        ],
    }


# --------------------------------------------------------------------------------------------- validation


_SENTENCE_END = re.compile(r"[.!?؟](?:\s|$)")
_MONEY = re.compile(r"\b(?:AED|USD|Dhs?|\$)\s?\d[\d,.]*\s?[KkMm]?\b|\b\d[\d,.]*\s?(?:AED|dirhams?)\b", re.I)
_MULTIPLIER = re.compile(r"\b\d+(?:\.\d+)?\s?(?:x|×|times)\b", re.I)
_COMPANY_NAME = re.compile(
    r"\b(?:[A-Z][\w&'-]+\s){0,3}(?:Motors|Cars|Auto|Clinic|Clinics|Medical|Dental|Homes|Realty|Properties|"
    r"Real Estate|Jewels|Jewellery|Jewellers|LLC|Group|Trading)\b"
)
_STAFF = re.compile(
    r"\b(?:receptionist|agent|salesman|salesperson|manager|consultant|advisor|doctor|dr\.?|mr\.?|mrs\.?|ms\.?)"
    r"\s+[A-Z][a-z]{2,}\b|\b[A-Z][a-z]{2,} (?:took|answered|replied|ignored)\b"
)


def one_sentence(text: str) -> bool:
    t = (text or "").strip()
    ends = _SENTENCE_END.findall(t)
    return len(ends) == 1 and t[-1] in ".!?؟"


def headline_problems(text: str, banned: Sequence[str], *, max_words: int = 30) -> list[str]:
    out = []
    t = text or ""
    if not one_sentence(t):
        out.append("not exactly one sentence")
    if len(t.split()) > max_words:
        out.append(f"{len(t.split())} words > {max_words}")
    low = t.lower()
    if not any(p in low for p in SCOPE_PHRASES):
        out.append("no 'our enquiry' scope phrase")
    if "!" in t or any(re.search(rf"\b{re.escape(w)}\b", low) for w in banned if w != "!"):
        out.append("banned tone word")
    if _MONEY.search(t):
        out.append("a money figure in the headline")
    return out


def tone_problems(text: str, banned: Sequence[str]) -> list[str]:
    low = (text or "").lower()
    out = [f"banned word {w!r}" for w in banned if w != "!" and re.search(rf"\b{re.escape(w)}\b", low)]
    if "!" in (text or ""):
        out.append("exclamation mark")
    if re.search(r"\b(?:why|how come|did you know|can you believe)\b[^.?!]*\?", low):
        out.append("rhetorical question")
    return out


def _texts(page: Mapping[str, Any]) -> dict[str, str]:
    out = {}
    for k in (
        "headline",
        "your_result",
        "where_you_rank",
        "cost_estimate",
        "best_peers",
        "how_we_measured",
        "method_note",
        "footer",
    ):
        v = page.get(k)
        if isinstance(v, Mapping):
            v = v.get("text")
        if v:
            out[k] = str(v)
    return out


def validate_page(
    page: Mapping[str, Any],
    *,
    target_name: str | None = None,
    banned: Sequence[str] = DEFAULT_BANNED,
    max_words: int = 30,
) -> dict[str, Any]:
    """RB-028 self-check (and the test set's ``validate_draft`` cases): verdict + failed rule ids."""
    texts = _texts(page)
    allt = " ".join(texts.values())
    failed: dict[str, list[str]] = {}

    def fail(rule: str, why: str) -> None:
        failed.setdefault(rule, []).append(why)

    # RB-002: every number traced
    for item in page.get("numbers") or []:
        if not item.get("origin"):
            fail("RB-002", f"number {item.get('text')!r} has no origin")
    traced = {
        round(float(i["value"]), 4) for i in page.get("numbers") or [] if i.get("origin") and "value" in i
    }
    for k, t in texts.items():
        if k == "footer":
            continue
        if target_name:
            t = t.replace(target_name, " ")
        for n in extract_numbers(strip_dates(t)):
            if page.get("numbers") is not None and round(n.value, 4) not in traced:
                fail("RB-002", f"untraced number {n.raw!r} in {k}")
    # RB-016 headline
    head = texts.get("headline")
    if head is not None:
        for p in headline_problems(head, banned, max_words=max_words):
            fail("RB-016", p)
    # RB-018 / RB-019 estimates and multipliers
    cost = texts.get("cost_estimate", "")
    if _MONEY.search(allt) and not re.search(r"\bEstimate:", allt):
        fail("RB-018", "a money figure without an 'Estimate:' label")
    if cost and not cost.startswith(("Estimate:", "Context:", "No gap", "We haven't estimated")):
        fail("RB-018", "the cost line does not start with 'Estimate:'")
    if _MULTIPLIER.search(re.sub(r"(?m)^Context:.*$", "", allt)):
        fail("RB-019", "a research multiplier applied to the company")
    # RB-014 date
    if not page.get("data_date") and not page.get("data_as_of"):
        fail("RB-014", "no data date")
    if "footer" in page and not page.get("footer"):
        fail("RB-014", "no footer")
    # RB-021 tone
    for p in tone_problems(allt, banned):
        fail("RB-021", p)
    # RB-006 other companies (with no target given, the company the headline is about is the target)
    if not target_name and head:
        first = _COMPANY_NAME.search(head)
        target_name = first.group(0).strip() if first else None
    for m in _COMPANY_NAME.finditer(allt):
        if not target_name or m.group(0).strip() not in target_name:
            fail("RB-006", f"names another company: {m.group(0).strip()!r}")
    # RB-023 staff
    if _STAFF.search(allt):
        fail("RB-023", "names a member of staff")
    for e in page.get("evidence") or []:
        if (
            isinstance(e, Mapping)
            and e.get("type") == "screenshot"
            and "staff_names" not in (e.get("redacted") or [])
        ):
            fail("RB-023", "a screenshot without staff names redacted")
    # RB-025 / RB-005 method wording
    note = texts.get("how_we_measured", "") + " " + texts.get("method_note", "")
    for term in METHOD_FORBIDDEN:
        if term in note.lower():
            fail("RB-025", f"method note says {term!r}")
    if re.search(r"\b(?:average|mean)\b", allt, re.I):
        fail("RB-005", "uses average / mean instead of the median")
    return {"verdict": "reject" if failed else "accept", "failed_rules": sorted(failed), "problems": failed}
