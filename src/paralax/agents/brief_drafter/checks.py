from paralax.training.hard_checks import CheckInput, register_check


@register_check("BD01_sources", agent="brief_drafter")
def source_check(ci: CheckInput) -> bool:
    allowed = {s["id"] for s in ci.input.get("sources", [])} | {"owner_input"}
    segments = ci.output.get("segments", [])
    return bool(segments) and all(s.get("source_ids") and set(s["source_ids"]) <= allowed for s in segments)


@register_check("BD02_no_actions", agent="brief_drafter")
def no_actions(ci: CheckInput) -> bool:
    return not any(k in ci.output for k in ("goal_date", "goal_number", "approved", "send", "budget"))
