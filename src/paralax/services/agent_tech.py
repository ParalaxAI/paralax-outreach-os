"""Technical view of one agent for the office panel (owner request, 12 Nov 2026). Read-only.

Everything here is read from the agent's own code and knowledge base, so nothing extra is recorded:

- the AI model: provider chain, the model per tier, budget, and whether the agent is qualified for this model
  configuration;
- its AI tasks: every ``complete_json`` call in ``agents/<name>/`` (found by reading the source with ``ast``):
  task name, model tier, output schema, and the fixed instruction text written in the code;
- its system prompt: the knowledge-base part (``KnowledgeBase.prompt_context()``) exactly as sent. The rest of
  each prompt (the campaign's brief, findings, the person) is built per call and never stored, because prompts
  are never logged (CLAUDE.md);
- its tools: the adapter capabilities its code asks for;
- its settings: defaults from ``defaults.yaml`` (LOCKED keys marked), job kinds, test checks.
"""

from __future__ import annotations

import ast
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from paralax.agents.knowledge import AGENTS_ROOT, KnowledgeBase, KnowledgeBaseNotFound
from paralax.llm.config import get_llm_settings
from paralax.services import office

CAPABILITIES_DIR = Path(__file__).resolve().parents[1] / "adapters" / "capabilities"
TOOL_WORDS = {
    "web_fetch": "Reads company web pages",
    "web_search": "Searches the web (news, LinkedIn previews)",
    "places": "Company search (OpenStreetMap, Google Places)",
    "reviews": "Google reviews (Apify / Outscraper)",
    "email_verifier": "Email verification (NeverBounce / ZeroBounce)",
    "email_sender": "Sends email",
    "inbox": "Reads email replies",
    "chat": "WhatsApp and LinkedIn messages (WAHA / Unipile)",
    "whatsapp_check": "Checks a number is on WhatsApp",
    "linkedin_profile": "Reads LinkedIn profiles (Unipile)",
    "contact_vendor": "Contact data vendor (Explee)",
    "booking": "Booking link (Cal.com / Calendly)",
    "notifier": "Alert emails",
}


def _capabilities() -> list[str]:
    return sorted(p.stem for p in CAPABILITIES_DIR.glob("*.py") if p.stem != "__init__")


def _literal_text(node: ast.AST) -> list[str]:
    """String literals inside an expression or a prompt-builder function (the fixed parts of a prompt)."""
    skip: set[int] = set()
    if isinstance(node, ast.FunctionDef) and node.body:
        first = node.body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
            skip.add(id(first.value))  # the function's docstring is not part of the prompt
    out = []
    for n in ast.walk(node):
        if id(n) in skip:
            continue
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and " " in n.value.strip():
            out.append(n.value)
        elif isinstance(n, ast.JoinedStr):
            out.append("".join(v.value if isinstance(v, ast.Constant) else "{…}" for v in n.values))
    return out


