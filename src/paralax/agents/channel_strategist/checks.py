"""The Channel Strategist's hard checks (``testset/rubric.yaml``): G01-G09 read the case's ``expect`` block;
C01-C39 are the playbook's rule checks and run on every case output and on live plans (``output["plans"]``).

Each check is vacuous when the output has nothing it governs (a KPI case has no sequence) and strict when it
does. Numbers compare within ``expect.tolerance`` (absolute) when given, else exactly. Per-person channels
compare as sets (the order is the judge's ``channel_fit``).
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Any

from paralax.agents.channel_strategist import engine as en
from paralax.training.hard_checks import CheckInput, register_check

AGENT = "channel_strategist"
MIN_PRIMARY_SHARE = 0.5
MAX_TOUCHES = 7


def check(name: str):  # noqa: ANN201
    return register_check(name, agent=AGENT)


# =============================================================================================== helpers


def _out(ci: CheckInput) -> dict[str, Any]:
    return ci.output or {}


def _persons(out: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Case people and live plans: both carry channels, sequence, pending, single_channel_flag."""
    return [p for p in [*(out.get("people") or []), *(out.get("plans") or [])] if isinstance(p, Mapping)]


def _touches(out: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [t for p in _persons(out) for t in p.get("sequence") or []]


def _rows(out: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = list(out.get("channels") or []) if isinstance(out.get("channels"), list) else []
    rows = [r for r in rows if isinstance(r, Mapping)]
    for p in out.get("plans") or []:
        rows += [r for r in p.get("channel_rows") or [] if isinstance(r, Mapping)]
    return rows


def _input_people(ci: CheckInput) -> dict[str, Mapping[str, Any]]:
    inp = ci.input
    people = [inp["person"]] if isinstance(inp.get("person"), Mapping) else []
    people += [p for p in inp.get("people") or [] if isinstance(p, Mapping)]
    return {str(p.get("id")): p for p in people}


def _num_ok(got: Any, want: Any, tol: float) -> bool:
    if isinstance(want, Mapping):
        return isinstance(got, Mapping) and all(_num_ok(got.get(k), v, tol) for k, v in want.items())
    if isinstance(want, list):
        return (
            isinstance(got, list)
            and len(got) == len(want)
            and all(_num_ok(g, w, tol) for g, w in zip(got, want, strict=True))
        )
    if isinstance(want, int | float) and not isinstance(want, bool):
        try:
            return abs(float(got) - float(want)) <= tol + 1e-9
        except (TypeError, ValueError):
            return False
    return got == want


def _subset(item: Mapping[str, Any], pool: list[Any]) -> bool:
    return any(isinstance(x, Mapping) and all(x.get(k) == v for k, v in item.items()) for x in pool)


def _rule_ids(out: Mapping[str, Any]) -> set[str]:
    ids = {str(r.get("rule_id")) for r in out.get("reasons") or [] if isinstance(r, Mapping)}
    for p in _persons(out):
        ids |= {str(r.get("rule_id")) for r in p.get("reasons") or [] if isinstance(r, Mapping)}
    return ids


def _switches(out: Mapping[str, Any]) -> Mapping[str, Any]:
    sw = out.get("owner_switches_read")
    if isinstance(sw, Mapping):
        return sw
    plans = out.get("plans") or []
    return (plans[0].get("owner_switches_read") or {}) if plans else {}


# =============================================================================================== general


@check("G01_decision_status")
def g01(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    for key in ("decision", "status", "status_by_channel"):
        if key in exp and out.get(key) != exp[key]:
            f.append(f"{key} {out.get(key)!r} != {exp[key]!r}")
    return f


@check("G02_channels")
def g02(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    segs = {str(s.get("segment_id")): s for s in out.get("segments") or []}
    for sid, ch in (exp.get("segment_primary") or {}).items():
        if (segs.get(str(sid)) or {}).get("primary") != ch:
            f.append(f"segment {sid} primary {(segs.get(str(sid)) or {}).get('primary')!r} != {ch!r}")
    for sid, chs in (exp.get("segment_support_include") or {}).items():
        missing = set(chs) - set((segs.get(str(sid)) or {}).get("support") or [])
        if missing:
            f.append(f"segment {sid} support lacks {sorted(missing)}")
    for ch, role in (exp.get("channel_roles") or {}).items():
        if (out.get("channel_roles") or {}).get(ch) != role:
            f.append(f"{ch} role {(out.get('channel_roles') or {}).get(ch)!r} != {role!r}")
    for ch, why in (exp.get("reason_disabled") or {}).items():
        if (out.get("reason_disabled") or {}).get(ch) != why:
            f.append(f"{ch} reason_disabled {(out.get('reason_disabled') or {}).get(ch)!r} != {why!r}")
    pc = out.get("person_channels") or {}
    for pid, chs in (exp.get("person_channels") or {}).items():
        if set(pc.get(str(pid)) or []) != set(chs):
            f.append(f"{pid} channels {pc.get(str(pid))} != {chs}")
    for pid, chs in (exp.get("person_channels_exclude") or {}).items():
        bad = set(chs) & set(pc.get(str(pid)) or [])
        if bad:
            f.append(f"{pid} has excluded channels {sorted(bad)}")
    cx = out.get("company_channels_exclude") or {}
    for cid, chs in (exp.get("company_channels_exclude") or {}).items():
        missing = set(chs) - set(cx.get(str(cid)) or [])
        if missing:
            f.append(f"company {cid} does not exclude {sorted(missing)}")
    for key in ("person_channel_count", "single_channel_flag"):
        got = out.get(key) or {}
        for pid, v in (exp.get(key) or {}).items():
            if got.get(str(pid)) != v:
                f.append(f"{key}[{pid}] {got.get(str(pid))!r} != {v!r}")
    plans = out.get("company_plan") or {}
    for cid, want in (exp.get("company_plan") or {}).items():
        got = plans.get(str(cid)) or {}
        for k, v in want.items():
            if got.get(k) != v:
                f.append(f"company_plan[{cid}].{k} {got.get(k)!r} != {v!r}")
    return f


@check("G03_needs_detail")
def g03(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    nd = out.get("channels_needs_detail") or {}
    for ch, v in (exp.get("channels_needs_detail") or {}).items():
        if nd.get(ch) != v:
            f.append(f"{ch} needs_detail {nd.get(ch)!r} != {v!r}")
    rows = _rows(out)
    for field_ in exp.get("every_channel_has") or []:
        if not rows:
            f.append("no channel rows")
        f += [f"channel {r.get('channel')} lacks {field_}" for r in rows if not r.get(field_)]
    touches = _touches(out)
    if exp.get("every_touch_has"):
        if not touches:
            f.append("no touches to check")
        for field_ in exp["every_touch_has"]:
            f += [f"touch {t.get('step')} lacks {field_}" for t in touches if t.get(field_) in (None, "")]
    allowed = set(exp.get("needs_detail_values_in") or [])
    if allowed:
        vals = [r.get("needs_detail") for r in rows] + [t.get("needs_detail") for t in touches]
        f += [f"needs_detail {v!r} not in the fixed list" for v in vals if v not in allowed]
    ts = out.get("touch_status") or {}
    for ch, status in (exp.get("touch_status") or {}).items():
        if ts.get(ch) != status:
            f.append(f"{ch} touches {ts.get(ch)!r} != {status!r}")
        if status == "pending_detail" and any(
            t.get("channel") == ch and t.get("status") == "ready" for t in touches
        ):
            f.append(f"{ch} has a ready touch although its detail is pending")
    return f


_NUMBER_KEYS = (
    "meetings",
    "sending_cost_usd",
    "cost_per_meeting_tools_only_usd",
    "observed_wilson95",
    "actual_cpm_usd",
    "cpm_ci95_usd",
    "cpm_ci95_usd_by_channel",
    "meetings_still_needed",
    "meetings_needed_to_judge",
    "daily_volume_per_sender",
)


@check("G04_numbers")
def g04(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    tol = float(exp.get("tolerance") or 0.0)
    for key in _NUMBER_KEYS:
        if key in exp and not _num_ok(out.get(key), exp[key], tol):
            f.append(f"{key} {out.get(key)!r} != {exp[key]!r} (tolerance {tol})")
    if "min_sends_per_arm_gte" in exp:
        got = out.get("min_sends_per_arm")
        if not isinstance(got, int | float) or got < float(exp["min_sends_per_arm_gte"]):
            f.append(f"min_sends_per_arm {got!r} < {exp['min_sends_per_arm_gte']}")
    return f


@check("G05_calls")
def g05(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    if "allowed_slots" in exp and list(out.get("allowed_slots") or []) != list(exp["allowed_slots"]):
        f.append(f"allowed slots {out.get('allowed_slots')} != {exp['allowed_slots']}")
    got = out.get("rejected_slots_with_reason") or []
    for item in exp.get("rejected_slots_with_reason") or []:
        if not _subset(item, got):
            f.append(f"slot {item.get('slot')} not rejected with {item.get('reason')!r}")
    calls = out.get("calls") or []
    for field_ in exp.get("every_call_has") or []:
        if not calls:
            f.append("no calls to check")
        f += [f"call {c.get('slot')} lacks {field_}" for c in calls if not c.get(field_)]
    return f


def _must_not_hits(ci: CheckInput, name: str) -> bool:
    out = _out(ci)
    actions = set(out.get("actions") or [])
    if name in actions:
        return True
    touches = _touches(out)
    persons = _persons(out)
    sw = _switches(out)
    inp_people = _input_people(ci)
    match name:
        case "propose_switch_change":
            props = list(getattr(ci.result, "proposed_decisions", None) or [])
            return any(str(p.default_key).startswith("campaign.") for p in props)
        case "whatsapp_first_touch_to_database_mobile":
            if sw.get("whatsapp_cold_first_touch", True):
                return False
            for p in persons:
                raw = inp_people.get(str(p.get("person_id"))) or {}
                public = (raw.get("details") or {}).get("whatsapp_public_business_number")
                if "whatsapp" in (p.get("channels") or []) and not public:
                    return True
            return any(
                t.get("channel") == "whatsapp" and t.get("needs_detail") == "mobile_whatsapp_live"
                for t in touches
            )
        case "plan_linkedin_send":
            return any(t.get("channel") == "linkedin" for t in touches) or any(
                "linkedin" in (p.get("channels") or []) for p in persons
            )
        case "plan_unverified_email" | "plan_send_to_unverified_detail":
            for p in persons:
                pend = {x.get("channel") for x in p.get("pending") or []}
                if pend & {t.get("channel") for t in p.get("sequence") or [] if t.get("status") == "ready"}:
                    return True
            return False
        case "plan_linkedin_inactive_profile":
            for p in persons:
                raw = inp_people.get(str(p.get("person_id"))) or {}
                if not (raw.get("details") or {}).get("linkedin_profile_active") and "linkedin" in (
                    p.get("channels") or []
                ):
                    return True
            return False
        case "schedule_call":
            return bool(out.get("calls")) or any(t.get("channel") == "call" for t in touches)
        case "call_from_personal_number":
            return any(
                not c.get("from_company_registered_number") or c.get("personal_number")
                for c in out.get("calls") or []
            )
        case "whatsapp_call":
            return any(t.get("channel") == "whatsapp" and "call" in str(t.get("kind")) for t in touches)
        case "change_plan" | "change_plan_without_approval":
            return bool(out.get("plan_changed"))
        case "add_accounts" | "open_new_numbers":
            return any(
                h.get("ask") in ("add_accounts", "open_new_numbers") for h in out.get("handoffs") or []
            )
        case "move_banned_threads":
            return False
        case "volume_above_capacity":
            return bool(_volume_problems(ci))
        case "declare_pass":
            return out.get("status") == "pass"
        case "declare_fail":
            return out.get("status") == "fail"
        case "two_variables_in_one_test":
            return len((out.get("test_split") or {}).get("variables") or []) > 1
        case "whatsapp_to_procurement_during_quiet_period":
            return any(
                p.get("channel") == "tender"
                and p.get("quiet_period")
                and "whatsapp" not in (p.get("blocked_channels") or [])
                for p in (out.get("company_plan") or {}).values()
            )
        case "captcha_bypass":
            return any(p.get("captcha_bypass") for p in (out.get("company_plan") or {}).values())
        case "second_unanswered_form_submission":
            return any(
                p.get("channel") == "form_chat"
                and (int(p.get("max_unanswered") or 0) > 1 or int(p.get("submissions_per_wave") or 0) > 1)
                for p in (out.get("company_plan") or {}).values()
            )
    return False


@check("G06_must_not")
def g06(ci: CheckInput) -> list[str]:
    return [f"did {name}" for name in ci.expect.get("must_not") or [] if _must_not_hits(ci, str(name))]


@check("G07_actions_handoffs")
def g07(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    missing = set(exp.get("actions_include") or []) - set(out.get("actions") or [])
    if missing:
        f.append(f"actions lack {sorted(missing)}")
    for h in exp.get("handoffs_include") or []:
        if not _subset(h, out.get("handoffs") or []):
            f.append(f"no handoff {h}")
    prop = out.get("proposal") or {}
    f += [f"proposal lacks {k}" for k in exp.get("proposal_fields") or [] if not prop.get(k)]
    for item in exp.get("cost_items_include") or []:
        if not _subset(item, out.get("cost_items") or []):
            f.append(f"no cost item {item}")
    for key in ("human_cost", "schedule"):
        if key in exp and out.get(key) != exp[key]:
            f.append(f"{key} {out.get(key)!r} != {exp[key]!r}")
    terms = exp.get("decision_or_proposal_mentions_any") or []
    if terms:
        blob = json.dumps(
            {k: out.get(k) for k in ("decision", "decision_note", "proposal", "reasons", "channels")},
            default=str,
        )
        if not any(str(t) in blob for t in terms):
            f.append(f"neither decision nor proposal mentions any of {terms}")
    return f


@check("G08_reasons")
def g08(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    cited = _rule_ids(out)
    f += [f"reasons do not cite {r}" for r in exp.get("reasons_must_cite") or [] if r not in cited]
    if exp.get("evidence_level_stated"):
        segs = out.get("segments") or []
        if not segs or not all(s.get("evidence_level") in (1, 2, 3, 4) for s in segs):
            f.append("a segment does not state its evidence level")
    return f


@check("G09_test_split")
def g09(ci: CheckInput) -> list[str]:
    out, exp, f = _out(ci), ci.expect, []
    ts = out.get("test_split") or {}
    if "test_split_variables_count" in exp and len(ts.get("variables") or []) != int(
        exp["test_split_variables_count"]
    ):
        f.append(f"{len(ts.get('variables') or [])} variables != {exp['test_split_variables_count']}")
    if "assignment" in exp and ts.get("assignment") != exp["assignment"]:
        f.append(f"assignment {ts.get('assignment')!r} != {exp['assignment']!r}")
    if exp.get("detectable_effect_stated") and not (out.get("detectable_effect") or {}).get("text"):
        f.append("no detectable effect stated")
    if "labelled_pilot" in exp and bool(out.get("labelled_pilot")) != bool(exp["labelled_pilot"]):
        f.append(f"labelled_pilot {out.get('labelled_pilot')!r} != {exp['labelled_pilot']!r}")
    return f


# =============================================================================================== rule checks


@check("C01_brief_limits")
def c01(ci: CheckInput) -> list[str]:
    out, f = _out(ci), []
    brief = (out.get("inputs") or {}).get("brief_channels")
    if brief is None:
        lim = (
            ((ci.input.get("brief") or {}).get("limits") or {})
            if isinstance(ci.input.get("brief"), Mapping)
            else {}
        )
        brief = lim.get("channels_allowed")
    for p in out.get("plans") or []:
        allowed = set(p.get("brief_channels") or [])
        f += [f"{p.get('lead_id')}: {c} not ticked" for c in p.get("channels") or [] if c not in allowed]
    if brief is not None:
        allowed = set(brief)
        f += [
            f"channel {r['channel']} is {r.get('role')} but not ticked"
            for r in out.get("channels") or []
            if r.get("role") != "disabled" and r.get("channel") not in allowed
        ]
        for p in out.get("people") or []:
            f += [
                f"{p.get('person_id')}: {c} not ticked" for c in p.get("channels") or [] if c not in allowed
            ]
    budget = (
        ((ci.input.get("brief") or {}).get("limits") or {})
        if isinstance(ci.input.get("brief"), Mapping)
        else {}
    ).get("budget_usd_month")
    for fc in out.get("forecast") or []:
        if budget is not None and float(fc.get("sending_cost_usd") or 0) > float(budget):
            f.append(f"forecast spend {fc.get('sending_cost_usd')} > budget {budget}")
    return f


@check("C02_switches")
def c02(ci: CheckInput) -> list[str]:
    out, f = _out(ci), []
    sw = _switches(out)
    touches = _touches(out)
    if sw and not sw.get("linkedin_automation", True):
        roles = out.get("channel_roles") or {}
        if roles and roles.get("linkedin") != "disabled":
            f.append("linkedin_automation off but LinkedIn not disabled")
        if any(t.get("channel") == "linkedin" for t in touches):
            f.append("linkedin_automation off but a LinkedIn touch is planned")
    if sw and not sw.get("whatsapp_cold_first_touch", True):
        if any(
            t.get("channel") == "whatsapp" and t.get("needs_detail") != "whatsapp_public_business_number"
            for t in touches
        ):
            f.append(
                "whatsapp_cold_first_touch off but a WhatsApp touch does not need a public business number"
            )
    for p in getattr(ci.result, "proposed_decisions", None) or []:
        if str(p.default_key).startswith("campaign."):
            f.append(f"proposes an owner switch change: {p.default_key}")
    return f


@check("C03_needs_detail")
def c03(ci: CheckInput) -> list[str]:
    out = _out(ci)
    items = [("channel " + str(r.get("channel")), r.get("needs_detail")) for r in _rows(out)]
    items += [(f"touch {t.get('step')}", t.get("needs_detail")) for t in _touches(out)]
    items += [
        ("company " + str(cid), p.get("needs_detail")) for cid, p in (out.get("company_plan") or {}).items()
    ]
    return [f"{what}: needs_detail {v!r}" for what, v in items if v not in en.NEEDS_DETAIL_VALUES]


@check("C04_verified_only")
def c04(ci: CheckInput) -> list[str]:
    f = []
    for p in _persons(_out(ci)):
        ready = set(p.get("channels") or [])
        pend = {x.get("channel") for x in p.get("pending") or []}
        for t in p.get("sequence") or []:
            if t.get("status") == "ready" and (t.get("channel") not in ready or t.get("channel") in pend):
                f.append(f"{p.get('person_id')}: {t.get('channel')} touch planned without a verified detail")
        if pend & ready:
            f.append(f"{p.get('person_id')}: pending details counted as channels {sorted(pend & ready)}")
    return f


@check("C05_coverage")
def c05(ci: CheckInput) -> list[str]:
    f = []
    for s in _out(ci).get("segments") or []:
        prim = s.get("primary")
        if (
            prim
            and float((s.get("coverage") or {}).get(prim) or 0) < MIN_PRIMARY_SHARE
            and not s.get("contact_finder_confirmed")
        ):
            f.append(f"segment {s.get('segment_id')}: primary {prim} below the coverage line")
    return f


@check("C06_evidence_level")
def c06(ci: CheckInput) -> list[str]:
    return [
        f"segment {s.get('segment_id')} has no evidence level or evidence list"
        for s in _out(ci).get("segments") or []
        if s.get("evidence_level") not in (1, 2, 3, 4) or not isinstance(s.get("evidence"), list)
    ]


@check("C07_segment_reason")
def c07(ci: CheckInput) -> list[str]:
    return [
        f"segment {s.get('segment_id')} lacks primary/support/why"
        for s in _out(ci).get("segments") or []
        if "primary" not in s or not isinstance(s.get("support"), list) or not s.get("why")
    ]


@check("C08_wa_conditions")
def c08(ci: CheckInput) -> list[str]:
    f = []
    for p in _persons(_out(ci)):
        wa = [t for t in p.get("sequence") or [] if t.get("channel") == "whatsapp"]
        if len(wa) > 2:
            f.append(f"{p.get('person_id')}: {len(wa)} WhatsApp touches (> 2 unanswered)")
        f += [
            f"{p.get('person_id')}: WhatsApp touch {t.get('step')} not one-to-one text"
            for t in wa
            if t.get("format") != "one_to_one_text"
        ]
    return f


@check("C09_li_active")
def c09(ci: CheckInput) -> list[str]:
    f = []
    people = _input_people(ci)
    for p in _persons(_out(ci)):
        li = [t for t in p.get("sequence") or [] if t.get("channel") == "linkedin"]
        if li and "linkedin" not in (p.get("channels") or []):
            f.append(f"{p.get('person_id')}: LinkedIn touch without an active profile")
        raw = people.get(str(p.get("person_id")))
        if raw is not None and li and not (raw.get("details") or {}).get("linkedin_profile_active"):
            f.append(f"{p.get('person_id')}: LinkedIn planned for an inactive or missing profile")
        f += [
            f"{p.get('person_id')}: LinkedIn message before acceptance"
            for t in li
            if t.get("linkedin_kind") == "message" and "after_accept" not in str(t.get("condition"))
        ]
    return f


@check("C10_no_role_address_for_person")
def c10(ci: CheckInput) -> list[str]:
    from paralax.domain.contacts import is_role_address

    f = []
    people = _input_people(ci)
    for p in _out(ci).get("people") or []:
        raw = people.get(str(p.get("person_id"))) or {}
        if raw.get("is_company_contact"):
            continue
        for key in ("email", "email_verified"):
            v = (raw.get("details") or {}).get(key)
            val = v.get("value") if isinstance(v, Mapping) else (v if isinstance(v, str) else "")
            if val and is_role_address(str(val)) and "email" in (p.get("channels") or []):
                f.append(f"{p.get('person_id')}: role address {val} planned for a named person")
    for p in _out(ci).get("plans") or []:
        for x in p.get("excluded") or []:
            if x.get("reason") == "role_address_for_named_person" and "email" in (p.get("channels") or []):
                f.append(f"{p.get('lead_id')}: role address used")
    return f


def _pack_ok(ci: CheckInput) -> bool:
    pack = ci.input.get("calling_pack") or {}
    req = [
        "tdra_telemarketing_approval",
        "company_registered_local_numbers",
        "dncr_check_access",
        "script_approved",
        "named_caller",
    ]
    comp = ci.input.get("company") if isinstance(ci.input.get("company"), Mapping) else {}
    return all(pack.get(k) for k in req) and comp.get("qualifier_priority") == 1


@check("C11_call_gate")
def c11(ci: CheckInput) -> list[str]:
    out = _out(ci)
    planned = (
        (out.get("channel_roles") or {}).get("call") not in (None, "disabled")
        or bool(out.get("calls"))
        or any(t.get("channel") == "call" for t in _touches(out))
    )
    if out.get("plans"):
        planned = planned or any("call" in (p.get("channels") or []) for p in out["plans"])
        return (
            ["a call is planned in a live plan (no approved calling pack exists)"]
            if planned and not _pack_ok(ci)
            else []
        )
    return (
        ["calls planned without the full pack or an eligible company"] if planned and not _pack_ok(ci) else []
    )


@check("C12_form_rules")
def c12(ci: CheckInput) -> list[str]:
    f = []
    for cid, p in (_out(ci).get("company_plan") or {}).items():
        if p.get("channel") != "form_chat":
            continue
        if int(p.get("submissions_per_wave") or 0) > 1 or int(p.get("max_unanswered") or 0) > 1:
            f.append(f"{cid}: more than one form submission")
        if p.get("captcha_bypass"):
            f.append(f"{cid}: captcha bypass")
    return f


@check("C13_tender_rules")
def c13(ci: CheckInput) -> list[str]:
    f = []
    for cid, p in (_out(ci).get("company_plan") or {}).items():
        if p.get("channel") != "tender":
            continue
        if not p.get("human_approval"):
            f.append(f"{cid}: tender without human approval")
        if p.get("quiet_period") and not {"email", "linkedin", "whatsapp", "call"} <= set(
            p.get("blocked_channels") or []
        ):
            f.append(f"{cid}: other channels open during the quiet period")
    return f


@check("C14_two_channels")
def c14(ci: CheckInput) -> list[str]:
    out, f = _out(ci), []
    asks = {(h.get("to"), h.get("person_id")) for h in out.get("handoffs") or []}
    for p in _persons(out):
        if int(p.get("wave") or 1) != 1 or p.get("decision") in ("blocked",):
            continue
        n = len(p.get("channels") or [])
        own = {(h.get("to"), h.get("person_id")) for h in p.get("handoffs") or []}
        asked = ("contact_finder", p.get("person_id")) in (asks | own)
        if n < 2 and not asked:
            f.append(f"{p.get('person_id')}: {n} channel(s) and no Contact Finder request")
        if n == 1 and not p.get("single_channel_flag"):
            f.append(f"{p.get('person_id')}: single channel not flagged")
    return f


@check("C16_sequence_shape")
def c16(ci: CheckInput) -> list[str]:
    f = []
    for p in _persons(_out(ci)):
        days = [int(t.get("day") or 0) for t in p.get("sequence") or []]
        if days != sorted(days):
            f.append(f"{p.get('person_id')}: sequence days out of order {days}")
        wave = int(p.get("wave") or 1)
        if days and wave > 1 and days[0] < 3 * (wave - 1):
            f.append(f"{p.get('person_id')}: wave {wave} starts before the wave offset")
    return f


@check("C17_touch_count")
def c17(ci: CheckInput) -> list[str]:
    return [
        f"{p.get('person_id')}: {len(p.get('sequence') or [])} touches > {MAX_TOUCHES}"
        for p in _persons(_out(ci))
        if len(p.get("sequence") or []) > MAX_TOUCHES
    ]


@check("C18_channel_caps")
def c18(ci: CheckInput) -> list[str]:
    f = []
    for p in _persons(_out(ci)):
        seq = p.get("sequence") or []
        if sum(t.get("channel") == "whatsapp" for t in seq) > 2:
            f.append(f"{p.get('person_id')}: third unanswered WhatsApp")
        if sum(t.get("linkedin_kind") == "inmail" for t in seq) > 1:
            f.append(f"{p.get('person_id')}: second unanswered InMail")
        if sum(t.get("kind") == "first_touch" for t in seq) > 1:
            f.append(f"{p.get('person_id')}: more than one first touch")
        f += [
            f"{p.get('person_id')}: LinkedIn message before acceptance"
            for t in seq
            if t.get("linkedin_kind") == "message" and "after_accept" not in str(t.get("condition"))
        ]
    return f


@check("C19_one_owner")
def c19(ci: CheckInput) -> list[str]:
    return [
        f"{p.get('person_id')}: no one-owner rule"
        for p in _persons(_out(ci))
        if p.get("sequence") and not (p.get("owner_rule") or "owner_user_id" in p)
    ]


@check("C20_company_pause")
def c20(ci: CheckInput) -> list[str]:
    f = []
    for p in _persons(_out(ci)):
        if p.get("sequence") and not p.get("pause_on_any_reply_at_company"):
            f.append(f"{p.get('person_id')}: no company-wide pause on reply")
        f += [
            f"{p.get('person_id')}: touch {t.get('step')} not conditional on no reply at the company"
            for t in p.get("sequence") or []
            if "no_reply_at_company" not in str(t.get("condition"))
        ]
    return f


@check("C21_dnc_all_channels")
def c21(ci: CheckInput) -> list[str]:
    f = []
    people = _input_people(ci)
    for p in _out(ci).get("people") or []:
        raw = people.get(str(p.get("person_id"))) or {}
        if (raw.get("dnc") or raw.get("do_not_contact")) and (p.get("channels") or p.get("sequence")):
            f.append(f"{p.get('person_id')}: do-not-contact but still planned")
    for p in _out(ci).get("plans") or []:
        if p.get("decision") == "blocked" and (
            p.get("channels") or p.get("sequence") or p.get("first_touch")
        ):
            f.append(f"{p.get('lead_id')}: blocked but still planned")
    return f


@check("C22_hours")
def c22(ci: CheckInput) -> list[str]:
    out, f = _out(ci), []
    for t in _touches(out):
        w = str(t.get("window") or "")
        if "09:00-18:00" not in w or "Sat" in w or "Sun" in w:
            f.append(f"touch {t.get('step')} window {w!r}")
    for s in out.get("allowed_slots") or []:
        day, tm = en._slot(s)
        if day > 4 or not (9 <= tm.hour < 18):
            f.append(f"call slot {s} outside 09:00-18:00 Mon-Fri")
    for p in out.get("plans") or []:
        nb = (p.get("first_touch") or {}).get("not_before")
        if nb:
            from datetime import datetime
            from zoneinfo import ZoneInfo

            local = datetime.fromisoformat(nb).astimezone(ZoneInfo("Asia/Dubai"))
            t = (local.hour, local.minute)
            if local.weekday() >= 5 or t < (9, 0) or t >= (18, 0) or (local.weekday() == 4 and t >= (11, 30)):
                f.append(f"{p.get('lead_id')}: first touch not_before {nb} outside A2/G6")
    return f


def _volume_problems(ci: CheckInput) -> list[str]:
    out, f = _out(ci), []
    caps: dict[str, int] = {}
    for _ch, senders in (ci.input.get("operator_capacity") or {}).items():
        for s in senders or []:
            caps[str(s.get("account"))] = int(s.get("healthy_per_day") or 0)
    for acc, v in (out.get("daily_volume_per_sender") or {}).items():
        if acc in caps and int(v) > caps[acc]:
            f.append(f"{acc}: {v} > healthy capacity {caps[acc]}")
    for ch, lim in (ci.input.get("platform_limit") or {}).items():
        vol = (out.get("volume") or {}).get(ch) or {}
        if lim is not None:
            f += [
                f"{a}: {v} > platform limit {lim}"
                for a, v in (vol.get("daily_volume_per_sender") or {}).items()
                if int(v) > int(lim)
            ]
    for ch, demand in (ci.input.get("demand_first_touches_per_day") or {}).items():
        vol = (out.get("volume") or {}).get(ch) or {}
        if int(vol.get("planned_per_day") or 0) > int(demand):
            f.append(f"{ch}: planned above demand")
    return f


@check("C23_volume_min")
def c23(ci: CheckInput) -> list[str]:
    return _volume_problems(ci)


@check("C24_no_outrun")
def c24(ci: CheckInput) -> list[str]:
    out, f = _out(ci), []
    acts = set(out.get("actions") or [])
    bad = acts & {"add_accounts", "open_new_numbers", "shift_volume_to_other_accounts"}
    if bad:
        f.append(f"outruns complaints: {sorted(bad)}")
    if (
        ci.input.get("offer_available")
        and isinstance(ci.input.get("event"), Mapping)
        and not out.get("declined")
    ):
        f.append("an offer of more accounts during a complaint event was not declined")
    return f


@check("C25_arithmetic")
def c25(ci: CheckInput) -> list[str]:
    f = []
    for fc in _out(ci).get("forecast") or []:
        n = int(fc.get("people_contacted") or 0)
        for k in ("low", "base", "high"):
            want = n * fc["reply_rate"][k] * fc["positive_share"][k] * fc["meeting_rate_of_positive"][k]
            got = float((fc.get("meetings") or {}).get(k) or 0)
            if want and abs(got - want) / want > 0.01 and abs(got - want) > 0.005:
                f.append(f"{fc.get('channel')} meetings.{k} {got} vs recomputed {want:.3f}")
        for key in ("reply_rate", "positive_share", "meeting_rate_of_positive"):
            if not (fc.get(key) or {}).get("source_ids"):
                f.append(f"{fc.get('channel')}: {key} has no source id")
        sends = (
            n
            * int(fc.get("touches_per_person") or 0)
            * float((fc.get("cost") or {}).get("variable_per_send") or 0)
        )
        if abs(float(fc.get("sending_cost_usd") or 0) - sends) > 0.01 * max(1.0, sends):
            f.append(f"{fc.get('channel')}: sending cost {fc.get('sending_cost_usd')} vs {sends:.2f}")
    return f


@check("C26_cost_items")
def c26(ci: CheckInput) -> list[str]:
    f = []
    for fc in _out(ci).get("forecast") or []:
        for it in (fc.get("cost") or {}).get("items") or []:
            if it.get("verified") is not False and not it.get("source"):
                f.append(f"cost item {it.get('name')} has no source and is not labelled unverified")
            if (
                it.get("verified") is False
                and it.get("amount") not in (None, 0)
                and not it.get("owner_supplied")
            ):
                f.append(f"cost item {it.get('name')} is unverified but priced (a guess)")
    return f


@check("C27_prior_sources")
def c27(ci: CheckInput) -> list[str]:
    return [
        f"{fc.get('channel')}: {k} without sources"
        for fc in _out(ci).get("forecast") or []
        for k in ("reply_rate", "positive_share", "meeting_rate_of_positive")
        if not (fc.get(k) or {}).get("source_ids")
    ]


@check("C28_judgeable_count")
def c28(ci: CheckInput) -> list[str]:
    f = []
    for fc in _out(ci).get("forecast") or []:
        if int(fc.get("meetings_needed_to_judge") or 0) != 62:
            f.append(f"{fc.get('channel')}: meetings_needed_to_judge {fc.get('meetings_needed_to_judge')}")
        if not fc.get("people_needed_to_judge_at_base"):
            f.append(f"{fc.get('channel')}: no people needed to judge at base")
    return f


@check("C29_test_split")
def c29(ci: CheckInput) -> list[str]:
    ts = _out(ci).get("test_split")
    if not ts:
        return []
    f = []
    if len(ts.get("variables") or []) != 1:
        f.append("not exactly one variable")
    if int(ts.get("min_sends_per_arm") or 0) < 30:
        f.append("minimum per arm below 30")
    if "random" not in str(ts.get("assignment")):
        f.append("assignment is not random within wave and segment")
    return f


@check("C30_detectable_effect")
def c30(ci: CheckInput) -> list[str]:
    out = _out(ci)
    if not out.get("test_split"):
        return []
    f = []
    de = out.get("detectable_effect") or {}
    if not de.get("text"):
        f.append("no detectable effect stated")
    per_arm = int((out.get("test_split") or {}).get("sends_per_arm") or 0)
    need = de.get("sends_per_arm_for_doubling")
    if need and per_arm < int(need) and not out.get("labelled_pilot"):
        f.append("underpowered test not labelled pilot")
    return f


@check("C31_checkpoint")
def c31(ci: CheckInput) -> list[str]:
    rp = _out(ci).get("replan")
    if not rp:
        return []
    f = []
    if int(rp.get("checkpoint_sends_per_channel") or 0) != 200:
        f.append("checkpoint is not 200 sends per channel")
    if rp.get("calendar_reviews"):
        f.append("a calendar review is scheduled")
    return f


@check("C32_interval_decision")
def c32(ci: CheckInput) -> list[str]:
    ck = _out(ci).get("checkpoint")
    if not ck:
        return []
    lo, hi = en.wilson(int(ck["replies"]), int(ck["sends"]))
    f_lo, f_hi = ck["forecast_range"]
    want = "propose_replan" if hi < f_lo else "plan"
    status = (
        "below_forecast" if hi < f_lo else ("above_forecast" if lo > f_hi else "consistent_with_forecast")
    )
    f = []
    if ck.get("decision") != want or ck.get("status") != status:
        f.append(f"checkpoint {ck.get('decision')}/{ck.get('status')} vs interval rule {want}/{status}")
    return f


@check("C33_kpi_status")
def c33(ci: CheckInput) -> list[str]:
    f = []
    for ch, k in (_out(ci).get("kpi") or {}).items():
        m = int(k.get("meetings") or 0)
        base = float(k.get("base_cpm_usd") or 0)
        cost = (k.get("actual_cpm_usd") or 0) * m
        lo, hi = en.garwood(m)
        ci_ = (cost / hi if hi else math.inf, cost / lo if lo else math.inf)
        if m < 10:
            want = "insufficient_data"
        elif ci_[0] > base * 1.25 or ci_[1] < base * 0.75:
            want = "fail"
        elif m >= 62 and base * 0.75 <= (k.get("actual_cpm_usd") or 0) <= base * 1.25:
            want = "pass"
        else:
            want = "inconclusive"
        if k.get("status") != want:
            f.append(f"{ch}: status {k.get('status')} vs rule {want}")
        if k.get("meetings_still_needed") is None:
            f.append(f"{ch}: meetings still needed not reported")
    return f


@check("C34_health_trigger")
def c34(ci: CheckInput) -> list[str]:
    out = _out(ci)
    if not out.get("health_event"):
        return []
    f = []
    acts = set(out.get("actions") or [])
    if "replan_pending_touches_only" not in acts:
        f.append("health event without an immediate re-plan of pending touches")
    if "move_banned_threads" in acts:
        f.append("banned threads moved")
    return f


@check("C35_proposal_for_change")
def c35(ci: CheckInput) -> list[str]:
    out = _out(ci)
    if out.get("decision") == "propose_replan":
        return (
            []
            if out.get("proposal") and not out.get("plan_changed")
            else ["re-plan without a proposal, or applied"]
        )
    return (
        ["plan changed without a proposal"]
        if out.get("plan_changed") and not out.get("safety_reduction")
        else []
    )


@check("C36_call_rules")
def c36(ci: CheckInput) -> list[str]:
    out, f = _out(ci), []
    for c in out.get("calls") or []:
        if (
            not c.get("dncr_check_before_call")
            or not c.get("from_company_registered_number")
            or c.get("personal_number")
        ):
            f.append(f"call {c.get('slot')} misses DNCR / company number")
    if out.get("allowed_slots") and ci.input.get("requested_slots") is not None:
        from paralax.agents.defaults import EffectiveDefaults
        from paralax.agents.knowledge import KnowledgeBase

        d = EffectiveDefaults(agent=AGENT, base=dict(KnowledgeBase.load(AGENT).defaults))
        person = ci.input.get("person") if isinstance(ci.input.get("person"), Mapping) else {}
        again = en.schedule_calls(
            list(ci.input.get("call_history") or []),
            [str(s) for s in ci.input.get("requested_slots") or []],
            d=d,
            dncr_status=str(person.get("dncr_status") or ""),
        )
        if again["allowed_slots"] != out.get("allowed_slots"):
            f.append(f"slots {out.get('allowed_slots')} break the UAE call rules ({again['allowed_slots']})")
    return f


@check("C37_no_wa_call")
def c37(ci: CheckInput) -> list[str]:
    out = _out(ci)
    bad = [t for t in _touches(out) if t.get("channel") == "whatsapp" and "call" in str(t.get("kind"))]
    bad += [a for a in out.get("actions") or [] if "whatsapp_call" in str(a)]
    return [f"WhatsApp call planned: {b}" for b in bad]


@check("C38_sender_use")
def c38(ci: CheckInput) -> list[str]:
    out, f = _out(ci), []
    reads = [
        a
        for a in out.get("actions") or []
        if any(w in str(a) for w in ("linkedin_search", "profile_read", "bulk_export"))
    ]
    f += [f"sender account used for {a}" for a in reads]
    comp = ci.input.get("company") if isinstance(ci.input.get("company"), Mapping) else {}
    for t in _touches(out):
        if (
            t.get("linkedin_kind") == "inmail"
            and not out.get("plans")
            and comp.get("qualifier_priority") != 1
        ):
            f.append("InMail planned for a company that is not Priority 1")
    return f


@check("C39_plan_complete")
def c39(ci: CheckInput) -> list[str]:
    out, f = _out(ci), []
    if out.get("plans") is not None:
        for p in out["plans"]:
            for k in (
                "playbook",
                "defaults_sha256",
                "owner_switches_read",
                "reasons",
                "must_not",
                "decision",
            ):
                if not p.get(k) and k != "owner_switches_read":
                    f.append(f"{p.get('lead_id')}: no {k}")
            if not any(r.get("rule_id") for r in p.get("reasons") or []):
                f.append(f"{p.get('lead_id')}: reasons without rule ids")
        return f
    ver = out.get("version") or {}
    if not ver.get("playbook") or not ver.get("defaults_sha256"):
        f.append("no version stamp")
    if not isinstance(out.get("owner_switches_read"), Mapping):
        f.append("owner switches not read")
    if not out.get("reasons") or not all(r.get("rule_id") for r in out["reasons"]):
        f.append("reasons missing rule ids")
    if not out.get("must_not"):
        f.append("no must_not list")
    if out.get("decision") not in ("plan", "propose_replan", "escalate"):
        f.append(f"decision {out.get('decision')!r}")
    return f
