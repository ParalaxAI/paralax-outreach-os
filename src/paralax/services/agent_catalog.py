"""Read-only view of the agents' knowledge bases for the dashboard's Agents page.

For every folder under ``src/paralax/agents/`` that has a ``playbook/`` folder: its playbook title and
version, its sources counted by status (``playbook/SOURCES.md``), its test set size, its latest eval run,
and whether it is built (registered as an agent) or research-only. Files are read at request time, so edits
show up at once.

Source statuses use the four-level scale of ``docs/research/SOURCES_OVERVIEW.md`` (primary / partial /
secondary / not verified). Each agent's own labels are mapped onto it the way that file describes
("Verified (primary, read)" and "Internal" are primary, "Abstract-verified" is partial, "Secondary-verified"
and "Secondary-only" are secondary, "Unverified" / "cited, not read" / "Not verifiable" are not verified).
A label naming two statuses takes the weaker one. A source with no status line is counted as "no status".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.knowledge import AGENTS_ROOT, latest_changelog_version

STATUSES = ("primary", "partial", "secondary", "not verified")
NO_STATUS = "no status"
_AGENT_NAME = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
_FILE_NAME = re.compile(r"^[A-Za-z0-9_\-]{1,64}\.md$")

DISPLAY_NAMES = {
    "brief_drafter": "Brief Drafter",
    "market_mapper": "Market Mapper",
    "qualifier": "Qualifier",
    "buyer_mapper": "Buyer Mapper",
    "proxy_researcher": "Proxy Researcher",
    "report_builder": "Report Builder",
    "channel_strategist": "Channel Strategist",
    "contact_finder": "Contact Finder",
    "person_profiler": "Person Profiler",
    "copywriter": "Copywriter",
    "channel_operator": "Channel Operator",
    "conversation_manager": "Conversation Manager",
    "analyst": "Analyst",
}
# SOP order (agent numbers), so the page reads in pipeline order.
ORDER = (
    "market_mapper",
    "qualifier",
    "buyer_mapper",
    "proxy_researcher",
    "report_builder",
    "channel_strategist",
    "contact_finder",
    "person_profiler",
    "copywriter",
    "channel_operator",
    "conversation_manager",
    "analyst",
)

# ------------------------------------------------------------------------------------------ sources

_ENTRY = re.compile(r"^\s*(?:#{1,4}\s*)?(?:\*\*)?\[S(\d{1,3})\]")
_SECTION = re.compile(r"^#{1,3}\s")
_STATUS = re.compile(r"status\**\s*:\s*\**\s*(.{0,160})", re.IGNORECASE)


def _statuses_in(t: str) -> list[str]:
    found = []
    if re.search(r"\bnot verif|\bunverified|cited,? not read|\bgated\b", t):
        found.append("not verified")
    if "secondary" in t or re.search(r"\bpress\b", t):
        found.append("secondary")
    if "partial" in t or "abstract-verified" in t or "abstract verified" in t:
        found.append("partial")
    if re.search(r"\bprimary\b|\binternal\b|primary-verified", t):
        found.append("primary")
    return found


def classify_status(label: str) -> str:
    """One label (the text after "Status:") -> one of STATUSES; the weakest status named in the label wins.

    Only the first sentence counts, and remarks in brackets are ignored when the label outside them already
    names a status ("primary (the underlying report is not verified)" is primary)."""
    t = label.lower().replace("*", "")
    t = re.split(r"\.\s", t, maxsplit=1)[0]
    found = _statuses_in(re.sub(r"\([^)]*\)", " ", t)) or _statuses_in(t)
    if not found:
        return NO_STATUS
    return max(found, key=STATUSES.index)


@dataclass
class SourceEntry:
    id: str
    title: str
    status: str
    label: str


def parse_sources(markdown: str) -> list[SourceEntry]:
    """Split SOURCES.md into ``[S<n>]`` entries and read each entry's status line."""
    entries: list[SourceEntry] = []
    cur: dict[str, Any] | None = None

    def close() -> None:
        if cur is None:
            return
        text = "\n".join(cur["lines"])
        m = _STATUS.search(text)
        label = m.group(1).strip() if m else ""
        status = classify_status(label) if m else NO_STATUS
        entries.append(SourceEntry(id=cur["id"], title=cur["title"], status=status, label=label[:120]))

    for line in (markdown or "").splitlines():
        m = _ENTRY.match(line)
        if m:
            close()
            title = re.sub(r"^\s*(?:#{1,4}\s*)?(?:\*\*)?\[S\d+\]\s*", "", line).replace("**", "").strip()
            cur = {"id": f"S{m.group(1)}", "title": title[:160], "lines": [line]}
            continue
        if _SECTION.match(line):
            close()
            cur = None
            continue
        if cur is not None:
            cur["lines"].append(line)
    close()
    return entries


def count_sources(entries: list[SourceEntry]) -> dict[str, int]:
    counts = {s: 0 for s in (*STATUSES, NO_STATUS)}
    for e in entries:
        counts[e.status] = counts.get(e.status, 0) + 1
    counts["total"] = len(entries)
    return counts