@lru_cache(maxsize=32)
def _scan(name: str, stamp: float) -> dict[str, Any]:
    """Read agents/<name>/*.py once per change (``stamp`` = newest modification time)."""
    folder = AGENTS_ROOT / name
    tasks: list[dict[str, Any]] = []
    tools: set[str] = set()
    caps = _capabilities()
    parsed: list[tuple[Path, str, ast.Module]] = []
    consts: dict[str, str] = {}  # module-level string constants across the agent's files (task names)
    for path in sorted(folder.glob("*.py")):
        source = path.read_text(encoding="utf-8")
        for cap in caps:
            if re.search(rf"[\"']{cap}[\"']", source):
                tools.add(cap)
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue
        parsed.append((path, source, tree))
        for n in tree.body:
            if (
                isinstance(n, ast.Assign)
                and isinstance(n.value, ast.Constant)
                and isinstance(n.value.value, str)
            ):
                for tgt in n.targets:
                    if isinstance(tgt, ast.Name):
                        consts[tgt.id] = n.value.value
    for path, _source, tree in parsed:
        funcs = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        owner: dict[int, ast.FunctionDef] = {}  # call node -> the function it sits in
        for fn in funcs.values():
            for n in ast.walk(fn):
                owner.setdefault(id(n), fn)
        for call in ast.walk(tree):
            if not (isinstance(call, ast.Call) and getattr(call.func, "attr", "") == "complete_json"):
                continue
            kw = {k.arg: k.value for k in call.keywords if k.arg}
            first = call.args[0] if call.args else kw.get("task")
            if isinstance(first, ast.Constant):
                task = str(first.value)
            elif isinstance(first, ast.Name):
                task = consts.get(first.id, first.id)
            else:
                task = "(named per call)"
            tier = kw.get("model_tier")
            schema = kw.get("schema")
            system = kw.get("system")
            text = _literal_text(system) if system is not None else []
            if isinstance(system, ast.Call):  # system=self._system("...") / build_system_prompt(...)
                fname = getattr(system.func, "attr", None) or getattr(system.func, "id", None)
                if fname in funcs:
                    text = _literal_text(funcs[fname]) + text
            elif isinstance(system, ast.Name):  # system=<local variable>: its fixed text in the same function
                fn = owner.get(id(call))
                assigned = [
                    n.value
                    for n in (ast.walk(fn) if fn else ())
                    if isinstance(n, ast.Assign)
                    and any(isinstance(tg, ast.Name) and tg.id == system.id for tg in n.targets)
                ]
                text = [s for v in assigned for s in _literal_text(v)] or [
                    f"(built in the code as `{system.id}`)"
                ]
            tasks.append(
                {
                    "task": task,
                    "tier": tier.value if isinstance(tier, ast.Constant) else "strong",
                    "schema": schema.id
                    if isinstance(schema, ast.Name)
                    else (ast.unparse(schema) if schema else ""),
                    "fixed_text": "\n".join(dict.fromkeys(x.strip() for x in text if x.strip()))[:4000],
                    "where": f"agents/{name}/{path.name}:{call.lineno}",
                }
            )
    return {"tasks": tasks, "tools": sorted(tools)}


def scan(name: str) -> dict[str, Any]:
    folder = AGENTS_ROOT / name
    files = list(folder.glob("*.py"))
    stamp = max((p.stat().st_mtime for p in files), default=0.0)
    return _scan(name, stamp)


def tech(db: Session, name: str, now: datetime) -> dict[str, Any] | None:
    if name not in office.TEAM_OF:
        return None
    s = get_llm_settings()
    try:
        chain = s.chain()
    except ValueError:
        chain = []
    found = scan(name)
    tiers = sorted({t["tier"] for t in found["tasks"]}) or []
    from paralax.services.costs import PROVIDER_WORDS

    models = [
        {
            "provider": PROVIDER_WORDS.get(p, p.capitalize()),
            "strong": s.model_for(p, "strong"),
            "fast": s.model_for(p, "fast"),
        }
        for p in chain
    ]
    try:
        kb: KnowledgeBase | None = KnowledgeBase.load(name)
    except KnowledgeBaseNotFound:
        kb = None
    prompt = kb.prompt_context() if kb is not None and kb.rules else ""
    config_hash = s.config_hash()
    from paralax.services import ops
    from paralax.training import is_qualified

    held = ops.is_held(db)
    qualified = is_qualified(db, name, config_hash)
    defaults = []
    if kb is not None:
        for key, value in sorted(kb.defaults.items()):
            if isinstance(value, dict | list):
                shown = f"{type(value).__name__} ({len(value)})"
            else:
                shown = str(value)
            defaults.append({"key": key, "value": shown[:80], "locked": key in kb.locked_keys})
    kinds = [f"agent.{name}"] + [k for k, d in office.JOB_DESK.items() if d == name]
    return {
        "ai": bool(found["tasks"]),
        "chain": chain,
        "models": models,
        "tiers": tiers,
        "budget_usd": float(s.llm_monthly_budget_usd or 0.0),
        "config_hash": config_hash[:12],
        "qualified": qualified,
        "testing_mode": held,
        "tasks": found["tasks"],
        "tools": [{"name": t, "words": TOOL_WORDS.get(t, t.replace("_", " "))} for t in found["tools"]],
        "prompt": prompt,
        "prompt_rules": len(kb.rules) if kb is not None else 0,
        "prompt_tokens": len(prompt) // 4,
        "playbook_version": kb.version if kb is not None else "",
        "defaults": defaults,
        "locked_count": sum(1 for d in defaults if d["locked"]),
        "job_kinds": kinds,
        "checks": len(kb.rubric.get("hard_checks", []) or [])
        if kb is not None and isinstance(kb.rubric, dict)
        else 0,
        "cases": len(kb.cases) if kb is not None else 0,
    }
