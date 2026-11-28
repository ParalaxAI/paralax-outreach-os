"""Per-agent knowledge base: playbook rules, sources, defaults, worked examples and the test set.

Layout (``src/paralax/agents/<agent>/``)::

    playbook/PLAYBOOK.md     rule blocks: "### CW-001 · name" then "- Rule:", "- Why:", "- Source:",
                             "- Check:", "- Example:", "- Default or locked:" (other playbook/*.md files
                             with the same block format are parsed too, PLAYBOOK.md first)
    playbook/SOURCES.md, playbook/CHANGELOG.md
    defaults.yaml            defaults; a key whose comment says LOCKED / "(locked" or whose mapping has
                             ``locked: true`` is locked, as is everything under ``locked_reference:``
    examples/good|bad/*.yaml
    testset/cases/*.yaml, testset/rubric.yaml, testset/pass.yaml

YAML goes through ``load_yaml`` only, so the parser can be swapped in one place.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock

AGENTS_ROOT = Path(__file__).resolve().parent
KB_SUFFIXES = frozenset({".md", ".yaml", ".yml", ".json", ".txt"})


class KnowledgeBaseNotFound(FileNotFoundError):
    pass


# --------------------------------------------------------------------------------------------- YAML


def load_yaml(text: str) -> Any:
    """Parse YAML (safe subset: no tags, no object construction).

    PyYAML is present in the environment (pulled in by ``uvicorn[standard]``). It is imported here and only
    here; replace this function to change parsers.
    """
    try:
        import yaml
    except ImportError as exc:  # pragma: no cover - environment problem, not a code path
        raise RuntimeError("PyYAML is required to read agent knowledge bases (pip install pyyaml)") from exc
    return yaml.safe_load(text)


def load_yaml_file(path: Path) -> Any:
    return load_yaml(path.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------------------------- rules


@dataclass(frozen=True)
class Rule:
    id: str
    name: str
    rule: str = ""
    why: str = ""
    source: str = ""
    check: str = ""
    kind: str = "unknown"  # locked | default | unknown
    example: str = ""
    file: str = ""

    @property
    def locked(self) -> bool:
        return self.kind == "locked"

    @property
    def check_names(self) -> tuple[str, ...]:
        """Names in backticks inside the Check field (the hard-check ids used by the test set)."""
        return tuple(dict.fromkeys(re.findall(r"`([A-Za-z0-9_.\-]+)`", self.check)))


_RULE_HEAD = re.compile(r"^#{2,4}\s+([A-Z][A-Z0-9]{0,5}-\d{1,4})\s*[·:\-–—|]\s*(.+?)\s*$")
_FIELD = re.compile(r"^\s*[-*]\s+\**([A-Za-z][A-Za-z ]{1,30}?)\**\s*:\s*(.*)$")
_FIELD_KEYS = {
    "rule": "rule",
    "why": "why",
    "source": "source",
    "sources": "source",
    "check": "check",
    "example": "example",
    "default or locked": "kind",
    "locked or default": "kind",
}


def _kind(text: str) -> str:
    t = text.strip().lstrip("*_` ").lower()  # "**locked**" is written bold in several playbooks
    if t.startswith("locked"):
        return "locked"
    if t.startswith("default"):
        return "default"
    return "unknown"


def parse_rules(markdown: str, *, file: str = "") -> list[Rule]:
    """Parse rule blocks. Continuation lines are appended to the current field; any heading ends a block."""
    rules: list[Rule] = []
    current: dict[str, Any] | None = None
    last_field: str | None = None

    def close() -> None:
        if current is not None:
            data = {k: " ".join(v).strip() for k, v in current["fields"].items()}
            kind_text = data.pop("kind", "")
            rules.append(
                Rule(id=current["id"], name=current["name"], kind=_kind(kind_text), file=file, **data)
            )

    for line in markdown.splitlines():
        head = _RULE_HEAD.match(line)
        if head:
            close()
            current = {"id": head.group(1), "name": head.group(2).strip(), "fields": {}}
            last_field = None
            continue
        if line.lstrip().startswith("#"):
            close()
            current, last_field = None, None
            continue
        if current is None:
            continue
        m = _FIELD.match(line)
        if m and m.group(1).strip().lower() in _FIELD_KEYS:
            last_field = _FIELD_KEYS[m.group(1).strip().lower()]
            current["fields"].setdefault(last_field, []).append(m.group(2).strip())
        elif line.strip() and last_field is not None and not line.strip().startswith("---"):
            current["fields"][last_field].append(line.strip())
    close()
    return rules


# --------------------------------------------------------------------------------------------- defaults


_LOCKED_COMMENT = re.compile(r"\bLOCKED\b|\(locked\b")
_KEY_LINE = re.compile(r"^(?P<indent> *)(?P<key>[A-Za-z0-9_\-]+)\s*:(?P<rest>.*)$")


def locked_keys_from_defaults(text: str, data: Any) -> set[str]:
    """Dotted keys marked locked in defaults.yaml (LOCKED comment, ``locked: true``, locked_reference)."""
    locked: set[str] = set()
    stack: list[tuple[int, str]] = []
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#") or raw.lstrip().startswith("-"):
            continue
        m = _KEY_LINE.match(raw)
        if not m:
            continue
        indent = len(m.group("indent"))
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, m.group("key")))
        rest = m.group("rest")
        comment = rest.split(" #", 1)[1] if " #" in rest else (rest[1:] if rest.startswith("#") else "")
        if comment and _LOCKED_COMMENT.search(comment):
            locked.add(".".join(k for _, k in stack))

    def walk(node: Any, path: list[str]) -> None:
        if isinstance(node, dict):
            if node.get("locked") is True and path:
                locked.add(".".join(path))
            for k, v in node.items():
                walk(v, [*path, str(k)])

    walk(data, [])
    if isinstance(data, dict) and isinstance(data.get("locked_reference"), dict):
        for k in data["locked_reference"]:
            locked.add(f"locked_reference.{k}")
            locked.add(str(k))
    return locked


def key_matches(key: str, patterns: Iterable[str]) -> bool:
    """``key`` equals a pattern or is under it (``a.b`` covers ``a.b.c``); ``a.*`` = ``a`` and below."""
    for p in patterns:
        base = p[:-2] if p.endswith(".*") else p.rstrip(".")
        if key == base or key.startswith(base + "."):
            return True
    return False


# --------------------------------------------------------------------------------------------- versions


_VERSION_HEAD = re.compile(r"^#{1,4}\s+v(\d+(?:\.\d+)*)\b", re.IGNORECASE | re.MULTILINE)


def latest_changelog_version(text: str) -> str | None:
    found = _VERSION_HEAD.findall(text or "")
    if not found:
        return None
    best = max(found, key=lambda v: tuple(int(x) for x in v.split(".")))
    return f"v{best}"


# --------------------------------------------------------------------------------------------- the KB


@dataclass
class KnowledgeBase:
    agent: str
    root: Path
    rules: list[Rule] = field(default_factory=list)
    sources_md: str = ""
    changelog_md: str = ""
    defaults: dict[str, Any] = field(default_factory=dict)
    locked_keys: frozenset[str] = frozenset()
    examples: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    cases: list[dict[str, Any]] = field(default_factory=list)
    rubric: dict[str, Any] = field(default_factory=dict)
    pass_rules: dict[str, Any] = field(default_factory=dict)
    content_hash: str = ""
    version: str = "v0"
    load_errors: list[str] = field(default_factory=list)

    @property
    def path(self) -> Path:
        return self.root / self.agent

    @classmethod
    def load(cls, agent_name: str, root: Path | str | None = None) -> KnowledgeBase:
        base = Path(root) if root is not None else AGENTS_ROOT
        folder = base / agent_name
        if not folder.is_dir():
            raise KnowledgeBaseNotFound(f"no knowledge base folder for agent {agent_name!r} at {folder}")
        kb = cls(agent=agent_name, root=base)
        pb = folder / "playbook"

        def read(p: Path) -> str:
            return p.read_text(encoding="utf-8") if p.is_file() else ""

        md_files = sorted(pb.glob("*.md")) if pb.is_dir() else []
        md_files.sort(key=lambda p: (p.name != "PLAYBOOK.md", p.name))
        for p in md_files:
            if p.name in ("SOURCES.md", "CHANGELOG.md"):
                continue
            kb.rules.extend(parse_rules(read(p), file=p.relative_to(folder).as_posix()))
        kb.sources_md = read(pb / "SOURCES.md")
        kb.changelog_md = read(pb / "CHANGELOG.md")

        def yaml_or_error(p: Path) -> Any:
            try:
                return load_yaml_file(p)
            except Exception as exc:  # noqa: BLE001 - a half-written research file must not break loading
                kb.load_errors.append(f"{p.relative_to(folder).as_posix()}: {type(exc).__name__}: {exc}")
                return None

        dpath = folder / "defaults.yaml"
        if dpath.is_file():
            data = yaml_or_error(dpath)
            kb.defaults = data if isinstance(data, dict) else {}
            kb.locked_keys = frozenset(locked_keys_from_defaults(read(dpath), kb.defaults))

        for kind in ("good", "bad"):
            items = []
            for p in sorted((folder / "examples" / kind).glob("*.y*ml")):
                data = yaml_or_error(p)
                if isinstance(data, dict):
                    items.append({**data, "_file": p.relative_to(folder).as_posix()})
            kb.examples[kind] = items

        ts = folder / "testset"
        for p in sorted((ts / "cases").glob("*.y*ml")):
            data = yaml_or_error(p)
            rel = p.relative_to(folder).as_posix()
            if isinstance(data, dict):
                kb.cases.append({**data, "id": str(data.get("id") or p.stem), "_file": rel})
            else:
                kb.cases.append({"id": p.stem, "_file": rel, "_load_error": True})
        for name, attr in (("rubric.yaml", "rubric"), ("pass.yaml", "pass_rules")):
            if (ts / name).is_file():
                data = yaml_or_error(ts / name)
                setattr(kb, attr, data if isinstance(data, dict) else {})

        kb.content_hash = content_hash(folder)
        version = latest_changelog_version(kb.changelog_md)
        if version is None:
            v = kb.defaults.get("version") or kb.defaults.get("playbook_version")
            version = f"v{str(v).lstrip('v')}" if v else "v0"
        kb.version = version
        return kb

    # ---------------------------------------------------------------- lookups

    def rule(self, rule_id: str) -> Rule | None:
        return next((r for r in self.rules if r.id == rule_id), None)

    def is_locked_key(self, key: str) -> bool:
        return key_matches(key, self.locked_keys)

    def prompt_context(self, max_rules: int | None = None) -> str:
        """The rules formatted for a system prompt, each with its id so outputs can cite it."""
        rules = self.rules if max_rules is None else self.rules[: max(0, max_rules)]
        lines = [
            f"Playbook for agent '{self.agent}', version {self.version}.",
            "Every decision must cite the rule ids (e.g. [XX-001]) that drove it.",
            "LOCKED rules can never be broken or proposed for change. DEFAULT rules are followed unless you "
            "write a decision proposal; nothing non-default happens until a human approves it.",
            "",
        ]
        for r in rules:
            tag = "LOCKED" if r.locked else ("DEFAULT" if r.kind == "default" else "RULE")
            lines.append(f"[{r.id}] ({tag}) {r.name}")
            if r.rule:
                lines.append(f"  {r.rule}")
        if max_rules is not None and len(self.rules) > len(rules):
            lines.append(f"... {len(self.rules) - len(rules)} more rules not shown.")
        return "\n".join(lines).rstrip() + "\n"


def content_hash(folder: Path) -> str:
    """sha256 over every knowledge-base file (path + content, CRLF normalised); code files are excluded."""
    h = hashlib.sha256()
    files = sorted(
        p
        for p in folder.rglob("*")
        if p.is_file() and p.suffix.lower() in KB_SUFFIXES and "__pycache__" not in p.parts
    )
    for p in files:
        rel = p.relative_to(folder).as_posix()
        data = p.read_bytes().replace(b"\r\n", b"\n")
        h.update(rel.encode("utf-8") + b"\0" + hashlib.sha256(data).digest())
    return h.hexdigest()


# --------------------------------------------------------------------------------------------- versions in DB


def active_playbook_version(session: Session, agent: str) -> Any:
    from paralax.db.models import PlaybookVersion

    return session.scalars(
        select(PlaybookVersion)
        .where(PlaybookVersion.agent == agent, PlaybookVersion.status == "active")
        .order_by(PlaybookVersion.created_at.desc(), PlaybookVersion.id.desc())
        .limit(1)
    ).first()


_SOURCE_HEAD = re.compile(r"^#{2,4}\s+\[([A-Z]{1,3}\d{1,4})\]\s*(.+?)\s*$")


def parse_source_titles(markdown: str) -> dict[str, str]:
    """``### [S1] Loewenstein (1994), ...`` headings of a SOURCES.md, as {"S1": "Loewenstein (1994), ..."}."""
    out: dict[str, str] = {}
    for line in markdown.splitlines():
        m = _SOURCE_HEAD.match(line)
        if m and m.group(1) not in out:
            out[m.group(1)] = m.group(2)[:300]
    return out


