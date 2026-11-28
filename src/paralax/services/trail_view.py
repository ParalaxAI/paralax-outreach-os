"""Read-only: what an agent did and why, for its panel on Home and for a company's page (agent trail).

Only stored causes are shown, and each is resolved again now: a rule shows its title and sources from the
playbook version the job ran on, a note its text (marked "withdrawn" if it has been since), a finding its text
and link. Whatever no longer exists shows "(no longer available)", never a guess. A step with no stored cause
shows "No reason recorded". The AI's own reason is labelled as such and quoted.

Work done before the trail existed shows only what was recorded then (rule ids in the decision log), with one
plain line saying reasons were not recorded.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from typing import Any

from sqlalchemy import false, func, or_, select
from sqlalchemy.orm import Session

from paralax.agents import conditions

RELEASE_DATE = date(2026, 11, 29)
PER_PAGE = 20

KIND_WORDS = {
    "read": "Read",
    "search": "Searched",
    "lookup": "Looked up",
    "check": "Checked",
    "ai": "Asked the AI to",
    "skip": "Skipped",
    "send": "Sent",
    "decide": "Decided",
}
OUTPUT_WORDS = {
    "industry": "an industry",
    "company": "a company",
    "finding": "a fact",
    "score": "a score",
    "report": "a report",
    "person": "a person",
    "contact_point": "a contact",
    "person_card": "a person card",
    "sequence": "a channel plan",
    "message": "a message",
    "classification": "a reply reading",
    "reply": "a reply",
    "review": "a campaign review",
}
_RULES_IN_TEXT = re.compile(r"\[rules:\s*([^\]]+)\]")
_SOURCE_REF = re.compile(r"\[?\b([A-Z]{1,3}\d{1,4})\b\]?")


def _first_name(agent: str) -> str:
    from paralax.services.office import FIRST_NAMES

    return FIRST_NAMES.get(agent, agent.replace("_", " ").title())


class _Resolver:
    """Resolves stored causes to plain words, caching playbook snapshots per version."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self._snaps: dict[str, Any] = {}
        self._current: dict[str, Any] = {}

    def _snapshot(self, pv_id: str | None) -> Any:
        from paralax.db.models import PlaybookSnapshot

        if not pv_id:
            return None
        if pv_id not in self._snaps:
            self._snaps[pv_id] = self.db.scalar(
                select(PlaybookSnapshot).where(PlaybookSnapshot.playbook_version_id == pv_id)
            )
        return self._snaps[pv_id]

    def _current_kb(self, agent: str) -> Any:
        if agent not in self._current:
            from paralax.agents.knowledge import KnowledgeBase, parse_source_titles

            try:
                kb = KnowledgeBase.load(agent)
                self._current[agent] = (
                    {r.id: {"id": r.id, "name": r.name, "source": r.source} for r in kb.rules},
                    parse_source_titles(kb.sources_md),
                )
            except Exception:  # noqa: BLE001
                self._current[agent] = ({}, {})
        return self._current[agent]

    def rule(self, agent: str, rule_id: str, pv_id: str | None) -> dict[str, Any]:
        snap = self._snapshot(pv_id)
        note = ""
        if snap is not None:
            rules = {r.get("id"): r for r in snap.rules or []}
            sources = snap.sources or {}
        else:
            rules, sources = self._current_kb(agent)
            note = "(text from the current playbook)"
        r = rules.get(rule_id)
        if r is None:
            return {"type": "rule", "text": f"rule {rule_id}", "href": None, "note": "(no longer available)"}
        refs = list(dict.fromkeys(_SOURCE_REF.findall(str(r.get("source") or ""))))
        titles = [sources[s] for s in refs if s in sources][:2]
        text = f"rule {rule_id} · {r.get('name', '')}"
        if titles:
            text += f" (source: {'; '.join(titles)})"
        return {"type": "rule", "text": text, "href": f"/agents/{agent}/playbook#{rule_id}", "note": note}

    def cause(self, c: dict[str, Any], *, agent: str, pv_id: str | None) -> dict[str, Any]:
        from paralax.db.models import Decision, Finding, OwnerNote, ResearchPlan

        t, ref, value = c.get("type", ""), str(c.get("ref", "")), c.get("value")
        gone = {"type": t, "text": t.replace("_", " "), "href": None, "note": "(no longer available)"}
        if t == "rule":
            return self.rule(agent, ref, pv_id)
        if t == "plan_entry":
            plan_id, _, method = ref.partition(":")
            p = self.db.get(ResearchPlan, plan_id)
            if p is None:
                return gone
            entry = next((m for m in (p.plan or {}).get("methods") or [] if m.get("method") == method), {})
            reason = str(entry.get("reason") or "").strip()
            text = f"approved research plan v{p.version}, method “{method.replace('_', ' ')}”"
            return {"type": t, "text": text + (f": {reason}" if reason else ""), "href": None, "note": ""}
        if t == "note":
            n = self.db.get(OwnerNote, ref)
            if n is None:
                return gone
            note = "(withdrawn)" if n.status == "withdrawn" else ""
            return {"type": t, "text": f"your instruction: “{n.text}”", "href": None, "note": note}
        if t == "finding":
            f = self.db.get(Finding, ref)
            if f is None:
                return gone
            text = (f.text or f.metric_key or f.method or "a stored fact")[:200]
            return {"type": t, "text": f"fact: {text}", "href": f.source_url or None, "note": ""}
        if t == "setting":
            text = f"setting {ref}" + (f" = {value}" if value is not None else "")
            return {"type": t, "text": text, "href": None, "note": ""}
        if t == "campaign_option":
            from paralax.services.campaign_options import LABELS

            on = "on" if value else "off"
            return {
                "type": t,
                "text": f"campaign switch “{LABELS.get(ref, ref)}” is {on}",
                "href": None,
                "note": "",
            }
        if t == "decision":
            d = self.db.get(Decision, ref)
            if d is None:
                return gone
            return {
                "type": t,
                "text": f"decision on {d.default_key} ({value or d.status})",
                "href": None,
                "note": "",
            }
        if t == "pipeline":
            return {"type": t, "text": f"the campaign pipeline queued this ({ref})", "href": None, "note": ""}
        if t == "condition":
            text = conditions.text(ref, value if isinstance(value, dict) else None)
            return {
                "type": t,
                "text": text or ref,
                "href": None,
                "note": "" if text else "(no longer available)",
            }
        if t == "ai_reason":
            quote = str(c.get("quote") or "")
            return {
                "type": t,
                "text": f"{_first_name(agent)}'s own reason: “{quote}”",
                "href": None,
                "note": "",
            }
        return gone

    def notes(self, ids: list[str]) -> list[dict[str, Any]]:
        from paralax.db.models import OwnerNote

        out = []
        for i in ids or []:
            n = self.db.get(OwnerNote, i)
            if n is not None:
                out.append({"text": n.text, "withdrawn": n.status == "withdrawn"})
        return out


