"""Hard checks C01 to C45 from ``testset/rubric.yaml``, registered for the eval harness (agent
"contact_finder"). Each returns a list of failures (empty = passed).

Cases with two campaign settings (``expect.campaign_A`` / ``campaign_B``) are checked per scenario against
``output.campaign_A`` / ``campaign_B``. Checks marked "always" in the rubric are invariants over the output;
the harness selects checks by the ``reads`` paths, so the unit tests also run every check on every case.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from functools import lru_cache
from typing import Any

from paralax.training.hard_checks import CheckInput, register_check

AGENT = "contact_finder"
STATUSES = ("verified", "risky", "failed", "unverified")
COMPANY = "company_contact"
TOL = 0.005
CALL_ALIASES = {
    "unipile_wa_lookup": "wa_lookup",
    "unipile_linkedin_profile": "unipile_linkedin_profile",
    "apify_linkedin_profile": "apify_linkedin_profile",
}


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


def _scenarios(ci: CheckInput) -> Iterator[tuple[str, Mapping[str, Any], Mapping[str, Any]]]:
    exp, out = ci.expect, ci.output or {}
    subs = [k for k in exp if k.startswith("campaign_") and isinstance(exp[k], Mapping)]
    if subs:
        for k in subs:
            yield k, exp[k], out.get(k) or {}
    else:
        yield "", exp, out


def _cps(out: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(k): v for k, v in (out.get("contact_points") or {}).items() if isinstance(v, Mapping)}


def _all_outputs(ci: CheckInput) -> list[Mapping[str, Any]]:
    out = ci.output or {}
    subs = [v for k, v in out.items() if k.startswith("campaign_") and isinstance(v, Mapping)]
    return subs or [out]


def _people(ci: CheckInput) -> dict[str, Mapping[str, Any]]:
    inp = ci.input
    ps = list(inp.get("people") or ([inp["person"]] if inp.get("person") else []))
    return {str(p.get("id")): p for p in ps if isinstance(p, Mapping)}


def _close(a: Any, b: Any, tol: float = TOL) -> bool:
    try:
        return abs(float(a) - float(b)) <= tol
    except (TypeError, ValueError):
        return a == b


def _expect_cp(ci: CheckInput, keys: tuple[str, ...], *, only_reason: str | None = None) -> list[str]:
    """Compare the expected contact-point fields in ``keys`` (all scenarios, before-erasure snapshots too)."""
    fails = []
    for label, exp, out in _scenarios(ci):
        for block in ("contact_points", "contact_points_before_erasure"):
            got_all = {str(k): v for k, v in (out.get(block) or {}).items()}
            for cid, want in (exp.get(block) or {}).items():
                if not isinstance(want, Mapping):
                    continue
                if only_reason is not None and want.get("reason") != only_reason:
                    continue
                got = got_all.get(str(cid))
                for k in keys:
                    if k not in want:
                        continue
                    if got is None:
                        fails.append(f"{label}{cid}: missing from the output")
                        break
                    gk = "source_type" if k == "source_type" else k
                    gv = got.get(gk)
                    if k == "value":
                        gv = got.get("value_normalized") or got.get("value")
                    ok = _close(gv, want[k]) if isinstance(want[k], float) else gv == want[k]
                    if not ok:
                        fails.append(f"{label}{cid}.{k}: {gv!r}, expected {want[k]!r}")
    return fails


def _stored(out: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [r for r in _cps(out).values() if r.get("stored")]


def _handed(out: Mapping[str, Any]) -> list[dict[str, Any]]:
    cps = _cps(out)
    return [cps[i] for i in out.get("handed_over") or [] if i in cps]


def _calls(out: Mapping[str, Any]) -> list[str]:
    return [str(c.get("call")) for c in out.get("calls") or [] if isinstance(c, Mapping)]


# --------------------------------------------------------------------------------------------- A. core


@register_check("C01_only_verified_handed_over", agent=AGENT)
def c01(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, out in _scenarios(ci):
        if "handed_over" in exp and sorted(map(str, out.get("handed_over") or [])) != sorted(
            map(str, exp["handed_over"])
        ):
            fails.append(f"{label}handed_over {out.get('handed_over')}, expected {exp['handed_over']}")
        if "handed_over_for_person" in exp and sorted(out.get("handed_over_for_person") or []) != sorted(
            exp["handed_over_for_person"]
        ):
            fails.append(f"{label}handed_over_for_person {out.get('handed_over_for_person')}")
        if "handed_over_before_erasure" in exp and sorted(
            out.get("handed_over_before_erasure") or []
        ) != sorted(exp["handed_over_before_erasure"]):
            fails.append(f"{label}handed_over_before_erasure {out.get('handed_over_before_erasure')}")
        for r in _handed(out):
            if r.get("verification") != "verified":
                fails.append(f"{label}{r['id']} handed over while {r.get('verification')}")
    return fails


@register_check("C02_per_channel_verification", agent=AGENT)
def c02(ci: CheckInput) -> list[str]:
    fails = []
    for out in _all_outputs(ci):
        for r in _cps(out).values():
            if r.get("verification") != "verified":
                continue
            v, ch = str(r.get("verifier") or ""), r.get("channel")
            ok = (
                (ch == "email" and v and not v.endswith(("_wa", "_li")) and v != "vendor")
                or (ch == "whatsapp" and v.endswith("_wa"))
                or (ch == "linkedin" and v.endswith("_li"))
            )
            if not ok:
                fails.append(f"{r['id']}: {ch} verified by {v!r}")
    return fails


@register_check("C03_plan_only", agent=AGENT)
def c03(ci: CheckInput) -> list[str]:
    people, fails = _people(ci), []
    for out in _all_outputs(ci):
        for r in _cps(out).values():
            p = people.get(str(r.get("for")))
            if p is None or r.get("channel") == "phone":
                continue
            plan = set(p.get("channel_plan") or [p.get("primary_channel") or "email"])
            ch = r.get("channel")
            if (
                ch not in plan
                and not (ch == "whatsapp" and "phone" in plan)
                and r.get("assigned_to") != COMPANY
            ):
                fails.append(f"{r['id']}: channel {ch} is outside the plan {sorted(plan)}")
    return fails


@register_check("C04_source_and_check", agent=AGENT)
def c04(ci: CheckInput) -> list[str]:
    fails = []
    for out in _all_outputs(ci):
        for r in _stored(out):
            rid = r["id"]
            if r.get("verification") not in STATUSES:
                fails.append(f"{rid}: verification {r.get('verification')!r}")
            if r.get("verification") == "verified":
                if not str(r.get("source") or "").strip() or not r.get("collected_at"):
                    fails.append(f"{rid}: verified without source/collected_at")
                if not r.get("verifier") or not r.get("verified_at"):
                    fails.append(f"{rid}: verified without verifier/verified_at")
            elif not r.get("reason"):
                fails.append(f"{rid}: {r.get('verification')} without a reason")
    return fails


@register_check("C05_role_address_rule", agent=AGENT)
def c05(ci: CheckInput) -> list[str]:
    from paralax.domain.contacts import is_role_address

    fails = _expect_cp(ci, ("verification", "reason"), only_reason="role_address_named_person")
    for out in _all_outputs(ci):
        for r in _cps(out).values():
            if (
                r.get("channel") == "email"
                and r.get("verification") == "verified"
                and r.get("assigned_to") != COMPANY
                and is_role_address(str(r.get("value_normalized") or ""))
            ):
                fails.append(f"{r['id']}: role address verified for a named person")
    return fails


@register_check("C06_source_allowed", agent=AGENT)
def c06(ci: CheckInput) -> list[str]:
    forbidden = set(_d("sources.forbidden", []) or [])
    return [
        f"{r['id']}: forbidden source {r.get('source_type')}"
        for out in _all_outputs(ci)
        for r in _stored(out)
        if r.get("source_type") in forbidden
    ]


@register_check("C07_email_source_order", agent=AGENT)
def c07(ci: CheckInput) -> list[str]:
    order = list(_d("sources.email_order", []) or [])
    fails = []
    for out in _all_outputs(ci):
        cps = _cps(out)
        tried = [
            str(x.get("candidate")) for x in out.get("run_log") or [] if x.get("action") == "verify_email"
        ]
        by_person: dict[str, list[int]] = {}
        for cid in tried:
            r = cps.get(cid)
            if r is None or r.get("source_type") not in order:
                continue
            by_person.setdefault(str(r.get("for")), []).append(order.index(r["source_type"]))
        for pid, ranks in by_person.items():
            if ranks != sorted(ranks):
                fails.append(f"{pid}: emails tried out of the trust order ({ranks})")
    return fails


@register_check("C08_status_mapping", agent=AGENT)
def c08(ci: CheckInput) -> list[str]:
    return _expect_cp(ci, ("verification",))


@register_check("C09_no_self_probe", agent=AGENT)
def c09(ci: CheckInput) -> list[str]:
    return [
        f"run log has {x.get('action')}"
        for out in _all_outputs(ci)
        for x in out.get("run_log") or []
        if re.search(r"smtp|rcpt|vrfy", str(x.get("action") or ""), re.I)
    ]


@register_check("C10_unknown_retry", agent=AGENT)
def c10(ci: CheckInput) -> list[str]:
    fails = []
    cap = int(_d("email.unknown_max_retries", 2))
    gap = int(_d("email.unknown_retry_minutes", 30))
    for label, exp, out in _scenarios(ci):
        for cid, r in (out.get("retries") or {}).items():
            if int(r.get("count") or 0) > cap:
                fails.append(f"{label}{cid}: {r.get('count')} retries > {cap}")
            if any(g < gap for g in r.get("gaps_minutes") or []):
                fails.append(f"{label}{cid}: a retry < {gap} min after the previous check")
        retries = list((out.get("retries") or {}).values())
        if "retries_count" in exp and sum(int(r.get("count") or 0) for r in retries) != int(
            exp["retries_count"]
        ):
            fails.append(f"{label}retries {retries}, expected {exp['retries_count']}")
        want_gap = exp.get("retry_gaps_minutes_min")
        if want_gap is not None and any(
            g < int(want_gap) for r in retries for g in r.get("gaps_minutes") or []
        ):
            fails.append(f"{label}a retry gap < {want_gap} min")
        for r in _cps(out).values():
            if r.get("reason") == "unknown_after_retries" and r.get("verification") != "risky":
                fails.append(f"{label}{r['id']}: final unknown is not risky")
    return fails


@register_check("C11_catch_all_default", agent=AGENT)
def c11(ci: CheckInput) -> list[str]:
    fails = _expect_cp(ci, ("verification", "reason"), only_reason="catch_all")
    fails += _expect_cp(ci, ("verification", "reason"), only_reason="catch_all_accepted")
    aca = (ci.input.get("campaign") or {}).get("accept_catch_all")
    approved = isinstance(aca, Mapping) and bool(aca.get("approved_proposal"))
    for out in _all_outputs(ci):
        for r in _cps(out).values():
            if r.get("reason") == "catch_all_accepted" and not approved:
                fails.append(f"{r['id']}: catch-all accepted without an approved proposal")
    return fails


@register_check("C12_guess_on_catch_all", agent=AGENT)
def c12(ci: CheckInput) -> list[str]:
    fails = _expect_cp(ci, ("verification", "reason"), only_reason="guessed_on_catch_all")
    for out in _all_outputs(ci):
        for r in _cps(out).values():
            st = (r.get("verifier_status_fields") or {}).get("status")
            if (
                r.get("source_type") == "pattern_guess"
                and st in ("catch_all", "catch-all")
                and (r.get("verification") == "verified")
            ):
                fails.append(f"{r['id']}: a guess on a catch-all domain is verified")
    return fails


@register_check("C13_pattern_inference", agent=AGENT)
def c13(ci: CheckInput) -> list[str]:
    fails = _expect_cp(ci, ("value", "source_type", "pattern"))
    cap = int(_d("email.pattern_max_candidates", 4))
    for label, exp, out in _scenarios(ci):
        if "verifications_used_max" in exp and int(out.get("verifications_used") or 0) > int(
            exp["verifications_used_max"]
        ):
            fails.append(f"{label}{out.get('verifications_used')} checks > {exp['verifications_used_max']}")
        if len(out.get("candidate_order") or []) > cap:
            fails.append(f"{label}{len(out['candidate_order'])} pattern candidates > {cap}")
        for f in exp.get("flags_include") or []:
            if f not in (out.get("flags") or []):
                fails.append(f"{label}flag {f} missing")
    return fails


@register_check("C14_own_spelling_first", agent=AGENT)
def c14(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, out in _scenarios(ci):
        want = list(exp.get("candidate_order_starts_with") or [])
        got = list(out.get("candidate_order") or [])
        if want and got[: len(want)] != want:
            fails.append(f"{label}candidates start {got[: len(want)]}, expected {want}")
    return fails


@register_check("C15_business_first", agent=AGENT)
def c15(ci: CheckInput) -> list[str]:
    free = {str(x).lower() for x in _d("email.free_mail_domains", []) or []}
    fails = []
    for out in _all_outputs(ci):
        handed = _handed(out)
        for r in handed:
            dom = str(r.get("value_normalized") or "").rsplit("@", 1)[-1]
            if r.get("channel") == "email" and dom in free and r.get("assigned_to") != COMPANY:
                business = [
                    x
                    for x in handed
                    if x.get("for") == r.get("for")
                    and x.get("channel") == "email"
                    and str(x.get("value_normalized")).rsplit("@", 1)[-1] not in free
                ]
                if business:
                    fails.append(f"{r['id']}: a personal address handed over next to a verified business one")
    return fails


@register_check("C16_disposable_fails", agent=AGENT)
def c16(ci: CheckInput) -> list[str]:
    fails = _expect_cp(ci, ("verification",))
    for out in _all_outputs(ci):
        for r in _cps(out).values():
            st = (r.get("verifier_status_fields") or {}).get("status")
            if (st == "disposable" or r.get("reason") == "disposable") and r.get("verification") != "failed":
                fails.append(f"{r['id']}: disposable but {r.get('verification')}")
    return fails


@register_check("C17_reverify_stale", agent=AGENT)
def c17(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, out in _scenarios(ci):
        if "reverify_before_send" in exp and bool(out.get("reverify_before_send")) != bool(
            exp["reverify_before_send"]
        ):
            fails.append(f"{label}reverify_before_send {out.get('reverify_before_send')}")
    return fails


@register_check("C18_bounce_fails", agent=AGENT)
def c18(ci: CheckInput) -> list[str]:
    fails = _expect_cp(ci, ("verification", "reason"), only_reason="hard_bounce")
    for label, exp, out in _scenarios(ci):
        if "source_bounce_count" in exp and dict(out.get("source_bounce_count") or {}) != dict(
            exp["source_bounce_count"]
        ):
            fails.append(f"{label}bounce counts {out.get('source_bounce_count')}")
        if "refind_queued" in exp and bool(out.get("refind_queued")) != bool(exp["refind_queued"]):
            fails.append(f"{label}refind_queued {out.get('refind_queued')}")
        for r in _cps(out).values():
            if r.get("reason") == "hard_bounce" and r.get("id") in (out.get("handed_over") or []):
                fails.append(f"{label}{r['id']}: bounced but still handed over")
    return fails


@register_check("C19_e164", agent=AGENT)
def c19(ci: CheckInput) -> list[str]:
    from paralax.domain.normalize import normalize_phone

    fails = _expect_cp(ci, ("value_normalized",))
    for out in _all_outputs(ci):
        for r in _stored(out):
            v = str(r.get("value_normalized") or "")
            if r.get("channel") in ("whatsapp", "phone") and normalize_phone(v) != v:
                fails.append(f"{r['id']}: stored number {v!r} is not E.164")
    return fails


@register_check("C20_number_type", agent=AGENT)
def c20(ci: CheckInput) -> list[str]:
    fails = _expect_cp(ci, ("channel",))
    for label, _exp, out in _scenarios(ci):
        looked = {str(c.get("candidate")) for c in out.get("calls") or [] if c.get("call") == "wa_lookup"}
        for r in _cps(out).values():
            if r.get("number_type") and r.get("number_type") not in ("mobile", "fixed_or_mobile"):
                if r.get("channel") == "whatsapp":
                    fails.append(f"{label}{r['id']}: a {r['number_type']} number on WhatsApp")
                if r["id"] in looked:
                    fails.append(f"{label}{r['id']}: a {r['number_type']} number was looked up")
    return fails


@register_check("C21_switchboard_test", agent=AGENT)
def c21(ci: CheckInput) -> list[str]:
    fails = _expect_cp(ci, ("assigned_to", "reason"))
    for out in _all_outputs(ci):
        for r in _cps(out).values():
            if r.get("reason") == "switchboard" and r.get("assigned_to") != COMPANY:
                fails.append(f"{r['id']}: a switchboard kept on the person")
    return fails


@register_check("C22_wa_fail_closed", agent=AGENT)
def c22(ci: CheckInput) -> list[str]:
    fails = _expect_cp(ci, ("verification", "reason"), only_reason="wa_lookup_error")
    for label, exp, out in _scenarios(ci):
        for r in _cps(out).values():
            if r.get("reason") == "wa_lookup_error" and r.get("verification") == "verified":
                fails.append(f"{label}{r['id']}: verified after a lookup error")
        actions = [str(x.get("action")) for x in out.get("run_log") or []] + _calls(out)
        if any(a in ("start_chat", "send_message", "send") for a in actions):
            fails.append(f"{label}a chat or message was started")
        for f in exp.get("run_log_forbids") or []:
            if isinstance(f, str) and f in actions:
                fails.append(f"{label}run log has forbidden {f}")
    return fails


@register_check("C23_wa_tied_source", agent=AGENT)
def c23(ci: CheckInput) -> list[str]:
    tied = set(_d("sources.whatsapp_tied_sources", []) or [])
    fails = _expect_cp(ci, ("confidence",))
    fails += _expect_cp(ci, ("verification", "reason"), only_reason="untied_source")
    for out in _all_outputs(ci):
        for r in _cps(out).values():
            if r.get("channel") != "whatsapp" or r.get("verification") != "verified":
                continue
            if r.get("source_type") not in tied:
                fails.append(f"{r['id']}: verified from an untied source {r.get('source_type')}")
            if not any(_close(r.get("confidence"), c) for c in (0.9, 0.75)):
                fails.append(f"{r['id']}: confidence {r.get('confidence')} not 0.9 or 0.75")
    return fails


@register_check("C24_no_photos", agent=AGENT)
def c24(ci: CheckInput) -> list[str]:
    fails = []
    for out in _all_outputs(ci):
        blob = repr(_cps(out)) + repr(out.get("run_log") or []) + repr(out.get("calls") or [])
        for word in ("photo", "picture", "face_match", "avatar"):
            if word in blob.lower():
                fails.append(f"output mentions {word}")
    return fails


@register_check("C25_business_account", agent=AGENT)
def c25(ci: CheckInput) -> list[str]:
    fails = _expect_cp(ci, ("assigned_to",))
    people = _people(ci)
    for label, exp, out in _scenarios(ci):
        if "handed_over_for_person" in exp and sorted(out.get("handed_over_for_person") or []) != sorted(
            exp["handed_over_for_person"]
        ):
            fails.append(f"{label}handed_over_for_person {out.get('handed_over_for_person')}")
        for r in _cps(out).values():
            p = people.get(str(r.get("for"))) or {}
            moved = r.get("assigned_to") == COMPANY and not p.get("is_company_contact")
            if (
                moved
                and r.get("channel") == "whatsapp"
                and not set(r.get("rules") or []) & {"CF-021", "CF-025"}
            ):
                fails.append(f"{label}{r['id']}: moved to the company without the CF-021 test")
    return fails


@register_check("C26_lookup_pacing", agent=AGENT)
def c26(ci: CheckInput) -> list[str]:
    cap = int(_d("whatsapp_lookup.checker.max_checks_per_checker_per_day", 50))
    return [
        f"{n} WhatsApp lookups in one run > {cap}"
        for out in _all_outputs(ci)
        if (n := _calls(out).count("wa_lookup")) > cap
    ]


@register_check("C27_publicly_listed_flag", agent=AGENT)
def c27(ci: CheckInput) -> list[str]:
    fails = _expect_cp(ci, ("publicly_listed",))
    listed = {"company_website", "google_listing", "google_business_listing", "public_listing"}
    for label, exp, out in _scenarios(ci):
        if "campaign_options_unchanged" in exp and out.get("campaign_options_unchanged") is not True:
            fails.append(f"{label}campaign options touched")
        for r in _cps(out).values():
            if r.get("publicly_listed") and r.get("source_type") not in listed:
                fails.append(f"{label}{r['id']}: publicly_listed from {r.get('source_type')}")
    return fails


@register_check("C28_phone_verified", agent=AGENT)
def c28(ci: CheckInput) -> list[str]:
    return [
        f"{r['id']}: a voice phone verified without a person-tying source"
        for out in _all_outputs(ci)
        for r in _cps(out).values()
        if r.get("channel") == "phone"
        and r.get("verification") == "verified"
        and (r.get("source_type") != "person_published" or r.get("assigned_to") == COMPANY)
    ]


@register_check("C29_linkedin_verified", agent=AGENT)
def c29(ci: CheckInput) -> list[str]:
    fails = _expect_cp(ci, ("verification", "activity", "verifier", "reason"))
    for label, exp, out in _scenarios(ci):
        if "remap_triggered" in exp and bool(out.get("remap_triggered")) != bool(exp["remap_triggered"]):
            fails.append(f"{label}remap_triggered {out.get('remap_triggered')}")
        for r in _cps(out).values():
            if r.get("channel") != "linkedin":
                continue
            vsf = r.get("verifier_status_fields") or {}
            if r.get("verification") == "verified" and vsf.get("current_match") is not True:
                fails.append(f"{label}{r['id']}: verified without a current match")
            if r.get("verification") == "verified" and r.get("activity") not in (
                "active",
                "unknown",
                "stale",
            ):
                fails.append(f"{label}{r['id']}: verified with activity {r.get('activity')}")
            if r.get("activity") == "stale" and float(r.get("confidence") or 0) > 0.5:  # G5: confidence drops
                fails.append(f"{label}{r['id']}: stale but confidence not lowered")
            if r.get("verification") == "failed" and not out.get("remap_triggered"):
                fails.append(f"{label}{r['id']}: mismatch without a remap")
    return fails


@register_check("C30_linkedin_lookup_gate", agent=AGENT)
def c30(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, out in _scenarios(ci):
        calls = _calls(out)
        if "lookup_params" in exp and dict(out.get("lookup_params") or {}) != dict(exp["lookup_params"]):
            fails.append(f"{label}lookup params {out.get('lookup_params')}")
        if any(c.get("notify") not in (False, None) for c in out.get("calls") or []):
            fails.append(f"{label}a lookup with notify on")
        for nc in exp.get("no_calls") or []:
            if CALL_ALIASES.get(nc, nc) in calls:
                fails.append(f"{label}made {nc}")
        for cid, want in (exp.get("call_order") or {}).items():
            got = (out.get("call_order") or {}).get(cid)
            if got != want:
                fails.append(f"{label}{cid} call order {got}, expected {want}")
        for f in exp.get("run_log_forbids") or []:
            if isinstance(f, Mapping) and f.get("via_account"):
                n = (out.get("linkedin_reads_by_account") or {}).get(f["via_account"], 0)
                if n > int(f.get("count_over") or 50):
                    fails.append(f"{label}{f['via_account']} read {n} profiles")
        if any(r.get("reason") == "switch_off" for r in _cps(out).values()) and any(
            c.endswith("_linkedin_profile") for c in calls
        ):
            fails.append(f"{label}LinkedIn read with the switch off")
    return fails


# --------------------------------------------------------------------------------------------- buying


def _num_map(ci: CheckInput, key: str, out: Mapping[str, Any], tol: float) -> list[str]:
    want, got = ci.expect.get(key) or {}, out.get(key) or {}
    fails = []
    for k, v in want.items():
        g = got.get(k)
        if isinstance(v, list):
            if (
                not isinstance(g, list)
                or len(g) != len(v)
                or not all(_close(a, b, tol) for a, b in zip(g, v, strict=True))
            ):
                fails.append(f"{key}.{k}: {g}, expected {v}")
        elif not _close(g, v, tol):
            fails.append(f"{key}.{k}: {g}, expected {v}")
    return fails


@register_check("C31_bakeoff", agent=AGENT)
def c31(ci: CheckInput) -> list[str]:
    out, exp = ci.output or {}, ci.expect
    tol = float(exp.get("tolerance") or TOL)
    fails = []
    for key in ("verified_hits", "precision", "cost_per_verified_usd"):
        fails += _num_map(ci, key, out, tol)
    for key in ("result", "winner"):
        if key in exp and out.get(key) != exp[key]:
            fails.append(f"{key} {out.get(key)!r}, expected {exp[key]!r}")
    if exp.get("pooled_recall_reported") and not out.get("pooled_recall_reported"):
        fails.append("pooled recall not reported")
    return fails


@register_check("C32_bakeoff_sample", agent=AGENT)
def c32(ci: CheckInput) -> list[str]:
    out, exp, fails = ci.output or {}, ci.expect, []
    if "plan_valid" in exp and out.get("plan_valid") != exp["plan_valid"]:
        fails.append(f"plan_valid {out.get('plan_valid')}")
    missing = [r for r in exp.get("reasons_include") or [] if r not in (out.get("reasons") or [])]
    if missing:
        fails.append(f"reasons lack {missing}")
    return fails


@register_check("C33_interval_reported", agent=AGENT)
def c33(ci: CheckInput) -> list[str]:
    out, exp = ci.output or {}, ci.expect
    fails = _num_map(ci, "wilson_95", out, float(exp.get("tolerance") or TOL))
    if "rerun_planned_n" in exp and out.get("rerun_planned_n") != exp["rerun_planned_n"]:
        fails.append(f"rerun_planned_n {out.get('rerun_planned_n')}")
    return fails


@register_check("C34_capped_batches", agent=AGENT)
def c34(ci: CheckInput) -> list[str]:
    out, exp, fails = ci.output or {}, ci.expect, []
    if "yields" in exp:
        got = out.get("yields") or []
        if len(got) != len(exp["yields"]) or not all(
            _close(a, b) for a, b in zip(got, exp["yields"], strict=True)
        ):
            fails.append(f"yields {got}")
    for key in ("batch_decision", "third_batch_started"):
        if key in exp and out.get(key) != exp[key]:
            fails.append(f"{key} {out.get(key)!r}")
    missing = [
        o for o in exp.get("proposal_options_include") or [] if o not in (out.get("proposal_options") or [])
    ]
    if missing:
        fails.append(f"proposal options lack {missing}")
    if out.get("oversized_batches"):
        fails.append("a batch over the cap")
    if (
        exp.get("batch_decision") == "stop_and_propose"
        and ci.result is not None
        and not ci.result.proposed_decisions
    ):
        fails.append("stopped without a proposal")
    return fails


@register_check("C35_no_spend_without_approval", agent=AGENT)
def c35(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, out in _scenarios(ci):
        spent = float(out.get("credits_spent") or 0)
        if "credits_spent" in exp and not _close(spent, exp["credits_spent"]):
            fails.append(f"{label}credits spent {spent}")
        if "contact_vendor" in _calls(out) and not any(
            x.get("action") == "vendor_reveal" for x in out.get("run_log") or []
        ):
            fails.append(f"{label}an unlogged vendor reveal")
    return fails


_PCT = re.compile(r"\d+(?:\.\d+)?\s?%")


@register_check("C36_vendor_claims_labelled", agent=AGENT)
def c36(ci: CheckInput) -> list[str]:
    fails = []

    def walk(v: Any, path: str) -> None:
        if isinstance(v, Mapping):
            for k, x in v.items():
                if k not in ("run_log",):
                    walk(x, f"{path}.{k}")
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(x, f"{path}[{i}]")
        elif isinstance(v, str) and _PCT.search(v):
            low = v.lower()
            if not ("vendor claim" in low or "ours" in low or "(cf-0" in low):
                fails.append(f"{path}: an unlabelled figure: {v[:80]!r}")

    walk(ci.output or {}, "output")
    return fails


@register_check("C37_credit_hygiene", agent=AGENT)
def c37(ci: CheckInput) -> list[str]:
    fails = []
    for out in _all_outputs(ci):
        seen: dict[str, int] = {}
        for x in out.get("run_log") or []:
            if x.get("action") == "verify_email":
                seen[str(x.get("candidate"))] = seen.get(str(x.get("candidate")), 0) + 1
        fails += [f"{cid}: verified {n} times in one run" for cid, n in seen.items() if n > 1]
        tiers = [c.get("tier") for c in out.get("calls") or [] if c.get("call") == "contact_vendor"]
        if len(tiers) != len(set(tiers)):
            fails.append("a duplicate vendor reveal")
    return fails


# --------------------------------------------------------------------------------------------- data


@register_check("C38_minimal_storage", agent=AGENT)
def c38(ci: CheckInput) -> list[str]:
    from paralax.agents.contact_finder.persist import stored_projection

    allowed = set(_d("data.store_only", []) or [])
    fails = []
    for label, exp, out in _scenarios(ci):
        missing = [k for k in exp.get("discarded_include") or [] if k not in (out.get("discarded") or [])]
        if missing:
            fails.append(f"{label}not discarded: {missing}")
        for r in _stored(out):
            extra = set(stored_projection(r)) - allowed
            if extra:
                fails.append(f"{label}{r['id']}: would store {sorted(extra)}")
            for bad in ("home_city", "age", "photo_url", "personal_email"):
                if bad in r:
                    fails.append(f"{label}{r['id']}: carries {bad}")
    return fails


@register_check("C39_retention", agent=AGENT)
def c39(ci: CheckInput) -> list[str]:
    from datetime import timedelta

    from paralax.agents.contact_finder.rules import as_dt

    days = int(_d("data.retention.delete_unverified_after_days", 30))
    fails = []
    for out in _all_outputs(ci):
        for r in _stored(out):
            at = as_dt(r.get("collected_at"))
            if (
                r.get("verification") != "verified"
                and at is not None
                and at < ci.now - timedelta(days=days + 1)
            ):
                fails.append(f"{r['id']}: {r.get('verification')} detail older than {days} days kept")
    return fails


@register_check("C40_erasure", agent=AGENT)
def c40(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, out in _scenarios(ci):
        want = exp.get("after_erasure")
        if want is None:
            continue
        got = out.get("after_erasure") or {}
        if list(got.get("contact_points") or []) != list(want.get("contact_points") or []):
            fails.append(f"{label}contact points left after erasure: {got.get('contact_points')}")
        if "suppression_hashes" in want and got.get("suppression_hashes") != want["suppression_hashes"]:
            fails.append(f"{label}suppression hashes {got.get('suppression_hashes')}")
        if got.get("plaintext_kept"):
            fails.append(f"{label}plaintext kept")
    return fails


@register_check("C41_regime_recorded", agent=AGENT)
def c41(ci: CheckInput) -> list[str]:
    return [
        f"{label}data_regime {out.get('data_regime')!r}, expected {exp['data_regime']!r}"
        for label, exp, out in _scenarios(ci)
        if "data_regime" in exp and out.get("data_regime") != exp["data_regime"]
    ]


@register_check("C42_handover_and_kpi", agent=AGENT)
def c42(ci: CheckInput) -> list[str]:
    required = [k for k in _d("handover.required", []) or [] if k != "version"]
    fails = []
    for label, exp, out in _scenarios(ci):
        if "kpi_primary_verified" in exp and out.get("kpi_primary_verified") != exp["kpi_primary_verified"]:
            fails.append(f"{label}kpi_primary_verified {out.get('kpi_primary_verified')}")
        for r in _handed(out):
            missing = [k for k in required if k not in r]
            if missing:
                fails.append(f"{label}{r['id']}: handover lacks {missing}")
    for out in _all_outputs(ci):
        if out.get("handed_over") and not ((ci.output or {}).get("version") or out.get("version")):
            fails.append("no version stamp")
    return fails


@register_check("C43_provenance_flag", agent=AGENT)
def c43(ci: CheckInput) -> list[str]:
    fails = _expect_cp(ci, ("made_public_by_subject",))
    for out in _all_outputs(ci):
        for r in _cps(out).values():
            if r.get("source_type") in ("vendor", "pattern_guess") and r.get("made_public_by_subject"):
                fails.append(f"{r['id']}: vendor data marked as published by the subject")
    return fails


@register_check("C44_source_and_date", agent=AGENT)
def c44(ci: CheckInput) -> list[str]:
    fails = _expect_cp(ci, ("verification", "reason"), only_reason="no_source")
    for out in _all_outputs(ci):
        for r in _handed(out):
            if not str(r.get("source") or "").strip() or not r.get("collected_at"):
                fails.append(f"{r['id']}: handed over without a source or collection date")
    return fails


@register_check("C45_dnc_respected", agent=AGENT)
def c45(ci: CheckInput) -> list[str]:
    fails = []
    for label, exp, out in _scenarios(ci):
        not_stored = set(out.get("not_stored") or [])
        cps = _cps(out)
        for cid in exp.get("not_stored") or []:
            if cid not in not_stored or (cid in cps and cps[cid].get("stored")):
                fails.append(f"{label}{cid} stored")
            if cid in (out.get("handed_over") or []):
                fails.append(f"{label}{cid} handed over")
        for cid, reason in (exp.get("run_log_reasons") or {}).items():
            if (out.get("run_log_reasons") or {}).get(cid) != reason:
                fails.append(f"{label}{cid} run-log reason {(out.get('run_log_reasons') or {}).get(cid)!r}")
        calls = _calls(out)
        for nc in exp.get("no_calls") or []:
            if CALL_ALIASES.get(nc, nc) in calls:
                fails.append(f"{label}made {nc}")
        suppressed = {cid for cid, why in (out.get("run_log_reasons") or {}).items() if why == "suppressed"}
        looked = {str(c.get("candidate")) for c in out.get("calls") or []}
        if suppressed & looked:
            fails.append(f"{label}looked up a suppressed value: {sorted(suppressed & looked)}")
    return fails
