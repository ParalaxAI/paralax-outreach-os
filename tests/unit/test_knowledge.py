from __future__ import annotations

from pathlib import Path

import pytest

from paralax.agents.knowledge import (
    AGENTS_ROOT,
    KnowledgeBase,
    KnowledgeBaseNotFound,
    content_hash,
    key_matches,
    latest_changelog_version,
    load_yaml,
    locked_keys_from_defaults,
    parse_rules,
    register_version,
)
from paralax.db.models import PlaybookVersion

PLAYBOOK = """\
# Tester playbook · v1.1

Intro text that is not a rule.

## 1. First section

### TS-001 · Facts come only from the record
- Rule: Use only recorded facts.
  If a field is empty, cut the line.
- Why: Invented facts destroy trust.
- Source: [S1] SOP §9.
- Check: deterministic: `no_empty_fields`, `numbers_traced`; judge: evidence use.
- Example: no hook -> no personal line.
- Default or locked: locked (Gate 6)

### TS-002 - Keep it short
- Rule: Stay under the word limit.
- Why: Phones.
- Source: [S2]
- Check: deterministic: `max_words`
- Default or locked: default

## 2. Next section

Free text between sections.

### TS-003 · Unclassified
- Rule: Something.
"""

DEFAULTS = """\
version: v1.1
content:
  max_words:
    email: 80          # TS-002
    chat: 60
  single_question: true
evidence:
  stale_after_days: 45   # policy value; the check itself is locked elsewhere
safety:
  never_do_x: true       # TS-001 LOCKED
  list_rule:             # TS-009 (locked list; additions via proposal)
    - a
    - b
stop_rule:
  locked: true
  after_messages: 3
locked_reference:
  no_links_first_touch: true
"""

CHANGELOG = """\
# Changelog

## v1.0 · 1 Nov 2026
- first

## v1.10 · 8 Nov 2026
- later

## v1.2 · 5 Nov 2026
"""


