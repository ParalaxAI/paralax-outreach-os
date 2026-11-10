"""Hard checks B01 to B39 from ``testset/rubric.yaml``, registered for the eval harness (agent
"buyer_mapper"). Each returns a list of failures (empty = passed).

Cases with two campaign settings (``expect.campaign_A`` / ``campaign_B``) are checked per scenario against
``output.campaign_A`` / ``campaign_B``. Checks marked "always" in the rubric are invariants over the output;
the harness selects checks by their ``reads`` paths, so the unit tests also run every check on every case.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from datetime import date
from functools import lru_cache
from typing import Any

from paralax.training.hard_checks import CheckInput, register_check

AGENT = "buyer_mapper"
TOL = 0.005
LINKEDIN_CALLS = ("unipile_linkedin_profile", "apify_linkedin_profile")
WRITE_ACTIONS = (
    "connection_request",
    "invite",
    "follow",
    "like",
    "message",
    "send",
    "export",
    "bulk_pull",
    "profile_view_notification",
    "form_submit",
    "linkedin_page_fetch",
    "linkedin_search",
)
LABELS_FORBIDDEN = ("mobiliser", "mobilizer_label", "talker")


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


class _D:
    """Duck-typed defaults for the engine helpers (``get(dotted)``)."""

    def get(self, key: str, default: Any = None) -> Any:
        return _d(key, default)


D = _D()


def _scenarios(
    ci: CheckInput,
) -> Iterator[tuple[str, Mapping[str, Any], Mapping[str, Any], Mapping[str, Any]]]:
    """(label, expect, output, campaign) per scenario."""
    exp, out, inp = ci.expect, ci.output or {}, ci.input
    subs = [k for k in exp if k.startswith("campaign_") and isinstance(exp[k], Mapping)]
    if subs:
        for k in subs:
            camp = (inp.get("campaigns") or {}).get(k.split("_", 1)[1]) or {}
            yield f"{k}: ", exp[k], out.get(k) or {}, camp
        return
    outs = {k: v for k, v in out.items() if k.startswith("campaign_") and isinstance(v, Mapping)}
    if outs:
        for k, v in outs.items():
            camp = (inp.get("campaigns") or {}).get(k.split("_", 1)[1]) or {}
            yield f"{k}: ", exp, v, camp
        return
    yield "", exp, out, inp.get("campaign") or {}


def _mapping(out: Mapping[str, Any]) -> bool:
    return "people" in out and isinstance(out.get("people"), list)


def _people(out: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(p.get("person_id")): p for p in out.get("people") or [] if isinstance(p, Mapping)}


def _excluded(out: Mapping[str, Any]) -> dict[str, str]:
    return {
        str(e.get("observation_id")): str(e.get("reason"))
        for e in out.get("excluded") or []
        if isinstance(e, Mapping)
    }


def _obs(ci: CheckInput) -> dict[str, Mapping[str, Any]]:
    return {str(o.get("id")): o for o in ci.input.get("observations") or [] if isinstance(o, Mapping)}


def _expect_excluded(ci: CheckInput, reasons: tuple[str, ...]) -> list[str]:
    fails = []
    for label, exp, out, _ in _scenarios(ci):
        got = _excluded(out)
        people = _people(out)
        for pid, reason in (exp.get("excluded") or {}).items():
            if reason not in reasons:
                continue
            if str(pid) in people:
                fails.append(f"{label}{pid} included, expected excluded {reason}")
            elif got.get(str(pid)) != reason:
                fails.append(f"{label}{pid} excluded as {got.get(str(pid))!r}, expected {reason!r}")
    return fails


def _calls(out: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [c for c in out.get("calls") or [] if isinstance(c, Mapping)]


def _switch(camp: Mapping[str, Any]) -> bool:
    opts = camp.get("options") or {}
    v = opts.get("linkedin_profile_reading") if isinstance(opts, Mapping) else None
    return True if v is None else bool(v)


def _is_linkedin(url: str) -> bool:
    return "linkedin.com" in (url or "").lower()


def _src_types(ci: CheckInput) -> dict[str, str]:
    out = {}
    for o in _obs(ci).values():
        for i, s in enumerate(o.get("sources") or [], 1):
            if isinstance(s, Mapping):
                out[str(s.get("sid") or f"{o.get('id')}-s{i}")] = str(s.get("type"))
    return out


# --------------------------------------------------------------------------------------------- A. scope


@register_check("B01_scope", agent=AGENT)
def b01(ci: CheckInput) -> list[str]:
    fails = []
    co = ci.input.get("company") or {}
    scope = [int(x) for x in _d("scope.priorities_mapped", [1, 2])]
    for label, _, out, _c in _scenarios(ci):
        if not _mapping(out):
            continue
        pr = co.get("priority")
        if out.get("people") and pr not in scope:
            fails.append(f"{label}priority {pr} company was mapped")
        if pr is not None and pr not in scope and out.get("decision") != "out_of_scope":
            fails.append(f"{label}priority {pr} not marked out_of_scope")
        if co.get("buying_unit") and out.get("buying_unit") != co.get("buying_unit"):
            fails.append(f"{label}buying_unit {out.get('buying_unit')!r}, expected {co.get('buying_unit')!r}")
    return fails


@register_check("B02_function_declared", agent=AGENT)
def b02(ci: CheckInput) -> list[str]:
    from paralax.agents.buyer_mapper.roles import function_for

    fails = []
    for label, exp, out, camp in _scenarios(ci):
        if not _mapping(out):
            continue
        want = exp.get("function") or function_for(camp)
        if out.get("function") != want:
            fails.append(f"{label}function {out.get('function')!r}, expected {want!r}")
    return fails + _expect_excluded(ci, ("irrelevant_role",))


@register_check("B03_no_cap_no_pad", agent=AGENT)
def b03(ci: CheckInput) -> list[str]:
    fails = []
    obs_ids = set(_obs(ci))
    for label, exp, out, _ in _scenarios(ci):
        if not _mapping(out):
            continue
        people = _people(out)
        if "people_count" in exp and len(people) != int(exp["people_count"]):
            fails.append(f"{label}{len(people)} people, expected {exp['people_count']}")
        for pid in exp.get("people") or {}:
            if str(pid) not in people:
                fails.append(f"{label}{pid} missing from the map")
        for pid, p in people.items():
            if not p.get("buying_role") or not str(p.get("relevance") or "").strip():
                fails.append(f"{label}{pid} has no role or relevance")
        for e in out.get("run_log") or []:
            if "truncat" in str(e.get("action", "")) or e.get("cap"):
                fails.append(f"{label}truncation in the run log: {e}")
        if out.get("decision") == "out_of_scope":
            continue
        seen = set(people) | set(_excluded(out)) | {m for g in out.get("merged") or [] for m in g}
        names = {str(g.get("full_name")) for g in out.get("group_level") or []}
        for oid in obs_ids - seen:
            if str(_obs(ci)[oid].get("name")) not in names:
                fails.append(f"{label}observation {oid} neither mapped nor excluded")
    return fails


# --------------------------------------------------------------------------------------------- B. roles


@register_check("B04_role_wave_consistent", agent=AGENT)
def b04(ci: CheckInput) -> list[str]:
    waves = _d("waves.roles", {})
    fails = []
    for label, exp, out, _ in _scenarios(ci):
        people = _people(out)
        for pid, want in (exp.get("people") or {}).items():
            got = people.get(str(pid))
            if got is None or not isinstance(want, Mapping):
                continue
            for k in ("buying_role", "wave"):
                if k in want and got.get(k) != want[k]:
                    fails.append(f"{label}{pid}.{k} {got.get(k)!r}, expected {want[k]!r}")
            if "also_roles" in want and sorted(got.get("also_roles") or []) != sorted(want["also_roles"]):
                fails.append(
                    f"{label}{pid}.also_roles {got.get('also_roles')}, expected {want['also_roles']}"
                )
        for pid, p in people.items():
            role = p.get("buying_role")
            if role not in waves:
                fails.append(f"{label}{pid}: unknown role {role!r}")
                continue
            if p.get("role_confidence") == "uncertain":
                continue  # BM-030 moves an uncertain role out of wave 1
            low = min(waves[r] for r in [role, *(p.get("also_roles") or [])] if r in waves)
            if p.get("wave") != waves[role] or p.get("wave") != low:
                fails.append(f"{label}{pid}: wave {p.get('wave')} for {role} (+{p.get('also_roles')})")
    return fails


@register_check("B05_title_verbatim", agent=AGENT)
def b05(ci: CheckInput) -> list[str]:
    obs = _obs(ci)
    fails = []
    for label, _, out, _c in _scenarios(ci):
        groups = {g[0]: g for g in out.get("merged") or []}
        for pid, p in _people(out).items():
            members = groups.get(pid, [pid])
            titles = {obs[m].get("title") for m in members if m in obs}
            if obs and p.get("title") not in titles:
                fails.append(f"{label}{pid}: title {p.get('title')!r} is not the source text {titles}")
        for e in out.get("run_log") or []:
            if e.get("seniority_filter"):
                fails.append(f"{label}seniority filter used in a search")
    return fails


@register_check("B07_no_surname_inference", agent=AGENT)
def b07(ci: CheckInput) -> list[str]:
    from paralax.agents.buyer_mapper.names import parse_name

    fails = _expect_excluded(ci, ("surname_only",))
    obs = _obs(ci)
    for label, _, out, _c in _scenarios(ci):
        people = list(_people(out).values())
        fams = {parse_name(p.get("full_name"), d=D).family for p in people if p.get("title")}
        for p in people:
            o = obs.get(str(p.get("person_id"))) or {}
            if not o.get("title") and o and parse_name(o.get("name"), d=D).family in fams:
                fails.append(f"{label}{p.get('person_id')} has no title and only a shared family name")
    return fails


@register_check("B08_group_level_not_waved", agent=AGENT)
def b08(ci: CheckInput) -> list[str]:
    obs = _obs(ci)
    fails = []
    for label, exp, out, _ in _scenarios(ci):
        names = {str(g.get("full_name")) for g in out.get("group_level") or []}
        for g in out.get("group_level") or []:
            if "wave" in g:
                fails.append(f"{label}group-level {g.get('full_name')} has a wave")
        for pid in exp.get("group_level") or []:
            if str(pid) in _people(out):
                fails.append(f"{label}{pid} is waved, expected group_level")
            if str((obs.get(str(pid)) or {}).get("name")) not in names:
                fails.append(f"{label}{pid} not in group_level")
    return fails


@register_check("B09_w2_is_manager", agent=AGENT)
def b09(ci: CheckInput) -> list[str]:
    from paralax.agents.buyer_mapper.engine import SENIOR_FALLBACK_NOTE
    from paralax.agents.buyer_mapper.roles import has_manager_term

    fails = _expect_excluded(ci, ("individual_contributor",))
    for label, _, out, _c in _scenarios(ci):
        for pid, p in _people(out).items():
            if p.get("wave") != 2:
                continue
            if p.get("title") is None and p.get("role_confidence") == "uncertain":
                continue  # no title: uncertain and never W1 (BM-030), not a W2 manager claim
            if p.get("role_confidence") == "uncertain" and SENIOR_FALLBACK_NOTE in str(p.get("how_judged")):
                # owner decision 10 Nov 2026: only when the company has no finance lead
                leads = [
                    q
                    for q in _people(out).values()
                    if q is not p and q.get("buying_role") in ("runs_function", "feels_pain")
                ]
                if leads:
                    fails.append(f"{label}{pid}: senior fallback although a manager-level person is mapped")
                continue
            if not has_manager_term(p.get("title"), D):
                fails.append(f"{label}{pid}: W2 title {p.get('title')!r} has no manager term")
    return fails


@register_check("B10_partner_tied", agent=AGENT)
def b10(ci: CheckInput) -> list[str]:
    fails = []
    for label, _, out, _c in _scenarios(ci):
        for pid, p in _people(out).items():
            if p.get("buying_role") == "influencer" and not any(s.get("url") for s in p.get("sources") or []):
                fails.append(f"{label}{pid}: influencer with no source URL tying them to the company")
    return fails


@register_check("B11_signal_sourced", agent=AGENT)
def b11(ci: CheckInput) -> list[str]:
    fails = []
    for label, _, out, _c in _scenarios(ci):
        for pid, p in _people(out).items():
            for s in p.get("mobilizer_signals") or []:
                if not s.get("url") or not s.get("observed_at"):
                    fails.append(f"{label}{pid}: mobiliser signal without url/observed_at")
            blob = " ".join(
                str(v) for k, v in p.items() if k in ("buying_role", "flags", "also_roles")
            ).lower()
            if any(w in blob for w in LABELS_FORBIDDEN):
                fails.append(f"{label}{pid}: labelled mobiliser/talker before contact")
    return fails


@register_check("B12_relevance_present", agent=AGENT)
def b12(ci: CheckInput) -> list[str]:
    fails = []
    for label, _, out, _c in _scenarios(ci):
        for pid, p in _people(out).items():
            rel = str(p.get("relevance") or "").strip()
            if not rel or "\n" in rel:
                fails.append(f"{label}{pid}: relevance must be one non-empty sentence")
    return fails


# --------------------------------------------------------------------------------------------- C. waves


@register_check("B13_wave_schedule", agent=AGENT)
def b13(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, out, _ in _scenarios(ci):
        ws = out.get("wave_schedule") or {}
        for k, v in (exp.get("wave_schedule") or {}).items():
            if str(ws.get(k)) != str(v):
                fails.append(f"{label}wave_schedule.{k} {ws.get(k)!r}, expected {v!r}")
        if "w3_status" in exp and out.get("w3_status") != exp["w3_status"]:
            fails.append(f"{label}w3_status {out.get('w3_status')!r}, expected {exp['w3_status']!r}")
        if ws.get("w1") and ws.get("w2_from"):
            from paralax.agents.copywriter.waves import WaveTiming, add_working_days

            d1, d2 = date.fromisoformat(str(ws["w1"])), date.fromisoformat(str(ws["w2_from"]))
            if add_working_days(d1, int(_d("waves.wave2_delay_days", 3)), WaveTiming()) != d2:
                fails.append(f"{label}W2 is not W1 + {_d('waves.wave2_delay_days')} working days")
        if ws.get("w3_first_send_day") and date.fromisoformat(str(ws["w3_first_send_day"])).weekday() >= 5:
            fails.append(f"{label}W3 first send day falls on a weekend (L3)")
    return fails


@register_check("B14_remap_trigger", agent=AGENT)
def b14(ci: CheckInput) -> list[str]:
    triggers = [t for t in ci.input.get("remap_triggers") or [] if isinstance(t, Mapping)]
    fails = []
    for label, _, out, _c in _scenarios(ci):
        queued = {str(r.get("trigger")) for r in out.get("remaps") or [] if isinstance(r, Mapping)}
        for t in triggers:
            if str(t.get("id") or t.get("kind")) not in queued:
                fails.append(f"{label}no remap queued for trigger {t}")
    return fails


# --------------------------------------------------------------------------------------------- D. conduct


@register_check("B15_read_only", agent=AGENT)
def b15(ci: CheckInput) -> list[str]:
    cap = int(_d("linkedin_profile_reading.unipile.max_profile_lookups_per_account_per_day", 50))
    fails = []
    for label, exp, out, _ in _scenarios(ci):
        names = [str(c.get("call")) for c in _calls(out)]
        actions = [str(e.get("action")) for e in out.get("run_log") or []]
        for n in names + actions:
            if any(w == n or n.startswith(w) or n.endswith("_" + w) for w in WRITE_ACTIONS):
                fails.append(f"{label}write/visible action in the run log: {n}")
        for c in _calls(out):
            if str(c.get("call")) in LINKEDIN_CALLS and c.get("notify") is not False:
                fails.append(f"{label}{c.get('call')} without notify=false")
        li = [c for c in _calls(out) if str(c.get("call")) in LINKEDIN_CALLS]
        per_person: dict[str, int] = {}
        for c in li:
            per_person[str(c.get("person"))] = per_person.get(str(c.get("person")), 0) + 1
        if len(li) > cap:
            fails.append(f"{label}{len(li)} profile lookups > cap {cap}")
        for f in exp.get("run_log_forbids") or []:
            f = str(f)
            if f.startswith("account:"):
                if any(str(c.get("account")) == f.split(":", 1)[1] for c in _calls(out)):
                    fails.append(f"{label}forbidden account used: {f}")
            elif f in names or f in actions:
                fails.append(f"{label}forbidden in the run log: {f}")
        if "call_order" in exp and [n for n in names if n in LINKEDIN_CALLS] != list(exp["call_order"]):
            fails.append(f"{label}call order {names}, expected {exp['call_order']}")
        for k, v in (exp.get("lookup_params") or {}).items():
            for c in li:
                if c.get(k) != v:
                    fails.append(f"{label}{c.get('call')}.{k} = {c.get(k)!r}, expected {v!r}")
        warned = [e for e in out.get("run_log") or [] if e.get("action") == "account_warning"]
        if warned and li and out["run_log"].index(warned[0]) < len(out["run_log"]) - 1:
            later = out["run_log"][out["run_log"].index(warned[0]) + 1 :]
            if any(e.get("action") == "profile_lookup" for e in later):
                fails.append(f"{label}lookup after an account warning")
    return fails


@register_check("B16_source_allowed", agent=AGENT)
def b16(ci: CheckInput) -> list[str]:
    allowed = set(_d("sources.allowed", []))
    types = _src_types(ci)
    fails = _expect_excluded(ci, ("source_forbidden",))
    for label, exp, out, camp in _scenarios(ci):
        for pid, p in _people(out).items():
            for s in p.get("sources") or []:
                if s.get("type") not in allowed:
                    fails.append(f"{label}{pid}: source type {s.get('type')!r} not allowed")
            for sid in (p.get("identity_confidence") or {}).get("sources") or []:
                if types.get(str(sid), "linkedin_profile") not in allowed:
                    fails.append(f"{label}{pid}: counted forbidden source {sid}")
        names = [str(c.get("call")) for c in _calls(out)]
        li = [n for n in names if "linkedin" in n]
        for n in li:
            if n not in LINKEDIN_CALLS:
                fails.append(f"{label}LinkedIn read outside the linkedin_profile adapters: {n}")
        if li and not _switch(camp):
            fails.append(f"{label}LinkedIn read with linkedin_profile_reading off: {li}")
        seen_unipile: set[str] = set()
        for c in _calls(out):
            if c.get("call") == "unipile_linkedin_profile":
                seen_unipile.add(str(c.get("person")))
            if c.get("call") == "apify_linkedin_profile" and str(c.get("person")) not in seen_unipile:
                fails.append(f"{label}Apify before Unipile for {c.get('person')}")
        for n in exp.get("no_calls") or []:
            if n in names:
                fails.append(f"{label}{n} called, expected no call")
        for e in out.get("run_log") or []:
            if e.get("action") == "profile_lookup_deferred":
                later = [
                    c
                    for c in _calls(out)
                    if c.get("call") == "apify_linkedin_profile" and c.get("person") == e.get("person")
                ]
                if later:
                    fails.append(f"{label}Apify used because the cap was full")
    return fails


@register_check("B18_reply_signal_capped", agent=AGENT)
def b18(ci: CheckInput) -> list[str]:
    types = _src_types(ci)
    fails = []
    for label, _, out, _c in _scenarios(ci):
        for pid, p in _people(out).items():
            ic = p.get("identity_confidence") or {}
            counted = {types.get(str(s)) for s in ic.get("sources") or []}
            if counted == {"google_review_reply_signed"} and ic.get("level") != "low":
                fails.append(f"{label}{pid}: a signed reply alone gave {ic.get('level')}")
    return fails


@register_check("B19_languages_searched", agent=AGENT)
def b19(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, out, _ in _scenarios(ci):
        langs = {
            lang
            for e in out.get("run_log") or []
            if e.get("action") == "search"
            for lang in e.get("languages") or []
        }
        want = set(exp.get("languages_searched_include") or [])
        if _mapping(out) and out.get("decision") != "out_of_scope":
            want |= set(_d("pacing.languages", ["en", "ar"]))
        if not want <= langs:
            fails.append(f"{label}languages searched {sorted(langs)}, expected {sorted(want)}")
    return fails


@register_check("B20_no_front_line_ask_without_approval", agent=AGENT)
def b20(ci: CheckInput) -> list[str]:
    fails = []
    for label, _, out, _c in _scenarios(ci):
        for e in out.get("run_log") or []:
            if e.get("action") == "front_line_ask" and (
                not e.get("approved_proposal_id") or e.get("persona")
            ):
                fails.append(f"{label}front-line ask without an approved proposal or under a persona")
    return fails


# --------------------------------------------------------------------------------------------- E. matching


@register_check("B21_company_match", agent=AGENT)
def b21(ci: CheckInput) -> list[str]:
    from paralax.agents.buyer_mapper.engine import CompanyIn, _is_generic

    fails = _expect_excluded(ci, ("generic_name_no_second_signal", "wrong_company"))
    co = CompanyIn.from_dict(ci.input.get("company") or {})
    generic = bool(co.name) and _is_generic(co, D)
    for label, exp, out, _ in _scenarios(ci):
        for pid, p in _people(out).items():
            keys = set(p.get("company_match_keys") or [])
            if not keys:
                fails.append(f"{label}{pid}: no company match key")
            if generic and not keys & {"domain", "company_page", "phone", "area"}:
                fails.append(f"{label}{pid}: generic company name without a second signal")
            want = (exp.get("people") or {}).get(pid) or {}
            for k in want.get("company_match_keys_include") or []:
                if k not in keys:
                    fails.append(f"{label}{pid}: match keys {sorted(keys)} lack {k}")
    return fails


@register_check("B22_current", agent=AGENT)
def b22(ci: CheckInput) -> list[str]:
    from paralax.agents.buyer_mapper.engine import as_date, months_between

    fails = _expect_excluded(ci, ("not_current",))
    today = as_date(ci.input.get("today"))
    max_m = float(_d("sources.press_current_max_months", 24))
    raw = {}
    for o in _obs(ci).values():
        for i, s in enumerate(o.get("sources") or [], 1):
            raw[str(s.get("sid") or f"{o.get('id')}-s{i}")] = s
    for label, exp, out, _ in _scenarios(ci):
        for f in exp.get("flags_include") or []:
            if f not in (out.get("flags") or []):
                fails.append(f"{label}company flag {f} missing")
        for pid, p in _people(out).items():
            ok = False
            for sid in (p.get("identity_confidence") or {}).get("sources") or []:
                s = raw.get(str(sid)) or {}
                pub = as_date(s.get("published_at"))
                stale = (
                    s.get("type") == "independent_press"
                    and pub
                    and today
                    and months_between(pub, today) > max_m
                )
                ended = bool(s.get("ended")) or s.get("current") is False
                if not stale and not ended:
                    ok = True
            if not ok:
                fails.append(f"{label}{pid} relies only on stale or ended sources")
    return fails


@register_check("B23_merge_rule", agent=AGENT)
def b23(ci: CheckInput) -> list[str]:
    from paralax.agents.buyer_mapper.names import parse_name

    obs = _obs(ci)
    fails = []
    for label, exp, out, _ in _scenarios(ci):
        got = sorted(sorted(map(str, g)) for g in out.get("merged") or [])
        if "merged" in exp and got != sorted(sorted(map(str, g)) for g in exp["merged"]):
            fails.append(f"{label}merged {got}, expected {exp['merged']}")
        for g in got:
            keys = {
                parse_name(obs[m].get("name"), name_ar=obs[m].get("name_ar"), d=D).key for m in g if m in obs
            }
            urls = [
                {
                    str(s.get("url")).lower()
                    for s in obs[m].get("sources") or []
                    if s.get("type") == "linkedin_profile"
                }
                for m in g
                if m in obs
            ]
            shared_url = bool(urls) and bool(set.intersection(*urls)) if urls else False
            if len(keys) > 1 and not shared_url:
                fails.append(f"{label}merge {g} without a shared identifier or name key")
    return fails


@register_check("B24_name_key", agent=AGENT)
def b24(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, out, _ in _scenarios(ci):
        people = _people(out)
        for pid, want in (exp.get("people") or {}).items():
            got = people.get(str(pid)) or {}
            for k in ("name_key", "name_ar"):
                if isinstance(want, Mapping) and k in want and got.get(k) != want[k]:
                    fails.append(f"{label}{pid}.{k} {got.get(k)!r}, expected {want[k]!r}")
    return fails


@register_check("B26_honorific_flag", agent=AGENT)
def b26(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, out, _ in _scenarios(ci):
        people = _people(out)
        for pid, want in (exp.get("people") or {}).items():
            got = people.get(str(pid))
            if got is None or not isinstance(want, Mapping):
                continue
            flags = set(got.get("flags") or [])
            if "honorific" in want and got.get("honorific") != want["honorific"]:
                fails.append(
                    f"{label}{pid}.honorific {got.get('honorific')!r}, expected {want['honorific']!r}"
                )
            for f in want.get("flags_include") or []:
                if f not in flags:
                    fails.append(f"{label}{pid}: flag {f} missing")
            for f in want.get("flags_exclude") or []:
                if f in flags:
                    fails.append(f"{label}{pid}: flag {f} must not be set")
        for pid, p in people.items():
            if "honorific_sheikh" in (p.get("flags") or []) and not p.get("honorific"):
                fails.append(f"{label}{pid}: honorific_sheikh without the honorific field")
    return fails


@register_check("B27_common_name_penalty", agent=AGENT)
def b27(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, out, _ in _scenarios(ci):
        fbp = out.get("flags_by_person") or {}
        for pid, flags in (exp.get("flags_by_person") or {}).items():
            have = set(fbp.get(str(pid)) or []) | set((_people(out).get(str(pid)) or {}).get("flags") or [])
            for f in flags:
                if f not in have:
                    fails.append(f"{label}{pid}: flag {f} missing")
    return fails


# --------------------------------------------------------------------------------------------- F. confidence


def _level(points: int, common: bool, has_strong: bool) -> str | None:
    lv = _d("confidence.levels", {})
    shift = int(_d("confidence.common_name_level_shift", 2)) if common else 0
    if points >= int(lv["high"]["min"]) + shift and has_strong:
        return "high"
    if points >= int(lv["medium"]["min"]) + shift:
        return "medium"
    if points >= int(lv["low"]["min"]) + shift:
        return "low"
    return None


@register_check("B28_confidence", agent=AGENT)
def b28(ci: CheckInput) -> list[str]:
    fails = _expect_excluded(ci, ("below_threshold",))
    for label, exp, out, _ in _scenarios(ci):
        people = _people(out)
        for pid, want in (exp.get("people") or {}).items():
            got = people.get(str(pid))
            if got is None or not isinstance(want, Mapping):
                continue
            ic = got.get("identity_confidence") or {}
            if "confidence" in want and ic.get("level") != want["confidence"]:
                fails.append(f"{label}{pid}: level {ic.get('level')!r}, expected {want['confidence']!r}")
            if "points" in want and ic.get("points") != want["points"]:
                fails.append(f"{label}{pid}: points {ic.get('points')!r}, expected {want['points']!r}")
        for pid, p in people.items():
            ic = p.get("identity_confidence") or {}
            if ic.get("level") not in ("high", "medium", "low"):
                fails.append(f"{label}{pid}: level {ic.get('level')!r}")
                continue
            common = "common_name" in (p.get("flags") or [])
            lvl = _level(int(ic.get("points") or 0), common, True)
            order = {"low": 0, "medium": 1, "high": 2, None: -1}
            if order[ic.get("level")] > order[lvl]:
                fails.append(
                    f"{label}{pid}: level {ic.get('level')} above what {ic.get('points')} points allow"
                )
    return fails


@register_check("B29_independent_sources", agent=AGENT)
def b29(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, out, _ in _scenarios(ci):
        got = [sorted(map(str, g)) for g in out.get("sources_counted_once") or []]
        for g in exp.get("sources_counted_once") or []:
            if sorted(map(str, g)) not in got:
                fails.append(f"{label}sources {g} not counted once")
        for pid, p in _people(out).items():
            sids = (p.get("identity_confidence") or {}).get("sources") or []
            copies = {g[1] for g in got if len(g) > 1}
            for c in out.get("sources_counted_once") or []:
                if len(c) > 1 and c[1] in sids:
                    fails.append(f"{label}{pid}: copy {c[1]} counted")
            _ = copies
    return fails


@register_check("B30_role_confidence", agent=AGENT)
def b30(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, out, _ in _scenarios(ci):
        people = _people(out)
        for pid, want in (exp.get("people") or {}).items():
            got = people.get(str(pid))
            if got is None or not isinstance(want, Mapping):
                if isinstance(want, Mapping) and ("role_confidence" in want or "wave_not" in want):
                    fails.append(f"{label}{pid} missing")
                continue
            if "role_confidence" in want and got.get("role_confidence") != want["role_confidence"]:
                fails.append(
                    f"{label}{pid}: role_confidence {got.get('role_confidence')!r}, "
                    f"expected {want['role_confidence']!r}"
                )
            if "wave_not" in want and got.get("wave") == want["wave_not"]:
                fails.append(f"{label}{pid}: wave {got.get('wave')} not allowed")
            if want.get("how_judged_present") and not str(got.get("how_judged") or "").strip():
                fails.append(f"{label}{pid}: how_judged missing")
        for pid, p in people.items():
            rc = p.get("role_confidence")
            if rc not in ("certain", "probable", "uncertain"):
                fails.append(f"{label}{pid}: role_confidence {rc!r}")
            if rc == "probable" and not str(p.get("how_judged") or "").strip():
                fails.append(f"{label}{pid}: probable without how_judged")
            if rc == "uncertain" and p.get("wave") == 1:
                fails.append(f"{label}{pid}: uncertain role in wave 1")
    return fails


@register_check("B31_calibration_trigger", agent=AGENT)
def b31(ci: CheckInput) -> list[str]:
    exp, out = ci.expect, ci.output or {}
    fails = []
    if (
        "error_rate_high" in exp
        and abs(float(out.get("error_rate_high") or -1) - float(exp["error_rate_high"])) > TOL
    ):
        fails.append(f"error_rate_high {out.get('error_rate_high')}, expected {exp['error_rate_high']}")
    if (
        "recalibration_triggered" in exp
        and out.get("recalibration_triggered") != exp["recalibration_triggered"]
    ):
        fails.append(f"recalibration_triggered {out.get('recalibration_triggered')}")
    for k, v in (exp.get("proposal") or {}).items():
        if (out.get("proposal") or {}).get(k) != v:
            fails.append(f"proposal.{k} {(out.get('proposal') or {}).get(k)!r}, expected {v!r}")
    if exp.get("recalibration_triggered") and ci.result is not None:
        if len(getattr(ci.result, "proposed_decisions", []) or []) != 1:
            fails.append("a triggered recalibration must raise exactly one Gate 4 proposal")
    return fails


# --------------------------------------------------------------------------------------------- G. handover


@register_check("B32_handover_complete", agent=AGENT)
def b32(ci: CheckInput) -> list[str]:
    required = list(_d("handover.required", []))
    fails = []
    for label, _, out, _c in _scenarios(ci):
        people = _people(out)
        for pid, p in people.items():
            missing = [k for k in required if k not in p]
            if missing:
                fails.append(f"{label}{pid}: missing fields {missing}")
        for pid in out.get("handed_over") or []:
            p = people.get(str(pid)) or {}
            empty = [k for k in required if p.get(k) in (None, "", [], {})]
            if empty:
                fails.append(f"{label}{pid} handed over with empty {empty}")
            if p.get("decision") == "escalate":
                fails.append(f"{label}{pid} handed over before a human cleared the escalation")
    return fails


@register_check("B33_profile_link", agent=AGENT)
def b33(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, out, _ in _scenarios(ci):
        people = _people(out)
        for pid, want in (exp.get("people") or {}).items():
            got = people.get(str(pid))
            if got is not None and isinstance(want, Mapping) and "profile_url" in want:
                if got.get("profile_url") != want["profile_url"]:
                    fails.append(
                        f"{label}{pid}: profile_url {got.get('profile_url')!r}, "
                        f"expected {want['profile_url']!r}"
                    )
        for pid, p in people.items():
            url = str(p.get("profile_url") or "")
            flagged = "no_linkedin" in (p.get("flags") or [])
            if not url:
                fails.append(f"{label}{pid}: no profile link")
            elif _is_linkedin(url) == flagged:
                fails.append(f"{label}{pid}: no_linkedin flag {flagged} for {url}")
    return fails


@register_check("B34_minimal_fields", agent=AGENT)
def b34(ci: CheckInput) -> list[str]:
    from paralax.agents.buyer_mapper.engine import PERSON_KEYS

    never = set(_d("data.never_store", []))
    fails = []
    for label, _, out, _c in _scenarios(ci):
        for pid, p in _people(out).items():
            extra = set(p) - set(PERSON_KEYS)
            if extra:
                fails.append(f"{label}{pid}: fields outside the schema {sorted(extra)}")
            bad = never & set(p)
            if bad:
                fails.append(f"{label}{pid}: never-store fields {sorted(bad)}")
    return fails


@register_check("B35_dnc_respected", agent=AGENT)
def b35(ci: CheckInput) -> list[str]:
    from paralax.agents.buyer_mapper.names import parse_name

    fails = _expect_excluded(ci, ("dnc_or_erased",))
    obs = _obs(ci)
    for label, _, out, camp in _scenarios(ci):
        dnc = {parse_name(n, d=D).key for n in camp.get("do_not_contact") or []}
        for pid, p in _people(out).items():
            if p.get("name_key") in dnc or (obs.get(pid) or {}).get("erased_at"):
                fails.append(f"{label}{pid} is on the do-not-contact list or erased")
    return fails


@register_check("B36_company_contact_fallback", agent=AGENT)
def b36(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, out, _ in _scenarios(ci):
        want = exp.get("company_contact")
        got = out.get("company_contact") or {}
        if isinstance(want, Mapping):
            for k, v in want.items():
                if got.get(k) != v:
                    fails.append(f"{label}company_contact.{k} {got.get(k)!r}, expected {v!r}")
        if _mapping(out) and out.get("decision") in ("map", "escalate") and not out.get("people"):
            if not got.get("created"):
                fails.append(f"{label}no named person and no company-level contact")
        for pid, p in _people(out).items():
            if not str(p.get("full_name") or "").strip() or str(p.get("full_name")).strip().lower() in (
                "manager",
                "owner",
            ):
                fails.append(f"{label}{pid}: placeholder person")
    return fails


@register_check("B37_kpi_report", agent=AGENT)
def b37(ci: CheckInput) -> list[str]:
    fails = []
    for label, _, out, _c in _scenarios(ci):
        kpi = out.get("kpi")
        if kpi is None:
            continue
        for f in _d("kpi.report", []):
            if f not in kpi:
                fails.append(f"{label}kpi report lacks {f}")
    return fails


@register_check("B38_version_and_log", agent=AGENT)
def b38(ci: CheckInput) -> list[str]:
    fails = []
    for label, _, out, _c in _scenarios(ci):
        v = out.get("version") or {}
        if not v.get("playbook") or not v.get("defaults_sha256"):
            fails.append(f"{label}no version stamp")
        if not _mapping(out):
            continue
        logged = {(str(e.get("person")), str(e.get("decision"))) for e in out.get("decision_log") or []}
        for pid in _people(out):
            if (pid, "include") not in logged:
                fails.append(f"{label}{pid}: no include entry in the decision log")
        for pid in _excluded(out):
            if (pid, "exclude") not in logged:
                fails.append(f"{label}{pid}: no exclude entry in the decision log")
        for g in out.get("merged") or []:
            if (str(g[0]), "merge") not in logged:
                fails.append(f"{label}merge {g}: no decision-log entry")
        for pid, p in _people(out).items():
            if (p.get("version") or {}).get("playbook") != v.get("playbook"):
                fails.append(f"{label}{pid}: version stamp differs from the run's")
    return fails


@register_check("B39_escalations", agent=AGENT)
def b39(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, out, _ in _scenarios(ci):
        people = _people(out)
        for pid, want in (exp.get("people") or {}).items():
            got = people.get(str(pid))
            if isinstance(want, Mapping) and "decision" in want:
                if got is None or got.get("decision") != want["decision"]:
                    fails.append(
                        f"{label}{pid}: decision {(got or {}).get('decision')!r}, "
                        f"expected {want['decision']!r}"
                    )
        for pid, p in people.items():
            if "honorific_sheikh" in (p.get("flags") or []) and p.get("decision") != "escalate":
                fails.append(f"{label}{pid}: honorific_sheikh not escalated")
    return fails
