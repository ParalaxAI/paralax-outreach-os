"""The Home office: every agent as an employee at a desk, grouped into teams (owner, 12 Nov 2026).

Read-only. Two views:

- ``office_state(db, now)``: every desk's status, a plain "what it is doing" line, the bubble over its head
  when something waits on a person, plus the office counters (funnel wall screen, Lead Vault, replies board).
  The Home page renders it and ``/office/state.json`` serves it to the 3D view every few seconds.
- ``agent_dashboard(db, name, now)``: the half-page panel for one employee (now, needs you, work done, recent
  activity, performance, knowledge).

Work is attributed to a desk by job kind and by event actor id (see ``JOB_DESK`` / ``ACTOR_DESK``); approvals
by kind, and agent proposals ("decision" approvals) by the agent that proposed them. Design:
``docs/superpowers/specs/2026-11-12-office-home-design.md``.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import yaml
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from paralax.agents.knowledge import AGENTS_ROOT
from paralax.db.models import (
    Approval,
    Campaign,
    Company,
    Decision,
    Event,
    HumanTask,
    Job,
    Lead,
    Person,
)
from paralax.services import agent_catalog, agent_tech, costs

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Team:
    key: str
    label: str
    blurb: str
    agents: tuple[str, ...]


TEAMS: tuple[Team, ...] = (
    Team("manager", "Manager", "Watches the numbers and keeps work moving between the teams.", ("analyst",)),
    Team(
        "leadgen",
        "Lead generation",
        "Find the market, score companies, research them and find the right people to talk to.",
        (
            "market_mapper",
            "qualifier",
            "proxy_researcher",
            "report_builder",
            "buyer_mapper",
            "contact_finder",
            "person_profiler",
        ),
    ),
    Team(
        "outreach",
        "Outreach",
        "Pick the channel, write one message per person, send it safely and handle the replies.",
        ("channel_strategist", "copywriter", "channel_operator", "conversation_manager"),
    ),
)
TEAM_OF = {a: t.key for t in TEAMS for a in t.agents}
ALL_AGENTS = tuple(a for t in TEAMS for a in t.agents)

# Employee first names: one place to rename them.
FIRST_NAMES = {
    "analyst": "Leila",
    "market_mapper": "Omar",
    "qualifier": "Hana",
    "proxy_researcher": "Karim",
    "report_builder": "Sofia",
    "buyer_mapper": "Yusuf",
    "contact_finder": "Mira",
    "person_profiler": "Tariq",
    "channel_strategist": "Noor",
    "copywriter": "Elias",
    "channel_operator": "Rania",
    "conversation_manager": "Sami",
}

# (what it is doing while it has work, what it does in one line)
WORK_WORDS = {
    "analyst": (
        "Reviewing results and routing work between the teams",
        "Measures every agent and proposes one change at a time.",
    ),
    "market_mapper": (
        "Mapping industries and companies",
        "Turns the approved brief into industries and the companies in them.",
    ),
    "qualifier": (
        "Scoring companies",
        "Scores each company on size and buying intent, then sets its priority.",
    ),
    "proxy_researcher": (
        "Researching companies",
        "Reads reviews, websites and booking flows for evidence about each company.",
    ),
    "report_builder": (
        "Writing company reports",
        "Builds the industry view and one report page per company from stored findings.",
    ),
    "buyer_mapper": (
        "Finding the right people",
        "Names the people at each approved company and their role in buying.",
    ),
    "contact_finder": (
        "Finding and checking contact details",
        "Finds a verified WhatsApp number, email or LinkedIn for each person.",
    ),
    "person_profiler": (
        "Writing person cards",
        "Writes a sourced card per person so nobody at a company gets the same message.",
    ),
    "channel_strategist": (
        "Choosing channels for each lead",
        "Decides which channels to use for each lead, and in what order.",
    ),
    "copywriter": ("Drafting messages", "Writes one evidence-backed message per person."),
    "channel_operator": (
        "Sending approved messages",
        "Delivers approved messages through healthy accounts, inside every send rule.",
    ),
    "conversation_manager": (
        "Reading and answering replies",
        "Classifies every reply and takes the right next step.",
    ),
}

# Job kind -> desk. Agent jobs are "agent.<name>"; the rest is the system work each desk is responsible for.
JOB_DESK = {
    "message.send": "channel_operator",
    "accounts.health": "channel_operator",
    "inbox.poll": "conversation_manager",
    "chat.poll": "conversation_manager",
    "conversation.finalize_state": "conversation_manager",
    "analyst.review": "analyst",
    "research.start": "analyst",
    "pipeline.draft_first_touches": "channel_strategist",  # plans channels per lead, then queues drafts
    "stub.draft_batch": "copywriter",  # the Day-1 demo pipeline (pipeline_mode "stub")
}
JOB_PREFIX_DESK = (("pipeline.", "analyst"), ("stub.", "analyst"))

# Event actor id -> desk (agents record their own name as actor id).
ACTOR_DESK = {
    "pipeline": "analyst",
    "research": "analyst",
    "research_planner": "proxy_researcher",
    "outbox": "channel_operator",
    "sandbox": "channel_operator",
    "send_planner": "channel_operator",
    "send_path": "channel_operator",
    "send_gates": "channel_operator",
    "inbox": "conversation_manager",
    "inbound": "conversation_manager",
    "chat_poll": "conversation_manager",
    "waha_webhook": "conversation_manager",
    "stub:research": "proxy_researcher",  # the Day-1 demo pipeline; other "stub:<agent>" ids map to <agent>
}

# Approval kind -> desk ("decision" goes to the agent that proposed it).
APPROVAL_DESK = {
    "brief": "analyst",
    "research_plan": "proxy_researcher",
    "target_list": "report_builder",
    "message_sample": "copywriter",
    "escalation": "conversation_manager",
}
APPROVAL_WORDS = {
    "brief": "Approve the brief",
    "research_plan": "Approve the research plan",
    "target_list": "Approve the target list",
    "message_sample": "Approve the message sample",
    "escalation": "Handle an escalated conversation",
    "decision": "Decide on a proposal",
}

STATUS_WORDS = {
    "problem": "Needs a look",
    "waiting": "Waiting on you",
    "working": "Working",
    "idle": "Free",
}
OPEN_JOB = ("queued", "running", "waiting")
FAILED_JOB = ("failed", "dead")
PROBLEM_WINDOW = timedelta(hours=24)


def desk_for_job(kind: str) -> str | None:
    if kind.startswith("agent."):
        name = kind.split(".", 1)[1]
        return name if name in TEAM_OF else None
    if kind in JOB_DESK:
        return JOB_DESK[kind]
    for prefix, desk in JOB_PREFIX_DESK:
        if kind.startswith(prefix):
            return desk
    return None


def desk_for_actor(actor_id: str) -> str | None:
    if actor_id in TEAM_OF:
        return actor_id
    if actor_id in ACTOR_DESK:
        return ACTOR_DESK[actor_id]
    if actor_id.startswith("stub:") and actor_id[5:] in TEAM_OF:
        return actor_id[5:]
    return None


def job_kinds_for(desk: str, kinds: list[str]) -> list[str]:
    return [k for k in kinds if desk_for_job(k) == desk]


def actor_ids_for(desk: str) -> list[str]:
    return [desk, f"stub:{desk}", *(a for a, d in ACTOR_DESK.items() if d == desk)]


def display_name(name: str) -> str:
    return agent_catalog.DISPLAY_NAMES.get(name, name.replace("_", " ").title())


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _plain_key(key: str) -> str:
    return str(key or "").split(".", 1)[-1].replace("_", " ")


# ------------------------------------------------------------------------------------------- needs you


def _needs_you(db: Session) -> dict[str, list[dict[str, Any]]]:
    """Pending approvals and open human tasks, per desk."""
    out: dict[str, list[dict[str, Any]]] = {a: [] for a in ALL_AGENTS}
    pending = list(
        db.scalars(select(Approval).where(Approval.status == "pending").order_by(Approval.created_at))
    )
    decision_ids = [a.id for a in pending if a.kind == "decision"]
    by_approval: dict[str, Decision] = {}
    if decision_ids:
        for d in db.scalars(select(Decision).where(Decision.approval_id.in_(decision_ids))):
            by_approval[str(d.approval_id)] = d
    for a in pending:
        if a.kind == "decision":
            d = by_approval.get(a.id)
            desk = d.agent if d is not None and d.agent in out else "analyst"
            text = (
                f"Decide: change '{_plain_key(d.default_key)}'"
                if d is not None
                else APPROVAL_WORDS["decision"]
            )
            action = "Decide"
        else:
            desk = APPROVAL_DESK.get(a.kind, "analyst")
            text = APPROVAL_WORDS.get(a.kind, f"Review a {a.kind.replace('_', ' ')}")
            action = "Review"
        out[desk].append(
            {"text": text, "action": action, "href": f"/approvals?kind={a.kind}", "at": a.created_at}
        )
    tasks = int(db.scalar(select(func.count(HumanTask.id)).where(HumanTask.status == "open")) or 0)
    if tasks:
        out["conversation_manager"].append(
            {
                "text": f"{_plural(tasks, 'conversation')} need{'s' if tasks == 1 else ''} a person",
                "action": "Take over",
                "href": "/inbox",
                "at": None,
            }
        )
    return out


# --------------------------------------------------------------------------------------------- jobs


def _job_counts(
    db: Session, now: datetime
) -> tuple[dict[str, dict[str, int]], dict[str, int], dict[str, Job]]:
    """Per desk: open job counts by status; failures in the last 24 h; the oldest running job."""
    open_counts: dict[str, dict[str, int]] = {a: {s: 0 for s in OPEN_JOB} for a in ALL_AGENTS}
    due = func.sum(case((Job.run_after <= now, 1), else_=0))  # portable: no GROUP BY on an expression
    for kind, status, n, n_due in db.execute(
        select(Job.kind, Job.status, func.count(), due)
        .where(Job.status.in_(OPEN_JOB))
        .group_by(Job.kind, Job.status)
    ):
        desk = desk_for_job(kind)
        if desk is None:
            continue
        # a queued job that is not due yet is "lined up later", not work in hand
        open_counts[desk][status] += int(n_due or 0) if status == "queued" else int(n)
    problems: dict[str, int] = {a: 0 for a in ALL_AGENTS}
    for kind, n in db.execute(
        select(Job.kind, func.count())
        .where(Job.status.in_(FAILED_JOB), Job.finished_at >= now - PROBLEM_WINDOW)
        .group_by(Job.kind)
    ):
        desk = desk_for_job(kind)
        if desk is not None:
            problems[desk] += int(n)
    running: dict[str, Job] = {}
    for job in db.scalars(select(Job).where(Job.status == "running").order_by(Job.updated_at)):
        desk = desk_for_job(job.kind)
        if desk is not None and desk not in running:
            running[desk] = job
    return open_counts, problems, running


def _status(open_counts: dict[str, int], problems: int, needs: list[dict[str, Any]]) -> str:
    if problems:
        return "problem"
    if needs:
        return "waiting"
    if open_counts["running"] or open_counts["queued"]:
        return "working"
    return "idle"


def _now_line(
    name: str,
    status: str,
    counts: dict[str, int],
    problems: int,
    campaign: str | None,
    needs: list[dict[str, Any]],
) -> str:
    doing, _what = WORK_WORDS[name]
    if status == "problem":
        return f"{_plural(problems, 'job')} failed in the last 24 hours"
    busy = counts["running"] + counts["queued"]
    if busy:
        line = doing + (f" for {campaign}" if campaign else "")
        extra = []
        if counts["running"]:
            extra.append(f"{counts['running']} in progress")
        if counts["queued"]:
            extra.append(f"{counts['queued']} lined up")
        return f"{line} ({', '.join(extra)})"
    if needs:
        return needs[0]["text"]
    if counts["waiting"]:
        return f"{_plural(counts['waiting'], 'job')} paused until something is decided"
    return "Nothing to do right now"


# ------------------------------------------------------------------------------------------- office


def _campaign_names(db: Session, ids: set[str]) -> dict[str, str]:
    if not ids:
        return {}
    return {c.id: c.name for c in db.scalars(select(Campaign).where(Campaign.id.in_(ids)))}


def office_counters(db: Session) -> dict[str, Any]:
    def count(stmt: Any) -> int:
        return int(db.scalar(stmt) or 0)

    # the same numbers as the Analytics page (one source of truth)
    from paralax.services.analytics import summary

    s = summary(db)
    c = {st["key"]: st["n"] for st in s["companies"]}
    p = {st["key"]: st["n"] for st in s["people"]}
    funnel = [
        ("discovered", "Companies found", c["discovered"]),
        ("qualified", "Qualified (P1/P2)", c["qualified"]),
        ("approved", "Approved targets", c["approved"]),
        ("people", "People to contact", p["found"]),
        ("reached", "Reached out", p["reached"]),
        ("replied", "Replied", p["replied"]),
        ("meeting", "Meetings", p["meeting"]),
    ]
    top = max((n for _k, _l, n in funnel), default=0) or 1
    return {
        "funnel": [{"key": k, "label": label, "n": n, "share": round(n / top, 4)} for k, label, n in funnel],
        "vault": {
            "companies": count(select(func.count(Company.id))),
            "people": count(select(func.count(Person.id))),
            "leads": count(select(func.count(Lead.id))),
        },
        "replies_to_take_over": count(select(func.count(HumanTask.id)).where(HumanTask.status == "open")),
        "approvals_waiting": count(select(func.count(Approval.id)).where(Approval.status == "pending")),
    }


def office_state(db: Session, now: datetime) -> dict[str, Any]:
    needs = _needs_you(db)
    open_counts, problems, running = _job_counts(db, now)
    names = _campaign_names(db, {j.campaign_id for j in running.values() if j.campaign_id})
    built = _built_agents()
    desks = []
    for team in TEAMS:
        for name in team.agents:
            st = _status(open_counts[name], problems[name], needs[name])
            job = running.get(name)
            campaign = names.get(job.campaign_id) if job is not None and job.campaign_id else None
            first = needs[name][0] if needs[name] else None
            desks.append(
                {
                    "name": name,
                    "first_name": FIRST_NAMES[name],
                    "role": display_name(name),
                    "team": team.key,
                    "status": st,
                    "status_words": STATUS_WORDS[st],
                    "now": _now_line(name, st, open_counts[name], problems[name], campaign, needs[name]),
                    "does": WORK_WORDS[name][1],
                    "rules_only": name not in built,
                    "counts": {
                        **open_counts[name],
                        "failed_24h": problems[name],
                        "needs_you": len(needs[name]),
                    },
                    "bubble": (
                        {
                            "text": first["text"]
                            + (f" (+{len(needs[name]) - 1} more)" if len(needs[name]) > 1 else ""),
                            "action": first["action"],
                            "href": first["href"],
                        }
                        if first
                        else None
                    ),
                }
            )
    return {
        "teams": [
            {"key": t.key, "label": t.label, "blurb": t.blurb, "agents": list(t.agents)} for t in TEAMS
        ],
        "desks": desks,
        "summary": {
            "working": sum(1 for d in desks if d["status"] == "working"),
            "waiting": sum(1 for d in desks if d["status"] == "waiting"),
            "problem": sum(1 for d in desks if d["status"] == "problem"),
            "idle": sum(1 for d in desks if d["status"] == "idle"),
        },
        "office": office_counters(db),
        "as_of": now.isoformat(),
    }


def _built_agents() -> set[str]:
    """Agents with working code: their folder has an ``agent.py`` (the Channel Operator has only a knowledge
    base)."""
    from paralax.agents.knowledge import AGENTS_ROOT

    return {a for a in ALL_AGENTS if (AGENTS_ROOT / a / "agent.py").is_file()}


# ---------------------------------------------------------------------------------------- dashboard


def _job_line(job: Job) -> dict[str, Any]:
    err = (job.last_error or "").strip().splitlines()
    desk = desk_for_job(job.kind)
    if job.kind.startswith("agent.") and desk:
        what = WORK_WORDS[desk][0] + (" (test run)" if (job.payload or {}).get("mode") == "dry_run" else "")
    else:
        what = job.kind.replace(".", ": ").replace("_", " ")
    return {
        "what": what,
        "status": job.status,
        "at": job.finished_at or job.updated_at,
        "attempts": job.attempts,
        "error": (err[-1][:200] if err else ""),
    }


def _work_done(db: Session, kinds: list[str], now: datetime) -> list[dict[str, Any]]:
    rows = []
    for label, since in (
        ("Last 24 hours", now - timedelta(hours=24)),
        ("Last 7 days", now - timedelta(days=7)),
        ("All time", None),
    ):
        q = select(Job.status, func.count()).where(
            Job.kind.in_(kinds), Job.status.in_(("succeeded", *FAILED_JOB))
        )
        if since is not None:
            q = q.where(Job.finished_at >= since)
        got = {s: int(n) for s, n in db.execute(q.group_by(Job.status))}
        rows.append(
            {
                "label": label,
                "done": got.get("succeeded", 0),
                "failed": got.get("failed", 0) + got.get("dead", 0),
            }
        )
    return rows


def _activity(db: Session, desk: str, campaigns: dict[str, str]) -> list[dict[str, Any]]:
    """The latest events, newest first. A run of the same event (say ten reports saved in a row) is one line
    with a count, so the list shows what changed rather than repeats."""
    out: list[dict[str, Any]] = []
    for ev in db.scalars(
        select(Event)
        .where(Event.actor_id.in_(actor_ids_for(desk)))
        .order_by(Event.occurred_at.desc())
        .limit(60)
    ):
        what = ev.type.replace(".", ": ", 1).replace("_", " ").replace(".", " ")
        campaign = campaigns.get(ev.campaign_id or "", "")
        if out and out[-1]["what"] == what and out[-1]["campaign"] == campaign:
            out[-1]["times"] += 1
            continue
        if len(out) == 15:
            break
        out.append({"at": ev.occurred_at, "what": what, "campaign": campaign, "times": 1})
    return out


def _performance(db: Session, name: str, now: datetime) -> dict[str, Any]:
    """This agent's KPI cards for the active (or latest) campaign, as the Results page presents them."""
    from paralax.services.results_view import results_page

    try:
        page = results_page(db, None, now=now)
    except Exception:  # noqa: BLE001 - a KPI bug must not take the panel down; the Results page shows it
        log.exception("office: KPI cards failed for %s", name)
        return {"campaign": None, "cards": [], "error": True}
    campaign = page.get("campaign")
    cards = next((a["cards"] for a in page.get("agents", []) if a["name"] == name), [])
    return {"campaign": campaign, "cards": cards, "error": False}


