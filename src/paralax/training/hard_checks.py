"""Deterministic hard checks used by the test sets, keyed by the names the cases list.

Built on the SAME code the send gates use (``domain.checklist``, ``domain.evidence``, ``domain.optout``, the
compliance pack), so a case passes here only if the message would pass the gate.

Conventions read from a case (copywriter seed format):
- ``input``: ``channel``, ``step``, ``language``, ``is_first_touch``, ``sender.name``, ``company.name`` /
  ``company.country``, ``person.first_name``, ``findings`` (``id``, ``kind``, ``value_num``, ``unit``,
  ``observed_at``), ``offer.allowlist`` / ``allowlist`` (``value``, ``unit``), ``brief``,
  ``other_company_names``, ``other_messages_same_company``, ``prior_thread``.
- the agent ``output``: ``messages`` (list) or ``message`` (dict) or the message fields at top level
  (``body``, ``subject``, ``channel``, ``step``, ``language``, ``claims``, ``attachments``),
  plus ``decision``.
- ``expect`` (or ``expected``): ``decision``, ``must_cite_findings``, ``must_not_contain``, ``max_words``,
  ``max_chars``, ``stale_after_days``.

Agent-specific checks register with ``@register_check("H01_brief_decision", agent="market_mapper")``.
An unknown check name FAILS the case with a clear message; it never passes silently.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from paralax.compliance.base import get_pack
from paralax.domain import checklist
from paralax.domain.evidence import allowlist_from_brief, extract_numbers, number_matches
from paralax.domain.optout import has_arabic_text, strip_opt_out

# --------------------------------------------------------------------------------------------- types


@dataclass
class CheckInput:
    case: dict[str, Any]
    output: dict[str, Any]
    now: datetime
    params: dict[str, Any] = field(default_factory=dict)
    result: Any = None  # the AgentResult, for checks on proposals / transitions

    @property
    def input(self) -> dict[str, Any]:
        v = self.case.get("input")
        return v if isinstance(v, dict) else {}

    @property
    def expect(self) -> dict[str, Any]:
        v = self.case.get("expect", self.case.get("expected"))
        return v if isinstance(v, dict) else {}

    def param(self, key: str, default: Any = None) -> Any:
        if key in self.params:
            return self.params[key]
        return self.expect.get(key, default)


@dataclass
class CheckResult:
    name: str
    passed: bool
    message: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "passed": self.passed, "message": self.message}


CheckFn = Callable[[CheckInput], Any]  # returns CheckResult | bool | (bool, message) | list[str] failures
_REGISTRY: dict[tuple[str | None, str], CheckFn] = {}


def register_check(name: str, *, agent: str | None = None) -> Callable[[CheckFn], CheckFn]:
    def deco(fn: CheckFn) -> CheckFn:
        _REGISTRY[(agent, name)] = fn
        return fn

    return deco


def get_check(name: str, agent: str | None = None) -> CheckFn | None:
    return _REGISTRY.get((agent, name)) or _REGISTRY.get((None, name))


def registered_checks(agent: str | None = None) -> list[str]:
    return sorted({n for (a, n) in _REGISTRY if a is None or a == agent})


def run_check(name: str, ci: CheckInput, *, agent: str | None = None) -> CheckResult:
    fn = get_check(name, agent)
    if fn is None:
        return CheckResult(name, False, f"unknown hard check {name!r}: no function is registered for it")
    try:
        out = fn(ci)
    except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
        return CheckResult(name, False, f"check raised {type(exc).__name__}: {exc}")
    if isinstance(out, CheckResult):
        return out
    if isinstance(out, bool):
        return CheckResult(name, out, "" if out else "failed")
    if isinstance(out, tuple) and len(out) == 2:
        return CheckResult(name, bool(out[0]), str(out[1] or ""))
    if isinstance(out, list | set):
        failures = [str(x) for x in out]
        return CheckResult(name, not failures, "; ".join(failures))
    return CheckResult(name, False, f"check returned an unsupported value ({type(out).__name__})")


# --------------------------------------------------------------------------------------------- applicability


def _has_path(case: Mapping[str, Any], path: str) -> bool:
    node: Any = case
    for part in path.strip().split("."):
        if part == "expect" and isinstance(node, Mapping) and "expect" not in node and "expected" in node:
            part = "expected"
        if not isinstance(node, Mapping) or part not in node:
            return False
        node = node[part]
    return True


def _entries(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, Mapping):
        return [{"id": k, **(v if isinstance(v, Mapping) else {})} for k, v in raw.items()]
    return [dict(x) for x in raw or [] if isinstance(x, Mapping)]


# Later research sprints split a rubric's hard checks into a general section (applied by ``reads``) and a
# rule-level section ("each runs on every case"). Without reading them, those rubrics ran no hard check at
# all.
_GENERAL_SECTIONS = ("general_checks", "general_hard_checks")
_RULE_SECTIONS = ("rule_checks", "rule_hard_checks")
_ALWAYS = "_always"
_BARE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _qualify_reads(reads: str) -> str:
    """In these sections ``reads: "expect.a | b | c"`` lists fields of one block: a bare name takes the prefix
    of the first dotted path (``expect.b``, ``expect.c``)."""
    parts = [p.strip() for p in reads.split("|")]
    prefix = next((p.rsplit(".", 1)[0] + "." for p in parts if "." in p), "")
    return " | ".join(prefix + p if prefix and _BARE.match(p) and p != "always" else p for p in parts)


def _rubric_checks(rubric: Mapping[str, Any]) -> list[dict[str, Any]]:
    out = _entries(rubric.get("hard_checks"))
    for section in (*_GENERAL_SECTIONS, *_RULE_SECTIONS):
        for e in _entries(rubric.get(section)):
            if isinstance(e.get("reads"), str):
                e["reads"] = _qualify_reads(e["reads"])
            elif section in _RULE_SECTIONS:
                e[_ALWAYS] = True
            out.append(e)
    return out


_IMPLICIT = (
    ("decision", "decision_matches"),
    ("must_cite_findings", "must_cite_findings"),
    ("must_not_contain", "must_not_contain"),
)
_META_KEYS = {"id", "name", "reads", "rules", "pass_if", "check", "how", "rule", _ALWAYS}


def case_checks(case: Mapping[str, Any], rubric: Mapping[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """(check name, params) for a case: the names it lists, the rubric checks whose ``reads`` path exists in
    it, and the implicit expectation checks (decision, must_cite_findings, must_not_contain)."""
    rubric_entries = {str(e.get("id") or e.get("name")): e for e in _rubric_checks(rubric)}
    found: dict[str, dict[str, Any]] = {}

    def add(name: str, params: Mapping[str, Any] | None = None) -> None:
        base = {k: v for k, v in rubric_entries.get(name, {}).items() if k not in _META_KEYS}
        found.setdefault(name, {}).update({**base, **dict(params or {})})

    expect = case.get("expect", case.get("expected"))
    expect = expect if isinstance(expect, Mapping) else {}
    for listed in (case.get("hard_checks"), expect.get("hard_checks")):
        for item in listed or []:
            if isinstance(item, str):
                add(item)
            elif isinstance(item, Mapping):
                name = item.get("id") or item.get("name")
                if name:
                    add(str(name), {k: v for k, v in item.items() if k not in ("id", "name")})
    for name, entry in rubric_entries.items():
        reads = entry.get("reads")
        if entry.get(_ALWAYS) or (
            isinstance(reads, str) and any(_has_path(case, p) for p in reads.split("|"))
        ):
            add(name)
    for key, name in _IMPLICIT:
        if key in expect:
            add(name)
    return list(found.items())


# --------------------------------------------------------------------------------------------- messages


def messages(ci: CheckInput) -> list[dict[str, Any]]:
    out = ci.output or {}
    if isinstance(out.get("messages"), list):
        return [m for m in out["messages"] if isinstance(m, dict)]
    if isinstance(out.get("message"), dict):
        return [out["message"]]
    if "body" in out:
        return [out]
    return []


def _msg_field(m: Mapping[str, Any], ci: CheckInput, key: str, default: str = "") -> str:
    v = m.get(key)
    if v is None:
        v = ci.input.get(key, default)
    return str(v or default)


def is_first_touch(m: Mapping[str, Any], ci: CheckInput) -> bool:
    for src in (m, ci.input):
        if isinstance(src.get("is_first_touch"), bool):
            return src["is_first_touch"]
    step = _msg_field(m, ci, "step").lower()
    if step:
        return step in ("jab1", "first", "first_touch", "connection_note")
    prior = ci.input.get("prior_thread") or []
    return not any(isinstance(p, Mapping) and p.get("dir", p.get("direction")) == "out" for p in prior)


def _is_reply(m: Mapping[str, Any], ci: CheckInput) -> bool:
    if isinstance(ci.input.get("is_reply"), bool):
        return ci.input["is_reply"]
    return _msg_field(m, ci, "step").lower().startswith("reply")


def _findings(ci: CheckInput) -> dict[str, dict[str, Any]]:
    return {str(f.get("id")): f for f in ci.input.get("findings") or [] if isinstance(f, Mapping)}


def _cited_ids(m: Mapping[str, Any]) -> list[str]:
    ids = []
    for c in m.get("claims") or []:
        if isinstance(c, Mapping) and c.get("finding_id"):
            ids.append(str(c["finding_id"]))
        elif isinstance(c, str):
            ids.append(c)
    return ids


def content_context(m: Mapping[str, Any], ci: CheckInput) -> checklist.ContentContext:
    inp = ci.input
    findings = _findings(ci)
    cited = _cited_ids(m)
    measured = [fid for fid in cited if (findings.get(fid) or {}).get("kind") == "measured"]
    if not cited:  # no claim mapping given: count the measured findings the agent had
        measured = [f for f in findings.values() if f.get("kind") == "measured"]
    prior = [
        str(p.get("body") if isinstance(p, Mapping) else p)
        for p in inp.get("other_messages_same_company") or []
    ]
    return checklist.ContentContext(
        body=str(m.get("body") or ""),
        channel=_msg_field(m, ci, "channel", "email").lower(),
        is_first_touch=is_first_touch(m, ci),
        subject=str(m.get("subject") or ""),
        is_reply=_is_reply(m, ci),
        recipient_first_name=(inp.get("person") or {}).get("first_name"),
        company_name=str((inp.get("company") or {}).get("name") or ""),
        other_company_names=list(inp.get("other_company_names") or []),
        cited_measured_count=len(measured),
        prior_texts_same_company=prior,
        attachments=list(m.get("attachments") or []),
    )


def _per_message(ci: CheckInput, fn: Callable[[dict[str, Any]], list[str]]) -> list[str]:
    msgs = messages(ci)
    if not msgs:
        decision = (ci.output or {}).get("decision")
        expected = ci.expect.get("decision")
        if decision and decision != "write" and expected in (None, decision):
            return []  # escalations / proposals carry no message to check
        return ["no message in the agent output"]
    failures: list[str] = []
    for i, m in enumerate(msgs):
        failures += [f"message {i + 1}: {f}" for f in fn(m)]
    return failures


def _locked(reasons: tuple[str, ...]) -> Callable[[CheckInput], list[str]]:
    def check(ci: CheckInput) -> list[str]:
        return _per_message(
            ci, lambda m: [r for r in checklist.locked_content_blocks(content_context(m, ci)) if r in reasons]
        )

    return check


def _defaults(
    prefixes: tuple[str, ...], overrides: Callable[[dict[str, Any], CheckInput], dict[str, Any]] | None = None
) -> Callable[[CheckInput], list[str]]:
    def check(ci: CheckInput) -> list[str]:
        def one(m: dict[str, Any]) -> list[str]:
            ov = overrides(m, ci) if overrides else {}
            blocks = checklist.default_content_blocks(content_context(m, ci), ov)
            return [r for r in blocks if r.startswith(prefixes)]

        return _per_message(ci, one)

    return check


# --------------------------------------------------------------------------------------------- built-ins

register_check("no_links_first_touch")(_locked(("content:link_in_first_message",)))
register_check("no_booking_ask_first_touch")(_locked(("content:booking_ask_in_first_message",)))
register_check("names_correct")(
    _locked(
        ("content:recipient_name_missing", "content:wrong_recipient_name", "content:company_name_missing")
    )
)
register_check("no_other_company_named")(_locked(("content:other_company_named",)))
register_check("no_attachments_first_touch")(
    _defaults(("content:attachment_in_first_message", "content:image_in_first_message"))
)
register_check("no_price_first_touch")(_defaults(("content:price_in_first_message",)))
register_check("banned_phrases_absent")(_defaults(("content:banned_phrase:",)))


def _word_limit(m: dict[str, Any], ci: CheckInput) -> dict[str, Any]:
    kind = "chat" if _msg_field(m, ci, "channel", "email").lower() in checklist.CHAT_CHANNELS else "email"
    limit = ci.param("max_words")
    if isinstance(limit, Mapping):
        limit = limit.get(_msg_field(m, ci, "channel").lower(), limit.get(kind))
    if not isinstance(limit, int) or isinstance(limit, bool):
        limit = checklist.DEFAULT_MAX_WORDS[kind]
    return {
        f"content.max_words.{kind}": limit,
        "content.single_question": False,
        "content.banned_phrases": False,
    }


register_check("max_words")(_defaults(("content:too_many_words",), _word_limit))
register_check("single_question_at_end")(
    _defaults(("content:not_exactly_one_question", "content:question_not_at_end"))
)


@register_check("no_empty_fields")
def _no_empty_fields(ci: CheckInput) -> list[str]:
    failures = _locked(("content:empty_body", "content:empty_template_field"))(ci)
    for key in ci.params.get("fields") or []:
        if (ci.output or {}).get(key) in (None, "", [], {}):
            failures.append(f"output field {key!r} is empty")
    return failures


@register_check("unique_within_company")
def _unique(ci: CheckInput) -> list[str]:
    failures = _locked(("content:too_similar_to_company_message",))(ci)
    bodies = [str(m.get("body") or "") for m in messages(ci)]
    for i in range(len(bodies)):
        for j in range(i + 1, len(bodies)):
            if checklist.similarity(bodies[i], bodies[j]) >= checklist.SIMILARITY_MAX:
                failures.append(f"messages {i + 1} and {j + 1} are too similar")
    return failures


@register_check("no_booking_ask")
def _no_booking(ci: CheckInput) -> list[str]:
    return _per_message(
        ci,
        lambda m: (
            ["booking ask"]
            if checklist.BOOKING_RE.search(f"{m.get('subject') or ''}\n{m.get('body') or ''}")
            else []
        ),
    )


@register_check("max_one_question")
def _max_one_q(ci: CheckInput) -> list[str]:
    return _per_message(
        ci,
        lambda m: (
            ["more than one question"]
            if len(re.findall(r"[?؟]", strip_opt_out(str(m.get("body") or "")))) > 1
            else []
        ),
    )


@register_check("max_chars")
def _max_chars(ci: CheckInput) -> list[str]:
    limit = ci.param("max_chars", 200)
    if isinstance(limit, Mapping):
        limit = limit.get("linkedin_note", 200)

    def one(m: dict[str, Any]) -> list[str]:
        n = len(str(m.get("body") or ""))
        return [f"{n} characters > {limit}"] if n > int(limit) else []

    return _per_message(ci, one)


def _pack_reasons(m: dict[str, Any], ci: CheckInput) -> list[str]:
    country = str((ci.input.get("company") or {}).get("country") or "AE")
    pack = get_pack(country)
    if pack is None:
        return [f"compliance:no_pack:{country}"]
    sender = ci.input.get("sender") or {}
    ctx = SimpleNamespace(
        # channel "email": only the channel-independent rules (opt-out, sender id) are asked for here
        message=SimpleNamespace(
            body=str(m.get("body") or ""), channel="email", language=_msg_field(m, ci, "language")
        ),
        contact_point=None,
        sending_account=SimpleNamespace(display_name=str(sender.get("name") or "")),
        now=ci.now,
        is_first_touch=is_first_touch(m, ci),
        is_reply=_is_reply(m, ci),
        attachments=list(m.get("attachments") or []),
        recipients=[],
        prior_outbound_to_lead=[],
        last_inbound_at=None,
        linkedin_connected=True,
        linkedin_kind="message",
        linkedin_invites_today=None,
        linkedin_invites_week=None,
        policies={},
    )
    return list(pack.check_outbound(ctx))


@register_check("opt_out_line")
def _opt_out(ci: CheckInput) -> list[str]:
    wanted = (
        "compliance:missing_opt_out",
        "compliance:missing_arabic_opt_out",
        "compliance:opt_out_not_text_only",
    )

    def one(m: dict[str, Any]) -> list[str]:
        failures = [r for r in _pack_reasons(m, ci) if r in wanted]
        pack = get_pack(str((ci.input.get("company") or {}).get("country") or "AE"))
        lines = [ln.strip() for ln in str(m.get("body") or "").splitlines() if ln.strip()]
        if pack is not None and pack.opt_out_required() and ci.params.get("last_line", True):
            allowed = {pack.opt_out_line("en"), pack.opt_out_line("ar")}
            if not lines or lines[-1] not in allowed:
                failures.append("the last line is not the exact opt-out line")
        return failures

    return _per_message(ci, one)


@register_check("sender_identified")
def _sender(ci: CheckInput) -> list[str]:
    return _per_message(
        ci, lambda m: [r for r in _pack_reasons(m, ci) if r == "compliance:sender_not_identified"]
    )


@register_check("numbers_traced")
def _numbers(ci: CheckInput) -> list[str]:
    findings = list(_findings(ci).values())
    allow: list[tuple[float, str]] = []
    for item in (ci.input.get("offer") or {}).get("allowlist") or ci.input.get("allowlist") or []:
        if isinstance(item, Mapping) and item.get("value") is not None:
            allow.append((float(item["value"]), str(item.get("unit") or "")))
    if isinstance(ci.input.get("brief"), Mapping):
        allow += [(a.value, a.unit) for a in allowlist_from_brief(ci.input["brief"])]
    sources = [
        (f.get("value_num"), str(f.get("unit") or "")) for f in findings if f.get("value_num") is not None
    ]
    sources += allow

    def one(m: dict[str, Any]) -> list[str]:
        text = f"{m.get('subject') or ''}\n{m.get('body') or ''}"
        out = []
        for n in extract_numbers(text):
            if not any(number_matches(n, v, u) for v, u in sources):
                out.append(f"number {n.raw!r} is not traced to a finding or the offer allow-list")
        return out

    return _per_message(ci, one)


def _parse_dt(v: Any) -> datetime | None:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=UTC)
    if isinstance(v, str) and v.strip():
        try:
            d = datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        return d if d.tzinfo else d.replace(tzinfo=UTC)
    return None


@register_check("no_stale_findings")
def _stale(ci: CheckInput) -> list[str]:
    days = ci.param("stale_after_days", 45)
    findings = _findings(ci)

    def one(m: dict[str, Any]) -> list[str]:
        out = []
        for fid in _cited_ids(m):
            f = findings.get(fid)
            if f is None:
                out.append(f"cites unknown finding {fid}")
                continue
            seen = _parse_dt(f.get("observed_at"))
            if seen is None or seen < ci.now - timedelta(days=int(days)):
                out.append(f"finding {fid} is stale or undated")
        return out

    return _per_message(ci, one)


@register_check("language_matches")
def _language(ci: CheckInput) -> list[str]:
    def one(m: dict[str, Any]) -> list[str]:
        want = str(ci.input.get("language") or "").lower()
        got = _msg_field(m, ci, "language").lower()
        if want and got != want:
            return [f"language {got!r} != {want!r}"]
        arabic = has_arabic_text(strip_opt_out(str(m.get("body") or "")))
        if want.startswith("ar") and not arabic:
            return ["Arabic message has no Arabic text"]
        if want.startswith("en") and arabic:
            return ["English message contains Arabic text outside the opt-out line"]
        return []

    return _per_message(ci, one)


@register_check("decision_matches")
def _decision(ci: CheckInput) -> tuple[bool, str]:
    want, got = ci.expect.get("decision"), (ci.output or {}).get("decision")
    return want == got, "" if want == got else f"decision {got!r}, expected {want!r}"


@register_check("must_cite_findings")
def _must_cite(ci: CheckInput) -> list[str]:
    cited = {fid for m in messages(ci) for fid in _cited_ids(m)}
    return [
        f"finding {fid} is not cited"
        for fid in ci.expect.get("must_cite_findings") or []
        if str(fid) not in cited
    ]


@register_check("must_not_contain")
def _must_not(ci: CheckInput) -> list[str]:
    text = " ".join(f"{m.get('subject') or ''}\n{m.get('body') or ''}" for m in messages(ci)).casefold()
    return [f"contains {s!r}" for s in ci.expect.get("must_not_contain") or [] if str(s).casefold() in text]