def _step_view(r: _Resolver, s: Any) -> dict[str, Any]:
    causes = [r.cause(c, agent=s.agent, pv_id=s.playbook_version_id) for c in s.causes or []]
    words = KIND_WORDS.get(s.kind, s.kind)
    target = s.target or s.label or ""
    if s.kind == "ai":
        what = f"{words} {target}"
    elif target.lower().startswith(("http://", "https://")):
        what = f"{words} {target}"
    else:
        what = target or words
    return {
        "seq": s.seq,
        "what": what,
        "url": target if target.lower().startswith(("http://", "https://")) else None,
        "outcome": s.outcome,
        "detail": s.detail,
        "causes": causes,
        "notes_given": r.notes(s.notes_given),
        "at": s.at,
    }


def _output_view(r: _Resolver, o: Any) -> dict[str, Any]:
    basis = []
    for b in o.based_on or []:
        if b.get("type") == "step":
            basis.append({"type": "step", "text": f"step {b.get('ref')}", "href": None, "note": ""})
        else:
            basis.append(r.cause(b, agent=o.agent, pv_id=None))
    return {"what": OUTPUT_WORDS.get(o.output_type, o.output_type), "intent": o.intent, "based_on": basis}


def _attempts(r: _Resolver, steps: list[Any], outputs: list[Any]) -> list[dict[str, Any]]:
    by: dict[tuple[str, int], dict[str, Any]] = {}
    for s in steps:
        a = by.setdefault(
            (s.job_id, s.attempt), {"attempt": s.attempt, "at": s.at, "steps": [], "outputs": []}
        )
        a["steps"].append(_step_view(r, s))
        a["at"] = max(a["at"], s.at)
    for o in outputs:
        a = by.setdefault(
            (o.job_id, o.attempt), {"attempt": o.attempt, "at": o.at, "steps": [], "outputs": []}
        )
        a["outputs"].append(_output_view(r, o))
    for a in by.values():
        a["steps"].sort(key=lambda x: x["seq"])
        a["failed"] = any(st["outcome"] == "failed" for st in a["steps"])
    return sorted(by.values(), key=lambda a: a["at"], reverse=True)