def _test_gauge(name: str, last_eval: dict[str, Any] | None) -> dict[str, Any] | None:
    """The panel's test gauge: the last real-model test set against the bars it must clear (testset/pass.yaml,
    read the way the harness reads it), with how many more cases a pass needs."""
    if not last_eval:
        return None
    from paralax.training.harness import PassRules

    path = AGENTS_ROOT / name / "testset" / "pass.yaml"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else None
        rules = PassRules.from_dict(raw if isinstance(raw, dict) else None)
    except (OSError, yaml.YAMLError, TypeError, ValueError):
        rules = PassRules()
    bars: list[dict[str, Any]] = []
    cases, passed, rate = last_eval.get("cases"), last_eval.get("cases_passed"), last_eval.get("pass_rate")
    if rate is not None and isinstance(cases, int) and isinstance(passed, int):
        need = math.ceil(rules.case_pass_rate * cases - 1e-9)
        bars.append(
            {
                "label": "Cases passed",
                "value": float(rate),
                "line": rules.case_pass_rate,
                "figure": f"{passed} of {cases}",
                "short": max(need - passed, 0),
            }
        )
    hard = last_eval.get("hard_pass_rate")
    if isinstance(hard, int | float):
        bars.append(
            {"label": "Must-pass checks", "value": float(hard), "line": rules.hard_pass_rate, "figure": None}
        )
    for b in bars:
        b["ok"] = b["value"] >= b["line"] - 1e-9
        # the CSS places the pass line in 5% steps (no inline styles under the CSP)
        b["line_step"] = min(100, max(0, round(b["line"] * 20) * 5))
    return {"bars": bars}


