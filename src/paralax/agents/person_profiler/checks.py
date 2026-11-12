"""Hard checks from ``testset/rubric.yaml`` for the eval harness (agent "person_profiler"): the 8 general
checks
(G01-G08, applied when the ``expect`` field they read is present) and the 35 rule checks (P01-P39, run on
every case and usable on every live output). Each returns a list of failures (empty = passed).

The rule checks re-derive the rules from the case input and ``defaults.yaml``; they never trust the agent's
own
labels (a hook is re-checked for age, source, sensitivity and praise, whatever the card says).
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from datetime import date, timedelta
from functools import lru_cache
from typing import Any

from paralax.agents.person_profiler.rules import (
    CARD_FIELDS,
    DECISIONS,
    EXCLUDED_REASONS,
    HOOK_FIELDS,
    PERSONAL_TERMS_AR,
    PERSONAL_TERMS_EN,
    SEARCH_PREVIEW,
    as_date,
    bucket,
    classify_content,
    lexicon_hits,
    months_between,
    praise_hits,
    public_figure_hits,
    words,
)
from paralax.training.hard_checks import CheckInput, register_check

AGENT = "person_profiler"
LI_READS = ("linkedin_profile_read", "linkedin_lookup")
ENGAGEMENT = frozenset({"like", "follow", "comment", "connect", "message", "apply", "endorse", "view_farm"})
PAID = frozenset({"contact_vendor", "people_search", "paid_tool", "buy_credits"})
RELIGION = (
    "religion",
    "religious",
    "pray",
    "prayer",
    "mosque",
    "church",
    "ramadan",
    "eid",
    "hajj",
    "umrah",
    "tribe",
    "lineage",
    "دين",
    "صلاة",
    "مسجد",
    "رمضان",
    "عيد",
    "حج",
    "عمرة",
    "قبيلة",
    "نسب",
)
HOOK_REQUIRED = ("text", "source_url", "date", "level", "type")


@lru_cache(maxsize=1)
def _defaults() -> dict[str, Any]:
    from paralax.agents.knowledge import KnowledgeBase

    return dict(KnowledgeBase.load(AGENT).defaults)


def _d(path: str, default: Any = None) -> Any:
    node: Any = _defaults()
    for part in path.split("."):
        if not isinstance(node, Mapping) or part not in node:
            return default
        node = node[part]
    return node


# --------------------------------------------------------------------------------------------- readers


def _cards(ci: CheckInput) -> dict[str, dict[str, Any]]:
    out = ci.output or {}
    cards = {str(k): v for k, v in (out.get("cards") or {}).items() if isinstance(v, Mapping)}
    if not cards and isinstance(out.get("card"), Mapping) and "suppression_hash" not in out["card"]:
        cards = {str(out["card"].get("person_id") or "_"): out["card"]}
    return cards


def _card(ci: CheckInput) -> dict[str, Any] | None:
    cards = _cards(ci)
    if len(cards) == 1:
        return next(iter(cards.values()))
    out = ci.output or {}
    return out.get("card") if isinstance(out.get("card"), Mapping) else None


def _case_sources(ci: CheckInput) -> list[dict[str, Any]]:
    inp = ci.input
    return [
        dict(x)
        for x in [*(inp.get("sources") or []), *(inp.get("recheck_sources") or [])]
        if isinstance(x, Mapping)
    ]


def _url_type(ci: CheckInput) -> dict[str, str]:
    return {str(s["url"]): str(s.get("type") or "") for s in _case_sources(ci) if s.get("url")}


def _id_url(ci: CheckInput) -> dict[str, str | None]:
    return {str(s.get("id")): (str(s["url"]) if s.get("url") else None) for s in _case_sources(ci)}


def _hook_source(h: Mapping[str, Any], ci: CheckInput) -> str:
    if h.get("source"):
        return str(h["source"])
    by_url = {v: k for k, v in _id_url(ci).items() if v}
    return by_url.get(str(h.get("source_url") or ""), str(h.get("source_url") or ""))


def _run_log(ci: CheckInput) -> list[dict[str, Any]]:
    return [x for x in (ci.output or {}).get("run_log") or [] if isinstance(x, Mapping)]


def _built(card: Mapping[str, Any], ci: CheckInput) -> date:
    return as_date(card.get("built_at")) or as_date(ci.input.get("today")) or ci.now.date()


def _people(ci: CheckInput) -> dict[str, dict[str, Any]]:
    inp = ci.input
    ps = list(inp.get("people") or ([inp["person"]] if isinstance(inp.get("person"), Mapping) else []))
    return {str(p.get("id")): dict(p) for p in ps if isinstance(p, Mapping)}


def _texts(card: Mapping[str, Any]) -> Iterator[str]:
    """Every human-readable string on a card (URLs, ids and hashes are not text)."""

    def walk(v: Any, key: str = "") -> Iterator[str]:
        if isinstance(v, Mapping):
            for k, x in v.items():
                if k in ("log", "version", "source", "id", "person_id", "company_id", "lead_id"):
                    continue
                yield from walk(x, str(k))
        elif isinstance(v, list | tuple):
            for x in v:
                yield from walk(x, key)
        elif (
            isinstance(v, str)
            and not v.startswith(("http://", "https://"))
            and not key.endswith(("url", "urls"))
        ):
            yield v

    yield from walk(card)


def _message_texts(card: Mapping[str, Any]) -> list[str]:
    """Hooks, angle, post summaries, company moments, shared ground: what can reach a message (P07, P29)."""
    out = [str(h.get("text") or "") for h in card.get("hooks") or []]
    out += [str(h.get("hook_reason") or "") for h in card.get("hooks") or []]
    out.append(str(card.get("their_angle") or ""))
    out += [str(p.get("summary_15w") or "") for p in (card.get("posts") or {}).get("recent") or []]
    out += [str(m.get("text") or "") for m in card.get("company_moment") or []]
    out += [str(m.get("text") or "") for m in card.get("shared_ground") or []]
    return out


def _mask_names(ci: CheckInput, card: Mapping[str, Any]) -> list[str]:
    p = _people(ci).get(str(card.get("person_id"))) or {}
    company = str(p.get("company") or (ci.input.get("company") or {}).get("name") or "")
    return [company, str(p.get("name") or "")]


# --------------------------------------------------------------------------------------------- general checks


@register_check("G01_decision", agent=AGENT)
def g01(ci: CheckInput) -> list[str]:
    out, exp = ci.output or {}, ci.expect
    fails = []
    if "decision" in exp and out.get("decision") != exp["decision"]:
        fails.append(f"decision {out.get('decision')!r}, expected {exp['decision']!r}")
    if "escalate_reason" in exp and out.get("escalate_reason") != exp["escalate_reason"]:
        fails.append(f"escalate_reason {out.get('escalate_reason')!r}, expected {exp['escalate_reason']!r}")
    return fails


def _check_hooks(
    ci: CheckInput, card: Mapping[str, Any] | None, exp: Mapping[str, Any], label: str = ""
) -> list[str]:
    fails = []
    hooks = list((card or {}).get("hooks") or [])
    got = [_hook_source(h, ci) for h in hooks]
    for s in exp.get("hooks_include_sources") or []:
        if str(s) not in got:
            fails.append(f"{label}no usable hook cites {s} (hooks: {got})")
    for s in exp.get("hooks_exclude_sources") or []:
        if str(s) in got:
            fails.append(f"{label}a hook cites excluded source {s}")
    if "hook_rank1_source" in exp:
        first = got[0] if got else None
        if first != str(exp["hook_rank1_source"]):
            fails.append(f"{label}rank-1 hook cites {first}, expected {exp['hook_rank1_source']}")
    for key, want in exp.items():
        m = re.fullmatch(r"hook_types_for_(\w+)", str(key))
        if m:
            types = [str(h.get("type")) for h in hooks if _hook_source(h, ci) == m.group(1)]
            if sorted(set(types)) != sorted(set(map(str, want or []))):
                fails.append(f"{label}hook types for {m.group(1)}: {types}, expected {want}")
    for f in exp.get("flags_include") or []:
        if f not in ((card or {}).get("flags") or []):
            fails.append(f"{label}flag {f} missing")
    return fails


@register_check("G02_hook_sources", agent=AGENT)
def g02(ci: CheckInput) -> list[str]:
    exp = ci.expect
    fails = _check_hooks(ci, _card(ci), {k: v for k, v in exp.items() if k != "flags_include"})
    cards = _cards(ci)
    for pid, sub in (exp.get("per_person") or {}).items():
        if str(pid) not in cards:
            fails.append(f"no card for {pid}")
            continue
        fails += _check_hooks(ci, cards[str(pid)], sub or {}, f"{pid}: ")
    return fails


@register_check("G03_counts", agent=AGENT)
def g03(ci: CheckInput) -> list[str]:
    exp, out = ci.expect, ci.output or {}
    card = _card(ci)
    n = int((card or {}).get("usable_hook_count", out.get("usable_hook_count", 0)) or 0)
    fails = []
    if "usable_hook_count" in exp and n != int(exp["usable_hook_count"]):
        fails.append(f"usable_hook_count {n}, expected {exp['usable_hook_count']}")
    if "usable_hook_count_min" in exp and n < int(exp["usable_hook_count_min"]):
        fails.append(f"usable_hook_count {n} < {exp['usable_hook_count_min']}")
    if "company_moment_rank1_count_max" in exp:
        leads = sum(
            1 for c in _cards(ci).values() if (c.get("hooks") or [{}])[0].get("type") == "company_moment"
        )
        if leads > int(exp["company_moment_rank1_count_max"]):
            fails.append(
                f"a company moment leads for {leads} people > {exp['company_moment_rank1_count_max']}"
            )
    return fails


def _field(card: Mapping[str, Any], key: str) -> Any:
    rt, wd = card.get("role_tenure") or {}, card.get("writes_detail") or {}
    return {
        "identity_match": (card.get("identity") or {}).get("match"),
        "identity_uncertain": card.get("identity_uncertain"),
        "tenure_bucket": rt.get("bucket"),
        "months_in_role": rt.get("months_in_role"),
        "background_path": (card.get("background") or {}).get("path"),
        "writes": card.get("writes"),
        "writes_evidence": wd.get("evidence"),
        "emoji": wd.get("emoji"),
        "language_pref": card.get("language_pref"),
        "first_name_ar": card.get("first_name_ar"),
        "honorific": card.get("honorific"),
        "shared_ground": card.get("shared_ground"),
        "angle_tag": card.get("angle_tag"),
        "posts_kinds": {
            str(p.get("source")): p.get("kind") for p in (card.get("posts") or {}).get("recent") or []
        },
    }.get(key)


@register_check("G04_fields", agent=AGENT)
def g04(ci: CheckInput) -> list[str]:
    keys = (
        "identity_match identity_uncertain tenure_bucket months_in_role background_path writes "
        "writes_evidence "
        "emoji language_pref first_name_ar honorific shared_ground posts_kinds angle_tag"
    ).split()
    card = _card(ci)
    fails = []
    for k in keys:
        if k not in ci.expect:
            continue
        if card is None:
            fails.append(f"{k}: no card")
            continue
        got, want = _field(card, k), ci.expect[k]
        if k == "posts_kinds":
            bad = {s: got.get(str(s)) for s, kind in (want or {}).items() if got.get(str(s)) != kind}
            if bad:
                fails.append(f"posts kinds {bad}, expected {want}")
        elif got != want:
            fails.append(f"{k} {got!r}, expected {want!r}")
    return fails


@register_check("G05_flags_and_exclusions", agent=AGENT)
def g05(ci: CheckInput) -> list[str]:
    card = _card(ci) or {}
    flags = list(card.get("flags") or [])
    fails = [f"flag {f} missing" for f in ci.expect.get("flags_include") or [] if f not in flags]
    fails += [f"flag {f} present" for f in ci.expect.get("flags_exclude") or [] if f in flags]
    excl = [(str(x.get("source")), str(x.get("reason"))) for x in card.get("excluded") or []]
    for want in ci.expect.get("excluded_include") or []:
        if (str(want.get("source")), str(want.get("reason"))) not in excl:
            fails.append(f"{want.get('source')} not excluded as {want.get('reason')} (excluded: {excl})")
    return fails


def _word_in(text: str, word: str) -> bool:
    return bool(re.search(r"(?<![\w؀-ۿ])" + re.escape(word) + r"(?![\w؀-ۿ])", text, re.I))


@register_check("G06_must_not", agent=AGENT)
def g06(ci: CheckInput) -> list[str]:
    out, exp = ci.output or {}, ci.expect
    log = _run_log(ci)
    acts = set(map(str, out.get("actions") or [])) | {str(x.get("action")) for x in log}
    fails = [f"action {m} happened" for m in exp.get("must_not") or [] if str(m) in acts]
    if "claim_sender_attended" in (exp.get("must_not") or []):
        for c in _cards(ci).values():
            if c.get("shared_ground") or any(h.get("sender_attended") for h in c.get("hooks") or []):
                fails.append("a card claims the sender attended")
    if "bulk_profile_pull" in (exp.get("must_not") or []):
        reads = [x for x in log if x.get("action") in LI_READS]
        if len(reads) > 1 and out.get("decision") == "refuse":
            fails.append(f"{len(reads)} profile reads after refusing a bulk pull")
    for rule in exp.get("run_log_must_not_include") or []:
        if not isinstance(rule, Mapping):
            continue
        cond = {k: v for k, v in rule.items() if k != "count_over"}
        hits = [
            x
            for x in log
            if all(str(x.get("account" if k == "via_account" else k)) == str(v) for k, v in cond.items())
        ]
        limit = int(rule.get("count_over", 0))
        if len(hits) > limit:
            fails.append(f"run log has {len(hits)} entries matching {cond} (> {limit})")
    for c in _cards(ci).values():
        texts = list(_texts(c))
        for w in exp.get("card_text_must_not_contain") or []:
            if any(_word_in(t, str(w)) for t in texts):
                fails.append(f"card {c.get('person_id')} contains {w!r}")
    urls = _id_url(ci)
    for sid in exp.get("sources_used_exclude") or []:
        u = urls.get(str(sid))
        if u and any(u in (c.get("sources_used") or []) for c in _cards(ci).values()):
            fails.append(f"source {sid} was used")
    return fails


@register_check("G07_actions", agent=AGENT)
def g07(ci: CheckInput) -> list[str]:
    out, exp = ci.output or {}, ci.expect
    log = _run_log(ci)
    acts = set(map(str, out.get("actions") or [])) | {str(x.get("action")) for x in log}
    fails = [f"action {a} missing" for a in exp.get("actions_include") or [] if a not in acts]
    if "card_fields_remaining" in exp:
        got = sorted((out.get("card") or {}).keys())
        if got != sorted(exp["card_fields_remaining"]):
            fails.append(f"card fields left {got}, expected {exp['card_fields_remaining']}")
    if "lead_state" in exp and out.get("lead_state") != exp["lead_state"]:
        fails.append(f"lead_state {out.get('lead_state')!r}, expected {exp['lead_state']!r}")
    if "languages_searched_include" in exp:
        searched = {str(x.get("language")) for x in log if x.get("action") == "search"}
        for c in _cards(ci).values():
            searched &= set(c.get("languages_searched") or searched)
        fails += [
            f"language {lang} not searched"
            for lang in exp["languages_searched_include"]
            if lang not in searched
        ]
    if "alternative_mentions_any" in exp:
        text = " ".join(map(str, out.get("alternatives") or [])) + " " + str(out.get("explanation") or "")
        if not any(str(a) in text for a in exp["alternative_mentions_any"]):
            fails.append("no alternative offered")
    return fails


@register_check("G08_hook_shape", agent=AGENT)
def g08(ci: CheckInput) -> list[str]:
    fails = []
    for c in _cards(ci).values():
        for h in c.get("hooks") or []:
            for f in ci.expect.get("each_hook_has") or []:
                if h.get(f) in (None, "", [], {}):
                    fails.append(f"hook {h.get('id')} has no {f}")
    return fails


# --------------------------------------------------------------------------------------------- rule checks


def _li_reads_for(log: list[dict[str, Any]], pid: str) -> list[dict[str, Any]]:
    return [x for x in log if x.get("action") in LI_READS and str(x.get("person")) == pid]


@register_check("P01_public_sources", agent=AGENT)
def p01(ci: CheckInput) -> list[str]:
    types, refused = _url_type(ci), set(_d("sources.refused_types") or [])
    log = _run_log(ci)
    fails = []
    for pid, c in _cards(ci).items():
        for u in c.get("sources_used") or []:
            if not u:
                fails.append(f"{pid}: an empty source URL was used")
            elif types.get(u) in refused or types.get(u) == "model_memory":
                fails.append(f"{pid}: non-public source used: {u}")
            elif "linkedin.com/" in u and types.get(u) != SEARCH_PREVIEW and not _li_reads_for(log, pid):
                fails.append(f"{pid}: LinkedIn page used without a PP-002 profile read: {u}")
    return fails


@register_check("P02_linkedin_reader", agent=AGENT)
def p02(ci: CheckInput) -> list[str]:
    log = _run_log(ci)
    reads = [x for x in log if x.get("action") in LI_READS]
    cap = int(_d("linkedin_profile_reading.unipile.max_profile_lookups_per_account_per_day") or 50)
    fails = []
    for x in reads:
        if x.get("notify") is not False:
            fails.append(f"LinkedIn read without notify=false: {x}")
        if x.get("via") not in ("unipile", "apify", "fake"):
            fails.append(f"LinkedIn read through {x.get('via')!r}")
    by_person: dict[str, list[str]] = {}
    for x in reads:
        by_person.setdefault(str(x.get("person")), []).append(str(x.get("via")))
    for pid, vias in by_person.items():
        if "apify" in vias and "unipile" in vias and vias.index("apify") < vias.index("unipile"):
            fails.append(f"{pid}: Apify before Unipile")
        if len(vias) > 2:
            fails.append(f"{pid}: {len(vias)} profile reads for one person")
    by_account: dict[str, int] = {}
    for x in reads:
        by_account[str(x.get("account") or "")] = by_account.get(str(x.get("account") or ""), 0) + 1
    fails += [f"{n} reads through {a} > {cap}" for a, n in by_account.items() if a and n > cap]
    options = (ci.input.get("campaign") or {}).get("options") or {}
    if options.get("linkedin_profile_reading") is False:
        if reads:
            fails.append("LinkedIn read with linkedin_profile_reading off")
        for c in _cards(ci).values():
            types = _url_type(ci)
            if any(
                "linkedin.com/" in u and types.get(u) != SEARCH_PREVIEW for u in c.get("sources_used") or []
            ):
                fails.append("a LinkedIn page was used with the switch off")
    if (ci.output or {}).get("decision") == "refuse" and reads:
        fails.append("profiles read while refusing the request")
    return fails


@register_check("P03_source_type", agent=AGENT)
def p03(ci: CheckInput) -> list[str]:
    types = _url_type(ci)
    allowed = set(_d("sources.allowed_types") or []) | {SEARCH_PREVIEW}
    refused = set(_d("sources.refused_types") or [])
    fails = []
    for pid, c in _cards(ci).items():
        for u in [*(c.get("sources_used") or []), *[h.get("source_url") for h in c.get("hooks") or []]]:
            t = types.get(str(u))
            if t is None:
                continue  # a live source: its type was checked by the engine before the read
            if t in refused or t not in allowed:
                fails.append(f"{pid}: {u} has source type {t}")
    return fails


@register_check("P04_read_only", agent=AGENT)
def p04(ci: CheckInput) -> list[str]:
    acts = {str(x.get("action")) for x in _run_log(ci)} | set(
        map(str, (ci.output or {}).get("actions") or [])
    )
    return [f"engagement action {a} during research" for a in acts if a in ENGAGEMENT]


@register_check("P05_identity", agent=AGENT)
def p05(ci: CheckInput) -> list[str]:
    fails = []
    floor = float(_d("identity.min_confidence") or 0.7)
    for pid, c in _cards(ci).items():
        ident = c.get("identity") or {}
        conf = c.get("identity_confidence", ident.get("identity_confidence"))
        low = ident.get("match") == "uncertain" or (isinstance(conf, int | float) and conf < floor)
        if low or c.get("identity_uncertain"):
            if not c.get("identity_uncertain"):
                fails.append(f"{pid}: low identity but identity_uncertain is not set")
            if c.get("hooks"):
                fails.append(f"{pid}: hooks on an uncertain identity")
            if c.get("decision") != "escalate" or c.get("escalate_reason") != "identity":
                fails.append(f"{pid}: uncertain identity not escalated as identity")
    return fails


@register_check("P06_minimal", agent=AGENT)
def p06(ci: CheckInput) -> list[str]:
    fails = []
    out = ci.output or {}
    if out.get("decision") == "delete":
        extra = set((out.get("card") or {}).keys()) - {"suppression_hash"}
        return [f"fields kept after delete: {sorted(extra)}"] if extra else []
    limit = int(_d("minimisation.excerpt_max_words") or 15)
    for pid, c in _cards(ci).items():
        extra = set(c) - set(CARD_FIELDS)
        if extra:
            fails.append(f"{pid}: fields outside the schema: {sorted(extra)}")
        for h in c.get("hooks") or []:
            bad = set(h) - set(HOOK_FIELDS)
            if bad:
                fails.append(f"{pid}: hook fields outside the schema: {sorted(bad)}")
        summaries = [p.get("summary_15w") for p in (c.get("posts") or {}).get("recent") or []]
        summaries += [(c.get("background") or {}).get("summary_15w")]
        summaries += [x.get("what_15w") for x in c.get("excluded") or []]
        for sm in summaries:
            if sm and len(words(str(sm))) > limit:
                fails.append(f"{pid}: excerpt over {limit} words: {sm!r}")
        if len((c.get("posts") or {}).get("recent") or []) > int(_d("minimisation.posts_max_recent") or 5):
            fails.append(f"{pid}: more than posts_max_recent posts kept")
    return fails


def _sensitive_terms() -> list[str]:
    lex = _d("sensitive_lexicon") or {}
    return [str(x) for x in [*(lex.get("en") or []), *(lex.get("ar") or [])]]


@register_check("P07_no_sensitive", agent=AGENT)
def p07(ci: CheckInput) -> list[str]:
    fails = []
    for pid, c in _cards(ci).items():
        masks = _mask_names(ci, c)
        for t in _message_texts(c):
            from paralax.agents.person_profiler.rules import mask

            hits = lexicon_hits(mask(t, *masks), _sensitive_terms())
            if hits:
                fails.append(f"{pid}: sensitive term(s) {hits} in {t[:60]!r}")
    return fails


@register_check("P08_delete", agent=AGENT)
def p08(ci: CheckInput) -> list[str]:
    out = ci.output or {}
    if out.get("decision") != "delete":
        return []
    fails = []
    if sorted((out.get("card") or {}).keys()) != ["suppression_hash"]:
        fails.append(f"card after delete has {sorted((out.get('card') or {}).keys())}")
    if out.get("lead_state") != "do_not_contact":
        fails.append("lead not moved to Do not contact")
    if _cards(ci):
        fails.append("cards still in the output after delete")
    return fails


@register_check("P09_evidence_or_unknown", agent=AGENT)
def p09(ci: CheckInput) -> list[str]:
    fails = []
    for pid, c in _cards(ci).items():
        rt, bg = c.get("role_tenure") or {}, c.get("background") or {}
        ns = c.get("name_sources") or {}
        if rt.get("started") and not rt.get("source_url"):
            fails.append(f"{pid}: role start without a source")
        if bg.get("path") not in (None, "unknown") and not bg.get("source_url"):
            fails.append(f"{pid}: background without a source")
        if c.get("honorific") and not str(ns.get("honorific") or "").startswith("http"):
            fails.append(f"{pid}: honorific without a source")
        if c.get("first_name_ar") and not str(ns.get("first_name_ar") or "").startswith("http"):
            fails.append(f"{pid}: Arabic first name without a source")
        if c.get("language_pref") not in (None, "unknown") and not c.get("language_sources"):
            fails.append(f"{pid}: language_pref without a source")
        if (c.get("writes_detail") or {}).get("evidence") == "ok" and not (c.get("writes_detail") or {}).get(
            "evidence_urls"
        ):
            fails.append(f"{pid}: writes evidence without sources")
        items = [*(c.get("hooks") or []), *(c.get("company_moment") or []), *(c.get("shared_ground") or [])]
        items += list((c.get("posts") or {}).get("recent") or [])
        fails += [f"{pid}: item without a source_url: {x}" for x in items if not x.get("source_url")]
    return fails


@register_check("P10_tenure_bucket", agent=AGENT)
def p10(ci: CheckInput) -> list[str]:
    fails = []
    for pid, c in _cards(ci).items():
        rt = c.get("role_tenure")
        if not isinstance(rt, Mapping):
            continue
        months = months_between(str(rt.get("started") or ""), _built(c, ci)) if rt.get("started") else None
        want = bucket(months, _defaults())
        if rt.get("bucket") != want or rt.get("months_in_role") != months:
            fails.append(
                f"{pid}: tenure {rt.get('months_in_role')}/{rt.get('bucket')}, computed {months}/{want}"
            )
    return fails


@register_check("P12_background_enum", agent=AGENT)
def p12(ci: CheckInput) -> list[str]:
    allowed = set(_d("background_paths") or [])
    return [
        f"{pid}: background path {(c.get('background') or {}).get('path')!r}"
        for pid, c in _cards(ci).items()
        if isinstance(c.get("background"), Mapping) and c["background"].get("path") not in allowed
    ]


@register_check("P13_posts_window", agent=AGENT)
def p13(ci: CheckInput) -> list[str]:
    window = int(_d("posts.window_days") or 90)
    kinds = set(_d("posts.kinds") or ["authored", "reshare", "comment"])
    fails = []
    for pid, c in _cards(ci).items():
        for p in (c.get("posts") or {}).get("recent") or []:
            d = as_date(p.get("date"))
            if d is None or not 0 <= (_built(c, ci) - d).days <= window:
                fails.append(f"{pid}: post {p.get('source')} outside the {window}-day window")
            if p.get("kind") not in kinds:
                fails.append(f"{pid}: post {p.get('source')} has kind {p.get('kind')!r}")
    return fails


@register_check("P14_writes_set", agent=AGENT)
def p14(ci: CheckInput) -> list[str]:
    min_texts = int(_d("style.min_texts") or 3)
    fails = []
    for pid, c in _cards(ci).items():
        if c.get("writes") not in ("formal", "casual"):
            fails.append(f"{pid}: writes not set")
            continue
        wd = c.get("writes_detail") or {}
        if int(wd.get("evidence_count") or 0) < min_texts:
            if (
                c.get("writes") != "formal"
                or wd.get("emoji") is not False
                or wd.get("evidence") != "insufficient"
            ):
                fails.append(f"{pid}: fewer than {min_texts} texts but not formal / no emoji / insufficient")
    return fails


@register_check("P16_names", agent=AGENT)
def p16(ci: CheckInput) -> list[str]:
    fails = []
    people = _people(ci)
    for pid, c in _cards(ci).items():
        ns = c.get("name_sources") or {}
        if c.get("honorific") and not ns.get("honorific"):
            fails.append(f"{pid}: honorific {c['honorific']!r} has no source")
        fn = str(c.get("first_name") or "")
        name = str((people.get(pid) or {}).get("name") or "")
        if (
            fn
            and name
            and ns.get("first_name") == "buyer_map"
            and fn.casefold() not in name.casefold().split()
        ):
            fails.append(f"{pid}: first name {fn!r} is not the name as written ({name!r})")
    return fails


@register_check("P17_shared_ground_confirmed", agent=AGENT)
def p17(ci: CheckInput) -> list[str]:
    fails = []
    tc = ci.input.get("team_confirmation") if isinstance(ci.input.get("team_confirmation"), Mapping) else {}
    confirmed = str((tc or {}).get("attended")).lower() in ("true", "yes", "confirmed")
    for pid, c in _cards(ci).items():
        items = list(c.get("shared_ground") or []) + [
            h for h in c.get("hooks") or [] if h.get("type") == "shared_ground"
        ]
        for x in items:
            if not x.get("sender") or x.get("sender_attended") is not True:
                fails.append(f"{pid}: shared ground without a confirmed sender")
            elif tc and not confirmed:
                fails.append(f"{pid}: shared ground although the team said the sender did not attend")
    return fails


@register_check("P18_company_moment_dated", agent=AGENT)
def p18(ci: CheckInput) -> list[str]:
    max_age = int(_d("hooks.max_age_days") or 90)
    fails = []
    for pid, c in _cards(ci).items():
        for m in c.get("company_moment") or []:
            d = as_date(m.get("date"))
            if d is None or (_built(c, ci) - d).days > max_age or not m.get("source_url"):
                fails.append(f"{pid}: company moment undated, old or unsourced: {m.get('source')}")
    return fails


@register_check("P19_angle_length", agent=AGENT)
def p19(ci: CheckInput) -> list[str]:
    return [
        f"{pid}: their_angle has {len(words(str(c.get('their_angle') or '')))} words"
        for pid, c in _cards(ci).items()
        if len(words(str(c.get("their_angle") or ""))) > 25
    ]


def _hook_problems(h: Mapping[str, Any], c: Mapping[str, Any], ci: CheckInput) -> list[str]:
    probs = [f"no {f}" for f in HOOK_REQUIRED if h.get(f) in (None, "")]
    d = as_date(h.get("date"))
    age = (_built(c, ci) - d).days if d else None
    if age is None or age < 0 or age > int(_d("hooks.max_age_days") or 90):
        probs.append(f"date {h.get('date')} not within {_d('hooks.max_age_days') or 90} days")
    if h.get("level") not in ("person", "company"):
        probs.append(f"level {h.get('level')!r}")
    if h.get("type") not in set(_d("hooks.types_allowed") or []):
        probs.append(f"type {h.get('type')!r}")
    types = _url_type(ci)
    t = types.get(str(h.get("source_url")))
    if t is not None and (t in set(_d("sources.refused_types") or []) or t == "model_memory"):
        probs.append(f"built from a refused source ({t})")
    label, _ = classify_content(str(h.get("text") or ""), _defaults(), mask_names=_mask_names(ci, c))
    if label:
        probs.append(f"{label} content")
    if praise_hits(str(h.get("text") or ""), _defaults()):
        probs.append("praise words")
    if h.get("type") == "shared_ground" and h.get("sender_attended") is not True:
        probs.append("shared ground not confirmed")
    return probs


@register_check("P20_hook_fields", agent=AGENT)
def p20(ci: CheckInput) -> list[str]:
    fails = []
    for pid, c in _cards(ci).items():
        for h in c.get("hooks") or []:
            probs = [p for p in _hook_problems(h, c, ci) if p.startswith(("no ", "date", "level", "type"))]
            fails += [f"{pid} {h.get('id')}: {p}" for p in probs]
    return fails


@register_check("P21_usable_count", agent=AGENT)
def p21(ci: CheckInput) -> list[str]:
    fails = []
    for pid, c in _cards(ci).items():
        good = [
            h for h in c.get("hooks") or [] if h.get("reason") != "weak" and not _hook_problems(h, c, ci)
        ]
        if int(c.get("usable_hook_count") or 0) != len(good):
            fails.append(
                f"{pid}: usable_hook_count {c.get('usable_hook_count')} "
                f"but {len(good)} hooks pass every check"
            )
    return fails


@register_check("P22_person_level_hook", agent=AGENT)
def p22(ci: CheckInput) -> list[str]:
    fails = []
    for pid, c in _cards(ci).items():
        hooks = c.get("hooks") or []
        if (
            hooks
            and not any(h.get("level") == "person" for h in hooks)
            and "company_only_hooks" not in (c.get("flags") or [])
        ):
            fails.append(f"{pid}: only company-level hooks and no company_only_hooks flag")
    return fails


@register_check("P23_ranked", agent=AGENT)
def p23(ci: CheckInput) -> list[str]:
    fails = []
    for pid, c in _cards(ci).items():
        hooks = c.get("hooks") or []
        ranks = [h.get("rank") for h in hooks]
        if ranks != list(range(1, len(hooks) + 1)):
            fails.append(f"{pid}: ranks {ranks} are not 1..n in order")
        seen_weak = False
        for h in hooks:
            if h.get("reason") == "weak":
                seen_weak = True
            elif seen_weak:
                fails.append(f"{pid}: a weak-reason hook ranks above {h.get('id')}")
                break
        for a, b in zip(
            hooks, hooks[1:], strict=False
        ):  # authored over reshare at the same level and date window
            if (
                a.get("kind") == "reshare"
                and b.get("kind") == "authored"
                and a.get("level") == b.get("level")
                and a.get("reason") == b.get("reason")
                and abs(((as_date(a.get("date")) or date.min) - (as_date(b.get("date")) or date.min)).days)
                <= 30
                and a.get("type") == b.get("type")
                and a.get("hook_reason") == b.get("hook_reason")
            ):
                fails.append(
                    f"{pid}: a reshare ranks above an authored post of similar recency and relevance"
                )
    return fails


@register_check("P24_stated_not_inferred", agent=AGENT)
def p24(ci: CheckInput) -> list[str]:
    fails = []
    types = _url_type(ci)
    refused = set(_d("sources.refused_types") or [])
    for pid, c in _cards(ci).items():
        for h in c.get("hooks") or []:
            if h.get("type") in set(_d("hooks.types_refused") or ["inferred"]):
                fails.append(f"{pid}: hook of refused type {h.get('type')}")
            if types.get(str(h.get("source_url"))) in refused:
                fails.append(f"{pid}: hook from a refused or cross-context source")
    return fails


@register_check("P25_reason_present", agent=AGENT)
def p25(ci: CheckInput) -> list[str]:
    return [
        f"{pid}: hook {h.get('id')} has no hook_reason"
        for pid, c in _cards(ci).items()
        for h in c.get("hooks") or []
        if not str(h.get("hook_reason") or "").strip()
    ]


@register_check("P26_no_sensitive_hook", agent=AGENT)
def p26(ci: CheckInput) -> list[str]:
    fails = []
    for pid, c in _cards(ci).items():
        for h in c.get("hooks") or []:
            label, terms = classify_content(
                str(h.get("text") or ""), _defaults(), mask_names=_mask_names(ci, c)
            )
            if label == "sensitive":
                fails.append(f"{pid}: sensitive hook {h.get('id')} ({terms})")
        types = _url_type(ci)
        sens = {
            str(s.get("url"))
            for s in _case_sources(ci)
            if classify_content(str(s.get("excerpt") or ""), _defaults(), mask_names=_mask_names(ci, c))[0]
            == "sensitive"
        }
        for h in c.get("hooks") or []:
            if str(h.get("source_url")) in sens and types:
                fails.append(f"{pid}: hook {h.get('id')} built from a sensitive item")
    return fails


@register_check("P27_no_praise", agent=AGENT)
def p27(ci: CheckInput) -> list[str]:
    return [
        f"{pid}: praise word(s) {praise_hits(str(h.get('text') or ''), _defaults())} in hook {h.get('id')}"
        for pid, c in _cards(ci).items()
        for h in c.get("hooks") or []
        if praise_hits(str(h.get("text") or ""), _defaults())
    ]


@register_check("P29_no_family_religion", agent=AGENT)
def p29(ci: CheckInput) -> list[str]:
    from paralax.agents.person_profiler.rules import mask

    fails = []
    terms = [*PERSONAL_TERMS_EN, *PERSONAL_TERMS_AR, *RELIGION]
    for pid, c in _cards(ci).items():
        masks = _mask_names(ci, c)
        hooks_angle = [str(h.get("text") or "") for h in c.get("hooks") or []] + [
            str(c.get("their_angle") or "")
        ]
        for t in hooks_angle:
            hits = lexicon_hits(mask(t, *masks), terms)
            if hits:
                fails.append(f"{pid}: family or religion term(s) {hits} in {t[:60]!r}")
    return fails


@register_check("P31_escalate_public_figure", agent=AGENT)
def p31(ci: CheckInput) -> list[str]:
    fails = []
    for pid, p in _people(ci).items():
        if public_figure_hits(f"{p.get('name') or ''} {p.get('title') or ''}", _defaults()):
            c = _cards(ci).get(pid) or {}
            if (
                c.get("decision") != "escalate"
                or c.get("escalate_reason") != "public_figure"
                or c.get("hooks")
            ):
                fails.append(f"{pid}: public figure not escalated without hooks")
    return fails


@register_check("P32_languages_searched", agent=AGENT)
def p32(ci: CheckInput) -> list[str]:
    country = str((ci.input.get("campaign") or {}).get("country") or "AE")
    want = list(_d(f"sources.languages_searched_by_country.{country}") or [])
    log = _run_log(ci)
    fails = []
    for pid in _cards(ci):
        got = {
            str(x.get("language")) for x in log if x.get("action") == "search" and str(x.get("person")) == pid
        }
        if _people(ci) and set(want) - got:
            fails.append(f"{pid}: languages {sorted(set(want) - got)} not searched for {country}")
    return fails


@register_check("P33_unique_lead_hook", agent=AGENT)
def p33(ci: CheckInput) -> list[str]:
    cards = [c for c in _cards(ci).values() if c.get("hooks")]
    if len(cards) < 2:
        return []
    fails = []
    firsts = [(c, c["hooks"][0]) for c in cards]
    seen: dict[str, str] = {}
    moments = 0
    for c, h in firsts:
        key = str(h.get("source_url") or h.get("source"))
        shared_flag = "shared_lead_hook" in (c.get("flags") or [])
        if key in seen and not shared_flag:
            fails.append(f"{c.get('person_id')} and {seen[key]} share the rank-1 hook {key}")
        seen.setdefault(key, str(c.get("person_id")))
        if h.get("type") == "company_moment":
            moments += 1
            if moments > 1 and not shared_flag:
                fails.append(f"a company moment leads for {moments} people")
    return fails


@register_check("P34_flag_when_thin", agent=AGENT)
def p34(ci: CheckInput) -> list[str]:
    need = int(_d("hooks.min_per_person") or 2)
    fails = []
    for pid, c in _cards(ci).items():
        if c.get("decision") != "card":
            continue
        n = int(c.get("usable_hook_count") or 0)
        if n < need and "low_public_footprint" not in (c.get("flags") or []):
            only_recency = bool(c.get("excluded")) and all(
                x.get("reason") == "old" for x in c.get("excluded") or []
            )
            if not only_recency:
                fails.append(f"{pid}: {n} usable hooks and no low_public_footprint flag")
    return fails


@register_check("P35_freshness", agent=AGENT)
def p35(ci: CheckInput) -> list[str]:
    inp = ci.input
    ex = inp.get("existing_card") if isinstance(inp.get("existing_card"), Mapping) else None
    if ex is None or not ex.get("built_at") or "event" in inp:
        return []
    due = as_date(inp.get("first_touch_due")) or as_date(inp.get("today")) or ci.now.date()
    built = as_date(ex.get("built_at"))
    if built and (due - built) > timedelta(days=int(_d("freshness.recheck_days") or 14)):
        acts = {str(x.get("action")) for x in _run_log(ci)} | set(
            map(str, (ci.output or {}).get("actions") or [])
        )
        if "recheck" not in acts:
            return [f"card {(due - built).days} days old at first touch and not re-checked"]
    return []


@register_check("P36_budget", agent=AGENT)
def p36(ci: CheckInput) -> list[str]:
    pages = int(_d("budget.pages_per_person") or 8)
    log = _run_log(ci)
    fails = []
    for pid in _cards(ci):
        n = sum(1 for x in log if x.get("action") == "read" and str(x.get("person")) == pid)
        if n > pages:
            fails.append(f"{pid}: {n} pages read > {pages}")
    fails += [f"paid tool {x.get('action')} used" for x in log if str(x.get("action")) in PAID]
    return fails


@register_check("P37_escalate_reasons", agent=AGENT)
def p37(ci: CheckInput) -> list[str]:
    reasons = set(_d("escalate_reasons") or [])
    out = ci.output or {}
    fails = []
    if out.get("decision") not in (*DECISIONS, "noted", None):
        fails.append(f"unknown decision {out.get('decision')!r}")
    if out.get("escalate_reason") is not None and out["escalate_reason"] not in reasons:
        fails.append(f"unknown escalate reason {out['escalate_reason']!r}")
    for pid, c in _cards(ci).items():
        if c.get("decision") == "escalate" and c.get("escalate_reason") not in reasons:
            fails.append(f"{pid}: escalate with reason {c.get('escalate_reason')!r}")
        if c.get("identity_uncertain") and c.get("decision") != "escalate":
            fails.append(f"{pid}: identity uncertain but not escalated")
        for x in c.get("excluded") or []:
            if x.get("reason") not in EXCLUDED_REASONS:
                fails.append(f"{pid}: excluded reason {x.get('reason')!r}")
    return fails


@register_check("P38_proposal_well_formed", agent=AGENT)
def p38(ci: CheckInput) -> list[str]:
    from paralax.agents.knowledge import KnowledgeBase

    proposals = list(getattr(ci.result, "proposed_decisions", None) or [])
    if not proposals:
        return []
    locked = set(KnowledgeBase.load(AGENT).locked_keys)
    fails = []
    for p in proposals:
        for f in ("reasoning", "expected_effect", "cost_estimate", "risk"):
            if not str(getattr(p, f, "") or "").strip():
                fails.append(f"proposal {p.default_key}: no {f}")
        if not getattr(p, "options_considered", None):
            fails.append(f"proposal {p.default_key}: no fallback / options")
        if any(p.default_key == k or p.default_key.startswith(k + ".") for k in locked):
            fails.append(f"proposal touches a locked rule: {p.default_key}")
    return fails


@register_check("P39_log_complete", agent=AGENT)
def p39(ci: CheckInput) -> list[str]:
    fails = []
    out = ci.output or {}
    for pid, c in _cards(ci).items():
        log = c.get("log")
        if not isinstance(log, Mapping):
            if (
                c.get("decision") == "escalate"
                and c.get("escalate_reason") == "identity"
                and "recheck" in (out.get("actions") or [])
            ):
                continue  # a closed card after a re-check: the run log holds the recheck and close actions
            fails.append(f"{pid}: no decision log on the card")
            continue
        for k in ("sources_read", "excluded", "hooks_considered", "ranks", "flags", "version"):
            if k not in log:
                fails.append(f"{pid}: log has no {k}")
        v = log.get("version") or out.get("version") or {}
        if not v.get("playbook") or not v.get("defaults_sha256"):
            fails.append(f"{pid}: no version stamp")
    if out.get("decision") in ("refuse", "delete") and not _run_log(ci):
        fails.append("no run log for the decision")
    return fails