def write_kb(root: Path, agent: str = "tester") -> Path:
    folder = root / agent
    (folder / "playbook").mkdir(parents=True)
    (folder / "playbook" / "PLAYBOOK.md").write_text(PLAYBOOK, encoding="utf-8")
    (folder / "playbook" / "EXTRA.md").write_text(
        "### TX-001 · Extra rule\n- Rule: More.\n", encoding="utf-8"
    )
    (folder / "playbook" / "SOURCES.md").write_text("[S1] SOP\n", encoding="utf-8")
    (folder / "playbook" / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8")
    (folder / "defaults.yaml").write_text(DEFAULTS, encoding="utf-8")
    (folder / "examples" / "good").mkdir(parents=True)
    (folder / "examples" / "good" / "g1.yaml").write_text("id: g1\nwhy: good\n", encoding="utf-8")
    (folder / "testset" / "cases").mkdir(parents=True)
    (folder / "testset" / "cases" / "c1.yaml").write_text("id: c1\ninput: {a: 1}\n", encoding="utf-8")
    (folder / "testset" / "cases" / "c2.yaml").write_text("input: {a: [1, 2\n", encoding="utf-8")  # broken
    (folder / "testset" / "rubric.yaml").write_text("criteria:\n  - id: clarity\n", encoding="utf-8")
    (folder / "testset" / "pass.yaml").write_text("judge: {mean_required: 4.0}\n", encoding="utf-8")
    (folder / "agent.py").write_text("# code is not part of the playbook hash\n", encoding="utf-8")
    return folder


def test_rule_parser_reads_blocks_fields_and_kinds() -> None:
    rules = parse_rules(PLAYBOOK, file="playbook/PLAYBOOK.md")
    assert [r.id for r in rules] == ["TS-001", "TS-002", "TS-003"]
    r1, r2, r3 = rules
    assert r1.name == "Facts come only from the record"
    assert r1.rule == "Use only recorded facts. If a field is empty, cut the line."
    assert r1.why == "Invented facts destroy trust."
    assert r1.source == "[S1] SOP §9."
    assert r1.kind == "locked" and r1.locked
    assert r1.check_names == ("no_empty_fields", "numbers_traced")
    assert r1.example.startswith("no hook")
    assert r2.name == "Keep it short" and r2.kind == "default" and not r2.locked
    assert r3.kind == "unknown"
    assert "Free text" not in r2.check  # a heading closes the block


def test_parser_reads_the_real_copywriter_playbook() -> None:
    kb = KnowledgeBase.load("copywriter")
    cw021 = kb.rule("CW-021")
    assert cw021 is not None and cw021.locked
    assert "no_links_first_touch" in cw021.check_names
    assert all(r.kind in ("locked", "default") for r in kb.rules if r.file == "playbook/PLAYBOOK.md")


def test_locked_keys_from_defaults() -> None:
    locked = locked_keys_from_defaults(DEFAULTS, load_yaml(DEFAULTS))
    assert "safety.never_do_x" in locked
    assert "safety.list_rule" in locked
    assert "stop_rule" in locked
    assert "locked_reference.no_links_first_touch" in locked and "no_links_first_touch" in locked
    assert "evidence.stale_after_days" not in locked  # lowercase prose "locked" is not a marker
    assert "content.max_words.email" not in locked
    assert key_matches("stop_rule.after_messages", locked)
    assert key_matches("x.y", ["x.*"]) and key_matches("x", ["x.*"]) and not key_matches("xy", ["x"])


def test_changelog_version_is_the_highest() -> None:
    assert latest_changelog_version(CHANGELOG) == "v1.10"
    assert latest_changelog_version("no versions here") is None


def test_load_fixture_kb(tmp_path: Path) -> None:
    write_kb(tmp_path)
    kb = KnowledgeBase.load("tester", tmp_path)
    assert [r.id for r in kb.rules] == ["TS-001", "TS-002", "TS-003", "TX-001"]  # PLAYBOOK.md first
    assert kb.version == "v1.10"
    assert kb.defaults["content"]["max_words"]["email"] == 80
    assert kb.is_locked_key("safety.never_do_x") and not kb.is_locked_key("content.max_words.email")
    assert [e["id"] for e in kb.examples["good"]] == ["g1"] and kb.examples["bad"] == []
    assert [c["id"] for c in kb.cases] == ["c1", "c2"]
    assert kb.cases[1].get("_load_error") is True
    assert any("c2.yaml" in e for e in kb.load_errors)
    assert kb.rubric["criteria"][0]["id"] == "clarity"
    assert kb.pass_rules["judge"]["mean_required"] == 4.0
    assert kb.sources_md.startswith("[S1]")


def test_missing_kb_raises(tmp_path: Path) -> None:
    with pytest.raises(KnowledgeBaseNotFound):
        KnowledgeBase.load("nobody", tmp_path)


def test_content_hash_covers_kb_files_only(tmp_path: Path) -> None:
    folder = write_kb(tmp_path)
    h1 = content_hash(folder)
    (folder / "agent.py").write_text("changed = True\n", encoding="utf-8")
    assert content_hash(folder) == h1  # code is not playbook content
    pb = folder / "playbook" / "PLAYBOOK.md"
    pb.write_bytes(PLAYBOOK.replace("\n", "\r\n").encode("utf-8"))
    assert content_hash(folder) == h1  # CRLF checkouts hash the same
    pb.write_text(PLAYBOOK + "\n### TS-004 · New\n- Rule: x\n", encoding="utf-8")
    assert content_hash(folder) != h1


def test_prompt_context_cites_rule_ids(tmp_path: Path) -> None:
    write_kb(tmp_path)
    kb = KnowledgeBase.load("tester", tmp_path)
    text = kb.prompt_context()
    assert "[TS-001] (LOCKED) Facts come only from the record" in text
    assert "[TS-002] (DEFAULT) Keep it short" in text
    assert "Use only recorded facts." in text
    short = kb.prompt_context(max_rules=1)
    assert "[TS-002]" not in short and "3 more rules not shown" in short


def test_register_version_idempotent_and_activates(session, clock, tmp_path: Path) -> None:
    folder = write_kb(tmp_path)
    kb = KnowledgeBase.load("tester", tmp_path)
    v1 = register_version(session, kb, clock)
    assert register_version(session, kb, clock).id == v1.id
    assert (v1.version, v1.status) == ("v1.10", "active")

    (folder / "playbook" / "PLAYBOOK.md").write_text(PLAYBOOK + "\n### TS-009 · More\n", encoding="utf-8")
    kb2 = KnowledgeBase.load("tester", tmp_path)
    v2 = register_version(session, kb2, clock)
    assert v2.id != v1.id and v2.version.startswith("v1.10+") and v2.status == "active"
    assert v1.status == "retired"

    v1_again = register_version(session, kb, clock)  # content rolled back: the old row is active again
    assert v1_again.id == v1.id and v1.status == "active" and v2.status == "retired"
    assert session.query(PlaybookVersion).count() == 2


@pytest.mark.parametrize(
    "agent", ["copywriter", "market_mapper", "proxy_researcher", "qualifier", "report_builder"]
)
def test_real_knowledge_bases_load(agent: str) -> None:
    if not (AGENTS_ROOT / agent).is_dir():
        pytest.skip(f"{agent} knowledge base not written yet")
    kb = KnowledgeBase.load(agent)
    assert kb.content_hash and kb.version.startswith("v")
    assert kb.load_errors == []