def agent_dashboard(db: Session, name: str, now: datetime, *, tab: str = "overview") -> dict[str, Any] | None:
    """The panel. ``tab`` "technical" adds the technical view (model, AI tasks, prompt, tools, settings);
    "chat" shows the agent's chat (the route adds it: web/chat_views.py)."""
    if name not in TEAM_OF:
        return None
    if tab not in ("chat", "overview", "technical", "trail"):
        tab = "overview"
    state = office_state(db, now)
    desk = next(d for d in state["desks"] if d["name"] == name)
    kinds = job_kinds_for(name, [k for (k,) in db.execute(select(Job.kind).distinct())])
    recent_jobs = (
        [
            _job_line(j)
            for j in db.scalars(
                select(Job).where(Job.kind.in_(kinds)).order_by(Job.updated_at.desc()).limit(8)
            )
        ]
        if kinds
        else []
    )
    campaign_ids = {
        c
        for (c,) in db.execute(
            select(Event.campaign_id).where(Event.actor_id.in_(actor_ids_for(name))).distinct()
        )
        if c
    }
    card = agent_catalog.agent_card(db, name)
    return {
        **desk,
        "team_label": next(t.label for t in TEAMS if t.key == desk["team"]),
        "needs": _needs_you(db)[name],
        "work": _work_done(db, kinds, now) if kinds else [],
        "recent_jobs": recent_jobs,
        "activity": _activity(db, name, _campaign_names(db, campaign_ids)),
        "performance": _performance(db, name, now),
        "knowledge": card,
        "test": _test_gauge(name, card.last_eval),
        "costs": costs.for_agent(db, name, now),
        "tab": tab,
        "tech": agent_tech.tech(db, name, now) if tab == "technical" else None,
    }