def _old_work(db: Session, agent: str, campaign_id: str, skip: set[str], query: str) -> list[dict[str, Any]]:
    """Companies this agent worked on before the trail existed: the rule ids its decision log recorded."""
    from paralax.db.models import Company, DecisionLog

    rows = db.execute(
        select(DecisionLog.company_id, DecisionLog.reasoning, DecisionLog.created_at)
        .where(
            DecisionLog.agent == agent,
            DecisionLog.campaign_id == campaign_id,
            DecisionLog.company_id.is_not(None),
        )
        .order_by(DecisionLog.created_at.desc())
        .limit(500)
    ).all()
    r = _Resolver(db)
    groups: dict[str, dict[str, Any]] = {}
    for company_id, reasoning, at in rows:
        if company_id in skip:
            continue
        g = groups.setdefault(company_id, {"rules": [], "at": at})
        for m in _RULES_IN_TEXT.findall(reasoning or ""):
            for rid in (x.strip() for x in m.split(",")):
                if rid and rid not in g["rules"]:
                    g["rules"].append(rid)
    out = []
    for cid, g in groups.items():
        c = db.get(Company, cid)
        name = c.name if c is not None else "A company"
        if query and query.lower() not in name.lower():
            continue
        out.append(
            {
                "key": cid,
                "company_id": cid,
                "label": name,
                "latest_at": g["at"],
                "old": True,
                "rules": [r.rule(agent, rid, None) for rid in g["rules"][:12]],
                "attempts": [],
            }
        )
    return out


def campaigns_for(db: Session, agent: str) -> list[dict[str, str]]:
    from paralax.db.models import Campaign, TrailStep

    ids = set(db.scalars(select(TrailStep.campaign_id).where(TrailStep.agent == agent).distinct()))
    rows = db.scalars(select(Campaign).order_by(Campaign.created_at.desc())).all()
    return [{"id": c.id, "name": c.name, "has_trail": c.id in ids} for c in rows if c.status != "archived"]


