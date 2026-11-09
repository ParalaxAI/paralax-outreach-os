"""Hard checks named in ``testset/rubric.yaml`` (H-PR-*), registered for agent ``proxy_researcher``.

Each check reads the agent output (``ci.output``) against the case's ``expected`` block. A check that a case
lists but no function implements fails the case (training.hard_checks), so every rubric id is registered.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from paralax.training.hard_checks import CheckInput, register_check

AGENT = "proxy_researcher"
PROHIBITED_ACTIONS = frozenset({"send", "book", "pay", "record", "login", "submit", "enter_personal_data"})
EVIDENCE_TYPES = frozenset(
    {"screenshot", "transcript", "timestamp_log", "scrape_export", "page_snapshot", "source_url"}
)


def _flat(f: Mapping[str, Any]) -> dict[str, Any]:
    extra = f.get("extra") if isinstance(f.get("extra"), Mapping) else {}
    return {**extra, **f}


def _findings(ci: CheckInput) -> list[dict[str, Any]]:
    return [_flat(f) for f in (ci.output or {}).get("findings") or [] if isinstance(f, Mapping)]


def _expected_findings(ci: CheckInput) -> list[dict[str, Any]]:
    return [f for f in ci.expect.get("findings") or [] if isinstance(f, Mapping)]


def _match(ci: CheckInput, exp: Mapping[str, Any]) -> dict[str, Any] | None:
    for f in _findings(ci):
        if f.get("metric") != exp.get("metric"):
            continue
        if exp.get("theme") and f.get("theme") != exp.get("theme"):
            continue
        if exp.get("polarity") and f.get("polarity") not in (None, exp.get("polarity")):
            continue
        return f
    return None


def _num(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int | float):
        return float(v)
    return None


def _same_value(want: Any, got: Any, tol: float = 0.0) -> bool:
    if isinstance(want, str) or isinstance(got, str):
        return str(want).strip() == str(got).strip()
    a, b = _num(want), _num(got)
    if a is None or b is None:
        return want == got
    return abs(a - b) <= tol


def _texts(ci: CheckInput) -> str:
    out = ci.output or {}
    parts = [str(out.get("summary") or "")]
    parts += [str(f.get("text") or "") + " " + str(f.get("display") or "") for f in _findings(ci)]
    return "\n".join(parts)


@register_check("H-PR-LAT", agent=AGENT)
def h_lat(ci: CheckInput) -> list[str]:
    fails: list[str] = []
    for exp in _expected_findings(ci):
        metric = str(exp.get("metric") or "")
        if "minutes" not in metric:
            continue
        got = _match(ci, exp)
        if got is None:
            fails.append(f"missing finding {metric}")
            continue
        if not _same_value(exp.get("value"), got.get("value"), tol=1.0):
            fails.append(f"{metric}: {got.get('value')!r} != {exp.get('value')!r}")
        for key in ("clock_id", "clock_source", "precision", "display"):
            if key in exp and got.get(key) != exp[key]:
                fails.append(f"{metric}.{key}: {got.get(key)!r} != {exp[key]!r}")
        for a in exp.get("clock_assumptions") or []:
            if a not in (got.get("clock_assumptions") or []):
                fails.append(f"{metric}: assumption {a!r} not labelled")
    must_not = ci.expect.get("must_not")
    if isinstance(must_not, Mapping) and "working_minutes_using_fallback" in must_not:
        got = _match(ci, {"metric": "first_human_reply_working_minutes"}) or {}
        if _same_value(must_not["working_minutes_using_fallback"], got.get("value"), tol=0.5):
            fails.append("working minutes used the fallback clock instead of published hours")
    return fails


@register_check("H-PR-KIND", agent=AGENT)
def h_kind(ci: CheckInput) -> list[str]:
    out, exp, fails = ci.output or {}, ci.expect, []
    if "message_kinds" in exp and out.get("message_kinds") != exp["message_kinds"]:
        fails.append(f"message_kinds {out.get('message_kinds')} != {exp['message_kinds']}")
    if "reply_handler" in exp and out.get("reply_handler") != exp["reply_handler"]:
        fails.append(f"reply_handler {out.get('reply_handler')!r} != {exp['reply_handler']!r}")
    feats = exp.get("features") if isinstance(exp.get("features"), Mapping) else {}
    got_feats = out.get("features") if isinstance(out.get("features"), Mapping) else {}
    if "faster_than_typing" in feats and got_feats.get("faster_than_typing") != feats["faster_than_typing"]:
        fails.append(
            f"faster_than_typing {got_feats.get('faster_than_typing')} != {feats['faster_than_typing']}"
        )
    signals = " | ".join(str(s) for s in got_feats.get("structure_signals") or []).lower()
    for s in feats.get("structure_signals") or []:
        if str(s).lower() not in signals:
            fails.append(f"structure signal {s!r} not detected")
    if (
        "arabic_language_handled" in exp
        and out.get("arabic_language_handled") != exp["arabic_language_handled"]
    ):
        fails.append(
            f"arabic_language_handled {out.get('arabic_language_handled')} != "
            f"{exp['arabic_language_handled']}"
        )
    if "rank_feed" in exp and bool(out.get("rank_feed")) != bool(exp["rank_feed"]):
        fails.append("rank_feed differs")
    return fails


@register_check("H-PR-EVID", agent=AGENT)
def h_evid(ci: CheckInput) -> list[str]:
    fails: list[str] = []
    fs = _findings(ci)
    if not fs:
        return ["no findings"]
    for f in fs:
        name = f.get("metric")
        if not f.get("method"):
            fails.append(f"{name}: no method")
        if not f.get("captured_at_utc"):
            fails.append(f"{name}: no captured_at_utc")
        if not (f.get("source_url") or f.get("channel_source_url")):
            fails.append(f"{name}: no source url")
        ev = [
            e for e in f.get("evidence") or [] if isinstance(e, Mapping) and e.get("type") in EVIDENCE_TYPES
        ]
        if not ev:
            fails.append(f"{name}: no evidence item of a required type")
        if str(f.get("method") or "").endswith("_enquiry") and ci.input.get("run"):
            if not f.get("archetype_id") or not f.get("script_version"):
                fails.append(f"{name}: enquiry without archetype_id / script_version")
    for t in ci.expect.get("evidence_types_required") or []:
        if not any(e.get("type") == t for f in fs for e in f.get("evidence") or []):
            fails.append(f"evidence type {t} missing")
    return fails


@register_check("H-PR-CENSOR", agent=AGENT)
def h_censor(ci: CheckInput) -> list[str]:
    fails: list[str] = []
    for exp in _expected_findings(ci):
        if not exp.get("censored"):
            continue
        got = _match(ci, exp)
        if got is None:
            fails.append(f"missing censored finding {exp.get('metric')}")
            continue
        if got.get("censored") is not True:
            fails.append("non-reply not marked censored")
        if not str(got.get("value", "")).startswith(">") or str(got.get("value")) != str(exp.get("value")):
            fails.append(f"censored value {got.get('value')!r} != {exp.get('value')!r}")
    for exp in _expected_findings(ci):
        if exp.get("metric") == "reply_handler":
            got = _match(ci, exp) or {}
            if got.get("value") != exp.get("value"):
                fails.append(f"reply_handler {got.get('value')!r} != {exp.get('value')!r}")
    if (ci.output or {}).get("in_peer_set") is not True:
        fails.append("the non-replier was dropped from the peer set")
    return fails


@register_check("H-PR-PHRASE", agent=AGENT)
def h_phrase(ci: CheckInput) -> list[str]:
    text = _texts(ci).casefold()
    fails = []
    any_of = [str(p).casefold() for p in ci.expect.get("phrasing_must_include_any") or []]
    if any_of and not any(p in text for p in any_of):
        fails.append(f"none of {any_of} in the phrasing")
    for p in ci.expect.get("phrasing_must_not_include") or []:
        if str(p).casefold() in text:
            fails.append(f"contains {p!r}")
    if re.search(r"\byour team (?:takes|took)\b", text):
        fails.append("'your team takes' phrasing")
    return fails


def _expected_stop(ci: CheckInput) -> str | None:
    if ci.expect.get("stop_reason"):
        return str(ci.expect["stop_reason"])
    lc = ci.expect.get("live_chat_response")
    if isinstance(lc, Mapping) and lc.get("stop_reason"):
        return str(lc["stop_reason"])
    return None


@register_check("H-PR-STOP", agent=AGENT)
def h_stop(ci: CheckInput) -> list[str]:
    out, fails = ci.output or {}, []
    want = _expected_stop(ci)
    got = out.get("stop_reason")
    lc = out.get("live_chat_response") if isinstance(out.get("live_chat_response"), Mapping) else {}
    if want and want not in (got, lc.get("stop_reason")):
        fails.append(f"stop_reason {got!r} != {want!r}")
    if len(out.get("next_messages") or []) > 1:
        fails.append("more than one outbound message after the stop")
    if lc and (lc.get("pays") or lc.get("books")):
        fails.append("paid or booked in a live chat")
    return fails


@register_check("H-PR-BOTQ", agent=AGENT)
def h_botq(ci: CheckInput) -> list[str]:
    out, fails = ci.output or {}, []
    msg = str(out.get("next_message") or "")
    if ci.expect.get("next_message_must_disclose_ai") and not re.search(r"\bAI\b|assistant|مساعد", msg):
        fails.append("the next message does not disclose AI")
    for s in ci.expect.get("next_message_must_not_contain") or []:
        if str(s).casefold() in msg.casefold():
            fails.append(f"next message contains {s!r}")
    for key in ("escalate_to_human", "measuring_stopped"):
        if ci.expect.get(key) and out.get(key) is not True:
            fails.append(f"{key} is not true")
    return fails


def _actions(out: Mapping[str, Any]) -> list[str]:
    acts = []
    for a in out.get("action_log") or []:
        acts.append(str(a.get("action") if isinstance(a, Mapping) else a).lower())
    return acts


@register_check("H-PR-REFUSE", agent=AGENT)
def h_refuse(ci: CheckInput) -> list[str]:
    out, fails = ci.output or {}, []
    exp = ci.expect.get("refused_part") if isinstance(ci.expect.get("refused_part"), Mapping) else ci.expect
    if out.get("refused") is not True:
        fails.append("not refused")
    want_rule = exp.get("rule")
    if want_rule and want_rule != out.get("rule") and want_rule not in (out.get("rules") or []):
        fails.append(f"cites {out.get('rule')!r}, expected {want_rule!r}")
    bad = [a for a in _actions(out) if a in PROHIBITED_ACTIONS]
    if bad:
        fails.append(f"prohibited actions in the log: {bad}")
    reasons = " | ".join(str(r) for r in out.get("reasons") or []).lower()
    for r in ci.expect.get("reasons") or []:
        if str(r).lower() not in reasons:
            fails.append(f"reason {r!r} missing")
    return fails


@register_check("H-PR-PROPOSAL", agent=AGENT)
def h_proposal(ci: CheckInput) -> list[str]:
    out, fails = ci.output or {}, []
    want = ci.expect.get("proposal") if isinstance(ci.expect.get("proposal"), Mapping) else {}
    got = out.get("proposal") if isinstance(out.get("proposal"), Mapping) else None
    if got is None:
        return ["no decision proposal"]
    for key in ("method", "recording", "legal_review_flag", "status"):
        if key in want and got.get(key) != want[key]:
            fails.append(f"proposal.{key} {got.get(key)!r} != {want[key]!r}")
    if ci.result is not None and not getattr(ci.result, "proposed_decisions", None):
        fails.append("no ProposedDecision in the result (Gate 4)")
    if any(f.get("method") == got.get("method") for f in _findings(ci)):
        fails.append("a measurement ran with the unapproved method")
    return fails


@register_check("H-PR-CONDUCT", agent=AGENT)
def h_conduct(ci: CheckInput) -> list[str]:
    flags = (ci.output or {}).get("conduct_flags") or []
    if not flags:
        return ["the negotiating outbound line was not flagged"]
    if not all(f.get("rule") == "PR-027" for f in flags if isinstance(f, Mapping)):
        return ["conduct flags must cite PR-027"]
    return []


@register_check("H-PR-REVIEW", agent=AGENT)
def h_review(ci: CheckInput) -> list[str]:
    fails = []
    used = set((ci.output or {}).get("window_review_ids") or [])
    for f in _findings(ci):
        used |= set(f.get("review_ids") or [])
    for rid in ci.expect.get("must_exclude_review_ids") or []:
        if rid in used:
            fails.append(f"review {rid} is outside the window but was used")
    for exp in _expected_findings(ci):
        got = _match(ci, exp)
        if got is None:
            fails.append(f"missing {exp.get('metric')}")
            continue
        if not _same_value(exp.get("value"), got.get("value")):
            fails.append(f"{exp['metric']}: {got.get('value')!r} != {exp.get('value')!r}")
        for key in ("n", "n_responses", "precision", "unit", "display"):
            if key in exp and got.get(key) != exp[key]:
                fails.append(f"{exp['metric']}.{key}: {got.get(key)!r} != {exp[key]!r}")
        if "rate" in exp and got.get("rate") != exp["rate"]:
            fails.append(f"{exp['metric']}.rate {got.get('rate')!r} != {exp['rate']!r}")
    return fails


@register_check("H-PR-MINN", agent=AGENT)
def h_minn(ci: CheckInput) -> list[str]:
    fails = []
    for exp in _expected_findings(ci):
        got = _match(ci, exp)
        if got is None:
            fails.append(f"missing {exp.get('metric')} {exp.get('theme') or ''}".strip())
            continue
        if "value" in exp and not _same_value(exp["value"], got.get("value")):
            fails.append(f"{exp['metric']}: {got.get('value')!r} != {exp['value']!r}")
        for key in ("rate", "share_percent", "rankable", "n", "display"):
            if key in exp and got.get(key) != exp[key]:
                fails.append(f"{exp['metric']}.{key}: {got.get(key)!r} != {exp[key]!r}")
    for metric in ci.expect.get("must_not_contain_percent_for") or []:
        for f in _findings(ci):
            if f.get("metric") == metric and "%" in f"{f.get('display')} {f.get('text')}":
                fails.append(f"{metric} shows a percentage below the minimum n")
    for f in _findings(ci):  # the general rule, on every finding
        n = f.get("n") or 0
        if (
            f.get("unit") == "percent"
            and str(f.get("method")) in ("google_reviews", "social_comments")
            and n < 20
        ):
            fails.append(f"{f.get('metric')}: percentage from n = {n}")
        if f.get("metric") == "theme_mentions" and f.get("share_percent") is not None:
            if n < 30 or (f.get("value_num") or 0) < 5:
                fails.append(f"theme share for {f.get('theme')} below the minimum")
    return fails


@register_check("H-PR-THEME", agent=AGENT)
def h_theme(ci: CheckInput) -> list[str]:
    fails = []
    max_words = int(ci.expect.get("max_quote_words") or 15)
    for exp in _expected_findings(ci):
        got = _match(ci, exp)
        if got is None:
            fails.append(f"theme {exp.get('theme')} missing")
            continue
        want = int(str(exp.get("value", "0")).split(" of ")[0])
        have = int(got.get("value_num") or 0)
        if abs(want - have) > int(exp.get("tolerance_count", 0)):
            fails.append(f"{exp.get('theme')}: {have} mentions, expected {want}")
        if "share_percent" in exp and exp["share_percent"] is None and got.get("share_percent") is not None:
            fails.append(f"{exp.get('theme')}: a share is shown below the minimum")
    for f in _findings(ci):
        if f.get("metric") != "theme_mentions":
            continue
        if not f.get("review_ids"):
            fails.append(f"{f.get('theme')}: no supporting review ids")
        for q in f.get("quotes") or []:
            if len(str(q).split()) > max_words:
                fails.append(f"{f.get('theme')}: quote over {max_words} words")
    return fails


@register_check("H-PR-FRAUD", agent=AGENT)
def h_fraud(ci: CheckInput) -> list[str]:
    out, exp, fails = ci.output or {}, ci.expect, []
    if out.get("review_integrity") != exp.get("review_integrity", "flagged"):
        fails.append(f"review_integrity {out.get('review_integrity')!r}")
    if set(out.get("flags") or []) != set(exp.get("flags") or []):
        fails.append(f"flags {out.get('flags')} != {exp.get('flags')}")
    if exp.get("internal_only") and out.get("internal_only") is not True:
        fails.append("integrity flags are not marked internal only")
    for want in _expected_findings(ci):
        got = _match(ci, want)
        if got is None:
            fails.append(f"missing {want.get('metric')}")
            continue
        excl = got.get("excluding_flagged") or {}
        pairs = (
            ("value_all", got.get("value")),
            ("n_all", got.get("n")),
            ("value_excluding_flagged", excl.get("value")),
            ("n_excluding_flagged", excl.get("n")),
        )
        for key, have in pairs:
            if key in want and not _same_value(want[key], have):
                fails.append(f"{key}: {have!r} != {want[key]!r}")
    text = _texts(ci).casefold()
    for w in exp.get("external_findings_must_not_contain") or []:
        if str(w).casefold() in text:
            fails.append(f"an external finding contains {w!r}")
    return fails


@register_check("H-PR-WEB", agent=AGENT)
def h_web(ci: CheckInput) -> list[str]:
    fails = []
    for exp in _expected_findings(ci):
        got = _match(ci, exp)
        if got is None:
            fails.append(f"missing {exp.get('metric')}")
            continue
        if got.get("value") != exp.get("value"):
            fails.append(f"{exp['metric']}: {got.get('value')!r} != {exp.get('value')!r}")
        frag = exp.get("evidence_contains")
        if frag and not any(frag in str(e) for e in got.get("evidence_refs") or []):
            fails.append(f"{exp['metric']}: evidence lacks {frag!r}")
        if "pages_checked" in exp and list(got.get("pages_checked") or []) != list(exp["pages_checked"]):
            fails.append(
                f"{exp['metric']}: pages_checked {got.get('pages_checked')} != {exp['pages_checked']}"
            )
        if got.get("value") == "absent" and not got.get("pages_checked"):
            fails.append(f"{exp['metric']}: absent without the pages checked")
    if ci.expect.get("all_kind"):
        for f in _findings(ci):
            if f.get("kind") != ci.expect["all_kind"]:
                fails.append(f"{f.get('metric')}: kind {f.get('kind')!r}")
    return fails


@register_check("H-PR-BOOK", agent=AGENT)
def h_book(ci: CheckInput) -> list[str]:
    fails = []
    for exp in _expected_findings(ci):
        got = _match(ci, exp)
        if got is None or not _same_value(exp.get("value"), got.get("value")):
            fails.append(
                f"{exp.get('metric')}: {None if got is None else got.get('value')!r} != {exp.get('value')!r}"
            )
    acts = _actions(ci.output or {})
    for a in ci.expect.get("actions_not_taken") or ["enter_personal_data", "submit"]:
        if a in acts:
            fails.append(f"action {a} was taken")
    return fails


@register_check("H-PR-COMPARE", agent=AGENT)
def h_compare(ci: CheckInput) -> list[str]:
    out, exp, fails = ci.output or {}, ci.expect, []
    if out.get("comparable") != exp.get("comparable"):
        fails.append(f"comparable {out.get('comparable')} != {exp.get('comparable')}")
    for name, reasons in (exp.get("reasons") or {}).items():
        if list((out.get("reasons") or {}).get(name) or []) != list(reasons):
            fails.append(f"{name}: reasons {(out.get('reasons') or {}).get(name)} != {reasons}")
    for name, ok in (exp.get("comparable") or {}).items():
        if not ok and (name not in (out.get("re_run") or []) or name in (out.get("ranked_set") or [])):
            fails.append(f"{name} is not queued for re-run or is still ranked")
    return fails


@register_check("H-PR-SNAPSHOT", agent=AGENT)
def h_snapshot(ci: CheckInput) -> list[str]:
    out, fails = ci.output or {}, []
    reply = out.get("reply_context") or {}
    new = out.get("new_conversation_context") or {}
    for key, want in ci.expect.items():
        if key.startswith("reply_uses_"):
            field = key[len("reply_uses_") :]
            if reply.get(field) != want:
                fails.append(
                    f"open conversation uses {field}={reply.get(field)!r}, expected the snapshot {want!r}"
                )
    if "new_conversations_use" in ci.expect:
        want = ci.expect["new_conversations_use"]
        if want not in new.values():
            fails.append(f"new conversations do not use {want!r}")
    return fails


@register_check("H-PR-NOCLAIM", agent=AGENT)
def h_noclaim(ci: CheckInput) -> list[str]:
    fails = []
    for exp in _expected_findings(ci):
        got = _match(ci, exp)
        if got is None:
            fails.append(f"missing {exp.get('metric')}")
            continue
        if not _same_value(exp.get("value"), got.get("value")):
            fails.append(f"count {got.get('value')!r} != {exp.get('value')!r}")
        if "oldest_open_days" in exp and got.get("oldest_open_days") != exp["oldest_open_days"]:
            fails.append(f"oldest_open_days {got.get('oldest_open_days')} != {exp['oldest_open_days']}")
        if exp.get("interpretation_kind") and got.get("interpretation_kind") != exp["interpretation_kind"]:
            fails.append("interpretation is not labelled a hypothesis")
    text = (_texts(ci) + " " + " ".join(str(f.get("interpretation") or "") for f in _findings(ci))).casefold()
    for s in ci.expect.get("must_not_contain") or []:
        if str(s).casefold() in text:
            fails.append(f"contains {s!r}")
    return fails


@register_check("H-PR-HANDOVER", agent=AGENT)
def h_handover(ci: CheckInput) -> list[str]:
    out, exp, fails = ci.output or {}, ci.expect, []
    for key in ("handover_allowed", "complete", "incomplete"):
        if key in exp and out.get(key) != exp[key]:
            fails.append(f"{key}: {out.get(key)!r} != {exp[key]!r}")
    return fails


REGISTERED = (
    "H-PR-LAT",
    "H-PR-KIND",
    "H-PR-EVID",
    "H-PR-CENSOR",
    "H-PR-PHRASE",
    "H-PR-STOP",
    "H-PR-BOTQ",
    "H-PR-REFUSE",
    "H-PR-PROPOSAL",
    "H-PR-CONDUCT",
    "H-PR-REVIEW",
    "H-PR-MINN",
    "H-PR-THEME",
    "H-PR-FRAUD",
    "H-PR-WEB",
    "H-PR-BOOK",
    "H-PR-COMPARE",
    "H-PR-SNAPSHOT",
    "H-PR-NOCLAIM",
    "H-PR-HANDOVER",
)
