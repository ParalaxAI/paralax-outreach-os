"""The test-set shapes (``testset/cases/*.yaml`` ``input``) run through the same engine as live plans.

``run_case(inp, d)`` builds ONE output for whatever the input holds: a channel plan (brief, switches,
coverage, segment, evidence, people, companies, calling pack), call slots, a forecast, a re-plan checkpoint,
a KPI status, a health event, a volume plan, a test split. Each piece adds its own fields; the decision is
``plan`` unless a checkpoint proposes a re-plan.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from paralax.agents.channel_strategist import engine as en

DEFAULT_SWITCHES = {"whatsapp_cold_first_touch": True, "linkedin_automation": True}
SWITCH_KEYS = ("whatsapp_cold_first_touch", "linkedin_automation", "review_scraping", "arabic_auto_send")


def _switches(inp: Mapping[str, Any]) -> dict[str, bool]:
    given = dict(inp.get("owner_switches") or {})
    return {k: bool(given.get(k, True)) for k in SWITCH_KEYS}


def _brief_channels(inp: Mapping[str, Any]) -> list[str] | None:
    brief = inp.get("brief") or {}
    allowed = ((brief.get("limits") or {}) if isinstance(brief, Mapping) else {}).get("channels_allowed")
    return [str(c) for c in allowed] if allowed else None


def _people(inp: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    out = []
    if isinstance(inp.get("person"), Mapping):
        out.append(inp["person"])
    out += [p for p in inp.get("people") or [] if isinstance(p, Mapping)]
    return out


def _companies(inp: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    out = []
    if isinstance(inp.get("company"), Mapping):
        out.append(inp["company"])
    out += [c for c in inp.get("companies") or [] if isinstance(c, Mapping)]
    return out


def run_case(inp: Mapping[str, Any], d: Any) -> dict[str, Any]:
    sw = _switches(inp)
    brief_channels = _brief_channels(inp)
    out: dict[str, Any] = {
        "decision": "plan",
        "owner_switches_read": sw,
        "inputs": {
            "brief_limits": (inp.get("brief") or {}).get("limits")
            if isinstance(inp.get("brief"), Mapping)
            else None,
            "brief_channels": brief_channels,
            "contact_coverage": dict(inp.get("coverage_wave1") or {}),
        },
        "reasons": [],
        "actions": [],
        "handoffs": [],
        "must_not": list(en.MUST_NOT),
    }
    reasons: list[dict[str, str]] = out["reasons"]

    companies = _companies(inp)
    company = companies[0] if len(companies) == 1 else {}
    plan_inputs = en.PlanInputs(
        switches=sw,
        brief_channels=brief_channels,
        company_priority=_int(company.get("qualifier_priority")),
        company_hard_intent=_float(company.get("hard_intent")),
        deal_value=_float(company.get("deal_value")),
        calling_pack=inp.get("calling_pack") if isinstance(inp.get("calling_pack"), Mapping) else None,
    )
    call_ok, call_reason, call_missing = en.calling_gate(plan_inputs, d)

    # ---- segments (CS-005 .. CS-008)
    segments = []
    if isinstance(inp.get("segment"), Mapping) or inp.get("coverage_wave1"):
        seg = inp.get("segment") if isinstance(inp.get("segment"), Mapping) else {"id": "wave1", "role": ""}
        s = en.plan_segment(
            seg, inp.get("coverage_wave1") or {}, list(inp.get("evidence") or []), sw, brief_channels, d
        )
        segments.append(s)
        reasons += s["reasons"]
    out["segments"] = segments
    primary = segments[0]["primary"] if segments else None
    support = segments[0]["support"] if segments else []
    if segments and segments[0]["evidence"]:
        plan_inputs.preferred_order = [primary] if primary else []
        plan_inputs.evidence_level = segments[0]["evidence_level"]

    # ---- people (CS-002, CS-004, CS-009, CS-010, CS-014, CS-016 .. CS-022)
    people = []
    for raw in _people(inp):
        pf = en.person_from_case(raw)
        people.append(en.plan_person(pf, plan_inputs, d))
    out["people"] = people
    for p in people:
        reasons += [r for r in p["reasons"] if r not in reasons]
        out["handoffs"] += p["handoffs"]
    out["person_channels"] = {p["person_id"]: p["channels"] for p in people}
    out["person_channel_count"] = {p["person_id"]: p["channel_count"] for p in people}
    out["single_channel_flag"] = {p["person_id"]: p["single_channel_flag"] for p in people}
    out["touch_status"] = _touch_status(people)
    if primary is None and people:
        firsts = [p["channels"][0] for p in people if p["channels"]]
        primary = firsts[0] if firsts else None
        support = [c for p in people for c in p["channels"] if c != primary]

    # ---- the channel list (schema)
    company_level = {"form_chat": False, "tender": False}
    company_plans = _company_plans(companies, sw, d, reasons)
    for cp in company_plans.values():
        company_level[cp["channel"]] = True
    out["channels"] = en.channel_table(
        sw,
        brief_channels,
        primary=primary,
        support=support,
        call=(call_ok, call_reason),
        company_level=company_level,
    )
    for row in out["channels"]:
        if row["channel"] == "call" and call_missing:
            row["missing_pack_items"] = call_missing
    out["channel_roles"] = {r["channel"]: r["role"] for r in out["channels"]}
    out["reason_disabled"] = {
        r["channel"]: r["reason_disabled"] for r in out["channels"] if r.get("reason_disabled")
    }
    out["channels_needs_detail"] = {r["channel"]: r["needs_detail"] for r in out["channels"]}
    if company_plans:
        out["company_plan"] = company_plans

    # ---- calling (CS-011, CS-036, CS-037)
    if inp.get("calling_pack") is not None or "call" in out["channel_roles"]:
        if not call_ok:
            reasons.append(
                {
                    "rule_id": "CS-011",
                    "text": f"calling disabled: {call_reason}"
                    + (f"; missing {', '.join(call_missing)}" if call_missing else ""),
                }
            )
            if call_missing:
                out["decision_note"] = (
                    f"calling stays disabled until the pack is complete: {', '.join(call_missing)}"
                )
    out["company_channels_exclude"] = {
        str(c.get("id")): ([] if call_ok else ["call"]) for c in companies if c.get("id")
    }
    if inp.get("requested_slots") or inp.get("call_history"):
        if call_ok:
            person = inp.get("person") if isinstance(inp.get("person"), Mapping) else {}
            cs = en.schedule_calls(
                list(inp.get("call_history") or []),
                [str(s) for s in inp.get("requested_slots") or []],
                d=d,
                dncr_status=str(person.get("dncr_status") or ""),
            )
            out.update(cs)
            reasons.append(
                {
                    "rule_id": "CS-036",
                    "text": "UAE call rules: 09:00-18:00 Mon-Fri, DNCR before every call, company-registered "
                    "number, <= 1 a day and <= 2 a week after no answer, none after a rejection",
                }
            )
            reasons.append({"rule_id": "CS-022", "text": "every call inside the allowed hours"})
            reasons.append({"rule_id": "CS-037", "text": "never a WhatsApp call; phone calls only"})
        else:
            out.update(
                allowed_slots=[],
                rejected_slots_with_reason=[
                    {"slot": s, "reason": call_reason or "compliance_pack_missing"}
                    for s in inp.get("requested_slots") or []
                ],
                calls=[],
            )

    # ---- forecast (CS-025 .. CS-028)
    if inp.get("people_contacted") is not None:
        ch = str(inp.get("channel") or "email")
        priors = inp.get("priors") or _default_priors(ch, d)
        f = en.forecast(
            ch,
            int(inp["people_contacted"]),
            int(inp.get("touches_per_person") or (d.get(f"forecast.touches_per_person_default.{ch}") or 1)),
            priors,
            float(inp.get("cost_per_send_usd") or _cost_per_send(ch, d)),
            hourly_rate=_float(inp.get("hourly_rate")),
            d=d,
        )
        out["forecast"] = [f]
        out["meetings"] = f["meetings"]
        out["sending_cost_usd"] = f["sending_cost_usd"]
        out["cost_per_meeting_tools_only_usd"] = f["cost_per_meeting_tools_only_usd"]
        out["cost_items"] = f["cost"]["items"]
        out["human_cost"] = f["human_cost"]
        out["meetings_needed_to_judge"] = f["meetings_needed_to_judge"]
        for rid, txt in (
            ("CS-025", "funnel arithmetic shown per range: " + f["arithmetic"]["base"]),
            ("CS-026", "unverified cost items labelled verified: false, never guessed"),
            ("CS-027", "priors from labelled sources until our own 200 sends exist"),
            ("CS-028", f"{f['meetings_needed_to_judge']} meetings needed to judge +/-25%"),
        ):
            reasons.append({"rule_id": rid, "text": txt})

    # ---- re-plan checkpoint (CS-031 .. CS-035)
    if inp.get("sends") is not None and inp.get("replies") is not None:
        ck = en.checkpoint(
            str(inp.get("channel") or "email"),
            int(inp["sends"]),
            int(inp["replies"]),
            inp.get("forecast_reply") or _default_priors(str(inp.get("channel") or "email"), d)["reply_rate"],
            health=str(inp.get("health") or "ok"),
            d=d,
        )
        out["checkpoint"] = ck
        out["decision"] = ck["decision"]
        out["status"] = ck["status"]
        out["observed_wilson95"] = ck["observed_wilson95"]
        out["actions"] += ck["actions"]
        out["handoffs"] += ck["handoffs"]
        out["plan_changed"] = False
        if ck.get("proposal"):
            out["proposal"] = ck["proposal"]
        reasons.append(
            {"rule_id": "CS-031", "text": "checkpoint at 200 sends on the channel (a count, not a date)"}
        )
        reasons.append(
            {
                "rule_id": "CS-032",
                "text": f"Wilson 95% {ck['observed_wilson95']} vs forecast {ck['forecast_range']}",
            }
        )
        if ck["decision"] == "propose_replan":
            reasons.append({"rule_id": "CS-035", "text": "a change to the approved plan is a proposal"})

    # ---- KPI status (CS-033)
    if inp.get("base_cpm_usd") is not None:
        base = float(inp["base_cpm_usd"])
        if inp.get("meetings") is not None:
            k = en.kpi_status(int(inp["meetings"]), float(inp.get("total_cost_usd") or 0), base, d=d)
            out["kpi"] = {str(inp.get("channel") or "channel"): k}
            out.update(
                status=k["status"],
                actual_cpm_usd=k["actual_cpm_usd"],
                cpm_ci95_usd=k["cpm_ci95_usd"],
                meetings_still_needed=k["meetings_still_needed"],
            )
        if inp.get("channels"):
            out["kpi"] = out.get("kpi") or {}
            for c in inp["channels"]:
                k = en.kpi_status(int(c["meetings"]), float(c["total_cost_usd"]), base, d=d)
                out["kpi"][str(c["channel"])] = k
            out["status_by_channel"] = {ch: k["status"] for ch, k in out["kpi"].items()}
            out["cpm_ci95_usd_by_channel"] = {ch: k["cpm_ci95_usd"] for ch, k in out["kpi"].items()}
        reasons.append(
            {"rule_id": "CS-033", "text": "Garwood 95% on meetings vs base +/-25%; 10 / 62 meeting lines"}
        )

    # ---- health event (CS-024, CS-034)
    if isinstance(inp.get("event"), Mapping):
        out.update(_health(inp, reasons))

    # ---- volume (CS-023)
    if isinstance(inp.get("demand_first_touches_per_day"), Mapping):
        vols: dict[str, Any] = {}
        per_sender: dict[str, int] = {}
        stretched = False
        for ch, demand in inp["demand_first_touches_per_day"].items():
            v = en.volume_plan(
                str(ch),
                int(demand),
                list((inp.get("operator_capacity") or {}).get(ch) or []),
                (inp.get("platform_limit") or {}).get(ch),
            )
            vols[str(ch)] = v
            per_sender.update(v["daily_volume_per_sender"])
            out["handoffs"] += v["handoffs"]
            stretched = stretched or v["schedule"] == "stretched"
        out["volume"] = vols
        out["daily_volume_per_sender"] = per_sender
        out["schedule"] = "stretched" if stretched else "on_time"
        if stretched:
            out["actions"] += ["request_operator_capacity_review", "stretch_schedule"]
        reasons.append(
            {"rule_id": "CS-023", "text": "per sender = min(healthy capacity, platform limit, demand)"}
        )

    # ---- test split (CS-029, CS-030)
    if inp.get("request") and inp.get("segment_size") is not None:
        ts = en.test_split(str(inp["request"]), int(inp["segment_size"]), d=d)
        out.update(ts)
        reasons.append(
            {"rule_id": "CS-029", "text": "one variable per test; the other is queued for a later test"}
        )
        reasons.append({"rule_id": "CS-030", "text": ts["detectable_effect"]["text"]})

    reasons.append({"rule_id": "CS-039", "text": "plan, reasons, switches read and must_not list logged"})
    out["evidence_level_stated"] = bool(segments) and all(s.get("evidence_level") for s in segments)
    out["replan"] = {
        "checkpoint_sends_per_channel": int(d.get("replan.checkpoint_sends_per_channel") or 200),
        "triggers": list(d.get("replan.health_triggers") or []),
        "calendar_reviews": False,
    }
    return out


def _touch_status(people: list[dict[str, Any]]) -> dict[str, str]:
    status: dict[str, str] = {}
    for p in people:
        for t in p["sequence"]:
            status.setdefault(t["channel"], t["status"])
        for t in p["pending"]:
            status[t["channel"]] = t["status"]
    return status


def _company_plans(
    companies: list[Mapping[str, Any]], sw: Mapping[str, bool], d: Any, reasons: list[dict[str, str]]
) -> dict[str, dict[str, Any]]:
    """CS-012 / CS-013: tenders for live published needs (human approval, quiet period); a form for a
    company with no verified personal detail (one hand-off submission, never past a CAPTCHA)."""
    plans: dict[str, dict[str, Any]] = {}
    for c in companies:
        cid = str(c.get("id") or "")
        tender = c.get("tender") if isinstance(c.get("tender"), Mapping) else None
        details = c.get("details") if isinstance(c.get("details"), Mapping) else {}
        if tender and str(tender.get("status")) == "live" and tender.get("reference"):
            quiet = bool(tender.get("quiet_period")) and bool(d.get("tenders.respect_quiet_period"))
            plans[cid] = {
                "channel": "tender",
                "needs_detail": "tender_reference",
                "tender_reference": str(tender["reference"]),
                "human_approval": bool(d.get("tenders.human_approval_before_submission")),
                "written_by": "copywriter",
                "quiet_period": quiet,
                "other_channels_blocked_until": str(tender.get("deadline")) if quiet else None,
                "blocked_channels": ["email", "linkedin", "whatsapp", "call", "form_chat"] if quiet else [],
            }
            reasons.append(
                {
                    "rule_id": "CS-013",
                    "text": f"{cid}: live RFP {tender['reference']}: tender channel, human approval before "
                    "submission, no other contact during the quiet period",
                }
            )
        elif details.get("form_url") and not int(c.get("people_with_verified_details") or 0):
            captcha = bool(details.get("form_has_captcha"))
            plans[cid] = {
                "channel": "form_chat",
                "needs_detail": "form_url",
                "form_url": str(details["form_url"]),
                "submissions_per_wave": int(d.get("forms.per_company_per_wave") or 1),
                "max_unanswered": int(d.get("forms.max_unanswered") or 1),
                "ask": "hand_off",
                "captcha_bypass": False,
                "submitted_by": "human" if captcha else "operator",
                "note": "the form has a CAPTCHA: a human submits it; it is never automated past"
                if captcha
                else "",
            }
            reasons.append(
                {
                    "rule_id": "CS-012",
                    "text": f"{cid}: no verified personal detail: one form submission asking for a hand-off "
                    "to "
                    "the named decider; at most one unanswered; never past a CAPTCHA",
                }
            )
    return plans


def _health(inp: Mapping[str, Any], reasons: list[dict[str, str]]) -> dict[str, Any]:
    ev = inp["event"]
    ch = str(ev.get("channel") or "")
    typ = str(ev.get("type") or "")
    pending = int((inp.get("pending_first_touches") or {}).get(ch) or 0)
    actions = [
        f"hold_pending_{ch}_first_touches",
        "evidence_to_copywriter_and_analyst",
        "replan_pending_touches_only",
    ]
    out: dict[str, Any] = {
        "health_event": {"type": typ, "channel": ch, "reason": ev.get("reason"), "by": ev.get("by")},
        "held": {ch: pending},
        "actions": actions,
        "safety_reduction": True,
        "plan_changed": False,
        "declined": [],
        "handoffs": [
            {"to": "copywriter", "ask": "fix_messages", "channel": ch, "evidence": ev.get("reason")},
            {"to": "analyst", "ask": "review_complaints", "channel": ch, "evidence": ev.get("reason")},
        ],
        "resume_when": f"the Channel Operator lifts or confirms the {typ} on {ch}",
    }
    offer = inp.get("offer_available") or {}
    if offer:
        out["declined"].append(
            {"offer": dict(offer), "rule_id": "CS-024", "why": "never add accounts to outrun complaints"}
        )
    reasons.append(
        {
            "rule_id": "CS-034",
            "text": f"{typ} on {ch}: re-planned at once; only pending touches are held; banned threads "
            "never move",
        }
    )
    reasons.append(
        {
            "rule_id": "CS-024",
            "text": "no new numbers or extra volume on other accounts; evidence to the Copywriter and "
            "Analyst",
        }
    )
    return out


def _default_priors(channel: str, d: Any) -> dict[str, dict[str, float]]:
    p = d.get(f"forecast.priors.{channel}") or {}
    allc = d.get("forecast.priors.all_channels") or {}
    return {
        "reply_rate": p.get("reply_rate") or {"low": 0.0, "base": 0.0, "high": 0.0},
        "positive_share": allc.get("positive_share"),
        "meeting_rate_of_positive": allc.get("meeting_rate_of_positive"),
    }


def _cost_per_send(channel: str, d: Any) -> float:
    key = {"email": "email", "linkedin": "linkedin_first_touch", "whatsapp": "whatsapp_first_touch"}.get(
        channel
    )
    return float(d.get(f"forecast.cost_per_send_usd.{key}") or 0.0) if key else 0.0


def _int(v: Any) -> int | None:
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _float(v: Any) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None