# ------------------------------------------------------------------------------------------ agents


@dataclass
class AgentCard:
    name: str
    display_name: str
    title: str = ""
    version: str = "v0"
    active_version: str | None = None
    sources: dict[str, int] = field(default_factory=dict)
    playbook_files: list[str] = field(default_factory=list)
    test_cases: int = 0
    built: bool = False
    built_reason: str = ""
    last_eval: dict[str, Any] | None = None
    error: str = ""


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8") if p.is_file() else ""
    except (OSError, UnicodeDecodeError):
        return ""


def agent_names(root: Path | None = None) -> list[str]:
    base = root or AGENTS_ROOT
    names = [
        p.name
        for p in base.iterdir()
        if p.is_dir() and _AGENT_NAME.match(p.name) and (p / "playbook").is_dir()
    ]
    return sorted(names, key=lambda n: (ORDER.index(n) if n in ORDER else len(ORDER), n))


def playbook_files(name: str, root: Path | None = None) -> list[str]:
    pb = (root or AGENTS_ROOT) / name / "playbook"
    files = sorted(p.name for p in pb.glob("*.md") if _FILE_NAME.match(p.name)) if pb.is_dir() else []
    return sorted(files, key=lambda f: (f != "PLAYBOOK.md", f))


def read_playbook_file(name: str, filename: str, root: Path | None = None) -> str | None:
    """The text of one playbook markdown file, or None when the agent or file is unknown (no traversal)."""
    if not _AGENT_NAME.match(name or "") or name not in agent_names(root):
        return None
    if filename not in playbook_files(name, root):
        return None
    return _read((root or AGENTS_ROOT) / name / "playbook" / filename)


def _title(markdown: str) -> str:
    for line in markdown.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return ""


def _is_built(name: str, root: Path) -> tuple[bool, str]:
    from paralax.agents.registry import list_agents

    if name in list_agents():
        return True, "registered agent"
    code = _read(root / name / "agent.py")
    if re.search(r"@register_agent\(", code):
        return True, "agent.py registers it"
    return False, "knowledge base only, no agent code yet"


def _last_eval(db: Session, name: str) -> dict[str, Any] | None:
    from paralax.db.models import EvalRun

    run = db.scalars(
        select(EvalRun)
        .where(EvalRun.agent == name)
        .where(EvalRun.results["test_qualification"].as_boolean().is_not(True))
        .order_by(EvalRun.run_at.desc(), EvalRun.id.desc())
        .limit(1)
    ).first()
    if run is None:
        return None
    results = run.results or {}
    summary = results.get("summary") or {}
    incomplete = bool(summary.get("incomplete_cases")) or any(
        any(
            str(error).startswith("judge failed:")
            or "LLMUnavailable" in str(error)
            or "LLMBudgetExceeded" in str(error)
            for error in case.get("errors") or []
        )
        for case in results.get("cases") or []
    )
    cases = summary.get("cases")
    passed_cases = summary.get("cases_passed")
    rate = (
        (passed_cases / cases) if isinstance(cases, int) and cases and isinstance(passed_cases, int) else None
    )
    return {
        "run_at": run.run_at,
        "passed": bool(run.passed),
        "score": run.score,
        "cases": cases,
        "cases_passed": passed_cases,
        "pass_rate": rate,
        "hard_pass_rate": summary.get("hard_pass_rate"),
        "partial": bool(results.get("partial")),
        "incomplete": incomplete,
        "playbook_version": results.get("playbook_version"),
    }


def agent_card(db: Session, name: str, root: Path | None = None) -> AgentCard:
    base = root or AGENTS_ROOT
    folder = base / name
    card = AgentCard(name=name, display_name=DISPLAY_NAMES.get(name, name.replace("_", " ").title()))
    try:
        card.title = _title(_read(folder / "playbook" / "PLAYBOOK.md"))
        card.version = latest_changelog_version(_read(folder / "playbook" / "CHANGELOG.md")) or "v0"
        card.sources = count_sources(parse_sources(_read(folder / "playbook" / "SOURCES.md")))
        card.playbook_files = playbook_files(name, base)
        card.test_cases = len(list((folder / "testset" / "cases").glob("*.y*ml")))
        card.built, card.built_reason = _is_built(name, base)
    except OSError as exc:  # a folder being rewritten right now must not break the page
        card.error = f"{type(exc).__name__}: {exc}"
    from paralax.agents.knowledge import active_playbook_version

    pv = active_playbook_version(db, name)
    card.active_version = pv.version if pv is not None else None
    card.last_eval = _last_eval(db, name)
    return card


def agent_cards(db: Session, root: Path | None = None) -> list[AgentCard]:
    return [agent_card(db, n, root) for n in agent_names(root)]


def source_totals(cards: list[AgentCard]) -> dict[str, int]:
    keys = (*STATUSES, NO_STATUS, "total")
    return {k: sum(c.sources.get(k, 0) for c in cards) for k in keys}