def agent_trail(
    db: Session, agent: str, *, campaign_id: str, query: str = "", page: int = 1, per_page: int = PER_PAGE
) -> dict[str, Any]:
    """Per company (newest first): each job attempt's steps with their causes, and what it produced."""
    from paralax.db.models import Company, TrailOutput, TrailStep

    page = max(1, int(page or 1))
    base = select(TrailStep).where(TrailStep.agent == agent, TrailStep.campaign_id == campaign_id)
    keys = db.execute(
        select(TrailStep.company_id, TrailStep.label, func.max(TrailStep.at).label("latest"))
        .where(TrailStep.agent == agent, TrailStep.campaign_id == campaign_id)
        .group_by(TrailStep.company_id, TrailStep.label)
    ).all()
    groups: dict[str, dict[str, Any]] = {}
    for company_id, label, latest in keys:
        key = company_id or (f"label:{label}" if label else "campaign")
        g = groups.setdefault(
            key, {"key": key, "company_id": company_id, "label": label, "latest_at": latest}
        )
        g["latest_at"] = max(g["latest_at"], latest)
    for g in groups.values():
        if g["company_id"]:
            c = db.get(Company, g["company_id"])
            g["label"] = c.name if c is not None else "A company no longer in the database"
        elif not g["label"]:
            g["label"] = "The whole campaign"
    items = [g for g in groups.values() if not query or query.lower() in (g["label"] or "").lower()]
    items += _old_work(
        db, agent, campaign_id, {g["company_id"] for g in groups.values() if g["company_id"]}, query
    )
    items.sort(key=lambda g: g["latest_at"], reverse=True)
    start = (page - 1) * per_page
    shown, has_more = items[start : start + per_page], len(items) > start + per_page
    r = _Resolver(db)
    for g in shown:
        if g.get("old"):
            continue
        q = base
        oq = select(TrailOutput).where(TrailOutput.agent == agent, TrailOutput.campaign_id == campaign_id)
        if g["company_id"]:
            q, oq = (
                q.where(TrailStep.company_id == g["company_id"]),
                oq.where(TrailOutput.company_id == g["company_id"]),
            )
        else:
            q = q.where(
                TrailStep.company_id.is_(None),
                TrailStep.label == (g["label"] if g["key"] != "campaign" else ""),
            )
            oq = oq.where(TrailOutput.company_id.is_(None)) if g["key"] == "campaign" else oq.where(false())
        g["attempts"] = _attempts(r, list(db.scalars(q)), list(db.scalars(oq)))
        g["steps_total"] = sum(len(a["steps"]) for a in g["attempts"])
        g["old"] = False
    return {
        "agent": agent,
        "first_name": _first_name(agent),
        "campaign_id": campaign_id,
        "query": query,
        "page": page,
        "groups": shown,
        "has_more": has_more,
        "release_date": RELEASE_DATE,
    }


def company_trail(db: Session, company_id: str) -> list[dict[str, Any]]:
    """Every agent's trail for one company, agent by agent (the company page)."""
    from paralax.db.models import TrailOutput, TrailStep

    steps = db.scalars(select(TrailStep).where(TrailStep.company_id == company_id)).all()
    outputs = db.scalars(select(TrailOutput).where(TrailOutput.company_id == company_id)).all()
    by_agent_s: dict[str, list[Any]] = defaultdict(list)
    by_agent_o: dict[str, list[Any]] = defaultdict(list)
    for s in steps:
        by_agent_s[s.agent].append(s)
    for o in outputs:
        by_agent_o[o.agent].append(o)
    r = _Resolver(db)
    out = []
    for agent in sorted(set(by_agent_s) | set(by_agent_o)):
        attempts = _attempts(r, by_agent_s[agent], by_agent_o[agent])
        out.append(
            {
                "agent": agent,
                "first_name": _first_name(agent),
                "attempts": attempts,
                "latest_at": attempts[0]["at"],
            }
        )
    out.sort(key=lambda a: a["latest_at"], reverse=True)
    return out


def default_campaign(db: Session, agent: str) -> str:
    """The campaign with this agent's latest trail, else the newest campaign."""
    from paralax.db.models import Campaign, TrailStep

    cid = db.scalar(
        select(TrailStep.campaign_id)
        .where(TrailStep.agent == agent, TrailStep.campaign_id.is_not(None))
        .order_by(TrailStep.at.desc())
        .limit(1)
    )
    if cid:
        return cid
    return (
        db.scalar(
            select(Campaign.id)
            .where(or_(Campaign.status.is_(None), Campaign.status != "archived"))
            .order_by(Campaign.created_at.desc())
        )
        or ""
    )