def _snapshot(session: Session, kb: KnowledgeBase, playbook_version_id: str) -> None:
    """Keep this version's rules and source titles (agent trail): a rule shown for old work is the rule as it
    was then. Written once per version."""
    from paralax.db.models import PlaybookSnapshot

    if session.scalar(
        select(PlaybookSnapshot.id).where(PlaybookSnapshot.playbook_version_id == playbook_version_id)
    ):
        return
    rules = [
        {"id": r.id, "name": r.name, "rule": r.rule, "why": r.why, "source": r.source, "kind": r.kind}
        for r in kb.rules
    ]
    session.add(
        PlaybookSnapshot(
            playbook_version_id=playbook_version_id,
            agent=kb.agent,
            rules=rules,
            sources=parse_source_titles(kb.sources_md),
        )
    )
    session.flush()


def register_version(session: Session, kb: KnowledgeBase, clock: Clock) -> Any:
    """Idempotent by content hash. The registered version becomes the agent's active one (others retire)."""
    from paralax.db.events import record_event
    from paralax.db.models import PlaybookVersion

    rows = session.scalars(select(PlaybookVersion).where(PlaybookVersion.agent == kb.agent)).all()
    match = next((r for r in rows if r.content_hash == kb.content_hash), None)
    created = match is None
    if match is None:
        version = kb.version
        if any(r.version == version for r in rows):
            version = f"{kb.version}+{kb.content_hash[:8]}"
        match = PlaybookVersion(
            agent=kb.agent, version=version[:32], content_hash=kb.content_hash, status="active"
        )
        session.add(match)
    changed = created or match.status != "active"
    match.status = "active"
    for r in rows:
        if r is not match and r.status == "active":
            r.status = "retired"
    session.flush()
    _snapshot(session, kb, match.id)
    if changed:
        record_event(
            session,
            entity_type="playbook_version",
            entity_id=match.id,
            type="playbook.version_activated",
            actor_type="system",
            actor_id=kb.agent,
            payload={"agent": kb.agent, "version": match.version, "content_hash": kb.content_hash},
            clock=clock,
        )
    return match
