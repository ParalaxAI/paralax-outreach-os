"""The test-set shapes (README "Test-case schema") run through the same engine as live jobs.

Recorded sources stand in for what the readers returned: a ``linkedin.com`` URL counts as read through the
budgeted LinkedIn reader (Unipile first) and is skipped when the campaign's ``linkedin_profile_reading``
switch
is off; everything else is a public page. Free-text ``note`` fields are parsed into structured fields
(``rules.parse_note``) the way a live profile read fills them.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from paralax.agents.person_profiler.engine import (
    Campaign,
    Env,
    PersonIn,
    Profiler,
    delete_card,
    judge_request,
    recheck,
)
from paralax.agents.person_profiler.rules import Src, as_date, clip15, has_arabic, linkedin_slug, parse_note


def to_src(x: Mapping[str, Any], *, person_name: str = "") -> Src:
    excerpt = str(x.get("excerpt") or "")
    src = Src(
        id=str(x.get("id") or x.get("sid") or x.get("url") or ""),
        url=(str(x["url"]) if x.get("url") else None),
        type=str(x.get("type") or ""),
        about=str(x.get("about") or "person"),
        kind=str(x.get("kind") or ""),
        date=as_date(x.get("date") or x.get("published_at")),
        language=str(x.get("language") or ("ar" if has_arabic(excerpt) else "")),
        excerpt=clip15(excerpt) if excerpt else "",
        note=str(x.get("note") or ""),
        via=str(x.get("via") or ("unipile" if "linkedin.com/" in str(x.get("url") or "") else "public_web")),
        profile_slug=linkedin_slug(str(x.get("url") or "")),
    )
    return parse_note(src, person_name=person_name)


def _campaign(inp: Mapping[str, Any]) -> Campaign:
    c = dict(inp.get("campaign") or {})
    options = dict(c.get("options") or {})
    sender = inp.get("sender") or {}
    return Campaign(
        country=str(c.get("country") or "AE"),
        industry=str(c.get("industry") or ""),
        problem=str(c.get("problem") or "slow_reply"),
        linkedin_reading=bool(options.get("linkedin_profile_reading", True)),
        sender=str(sender.get("name") or "") if isinstance(sender, Mapping) else str(sender),
        team_confirmation=inp.get("team_confirmation")
        if isinstance(inp.get("team_confirmation"), Mapping)
        else None,
    )


def run_inline(inp: Mapping[str, Any], d: Any, now: datetime, version: dict[str, str]) -> dict[str, Any]:
    today = as_date(inp.get("today")) or now.date()
    env = Env(today=today, now=now, d=d, version=version)
    base: dict[str, Any] = {"mode": "inline", "cards": {}, "actions": []}

    existing = inp.get("existing_card") if isinstance(inp.get("existing_card"), Mapping) else None
    if isinstance(
        inp.get("event"), Mapping
    ):  # a reply on a channel: a deletion request or an objection (PP-008)
        pid = str((existing or {}).get("person_id") or inp.get("person_id") or "")
        out = delete_card(pid, text=str(inp["event"].get("text") or ""), env=env)
        return {**base, **out, "run_log": env.run_log}
    if isinstance(inp.get("request"), Mapping):
        out = judge_request(str(inp["request"].get("text") or ""), env)
        return {**base, **out, "run_log": env.run_log}
    if existing is not None and ("first_touch_due" in inp or "recheck_sources" in inp):
        srcs = [to_src(x) for x in inp.get("recheck_sources") or [] if isinstance(x, Mapping)]
        out = recheck(existing, first_touch_due=as_date(inp.get("first_touch_due")), sources=srcs, env=env)
        cards = {str(existing.get("person_id")): out["card"]} if out.get("card") else {}
        return {**base, **out, "cards": cards, "usable_hook_count": 0, "run_log": env.run_log}

    campaign = _campaign(inp)
    company = dict(inp.get("company") or {})
    raw_people = list(inp.get("people") or ([inp["person"]] if inp.get("person") else []))
    people = [
        PersonIn(
            id=str(p.get("id")),
            name=str(p.get("name") or ""),
            title=str(p.get("title") or ""),
            company=str(p.get("company") or company.get("name") or ""),
            company_id=str(company.get("id") or ""),
            wave=int(p.get("wave") or 1),
            profile_url=str(p.get("profile_url") or ""),
        )
        for p in raw_people
        if isinstance(p, Mapping)
    ]
    names = {p.id: p.name for p in people}
    single = people[0].name if len(people) == 1 else ""
    sources = [
        to_src(x, person_name=names.get(str(x.get("about")), single))
        for x in inp.get("sources") or []
        if isinstance(x, Mapping)
    ]
    prof = Profiler(env)
    for p in people:
        prof.build(p, sources, campaign, searches_with_no_result=inp.get("searches_with_no_result") or [])
    extra = prof.colleagues([p.id for p in people])
    cards = prof.cards
    decisions = [c["decision"] for c in cards.values()]
    out = {
        **base,
        "decision": "escalate" if "escalate" in decisions else "card",
        "escalate_reason": next(
            (c.get("escalate_reason") for c in cards.values() if c.get("escalate_reason")), None
        ),
        "cards": cards,
        "run_log": env.run_log,
        **extra,
    }
    if len(cards) == 1:
        out["card"] = next(iter(cards.values()))
    return out
