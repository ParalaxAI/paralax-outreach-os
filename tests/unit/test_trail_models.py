"""Agent trail, task 1: playbook snapshots are written once per version (rules + source titles)."""

from __future__ import annotations

from sqlalchemy import select

from paralax.agents.knowledge import KnowledgeBase, parse_source_titles, register_version
from paralax.db.models import PlaybookSnapshot


def test_register_version_snapshots_rules_once(session, clock) -> None:
    kb = KnowledgeBase.load("copywriter")
    pv = register_version(session, kb, clock)
    register_version(session, kb, clock)
    snaps = session.scalars(select(PlaybookSnapshot)).all()
    assert len(snaps) == 1
    snap = snaps[0]
    assert snap.playbook_version_id == pv.id and snap.agent == "copywriter"
    assert "CW-011" in {r["id"] for r in snap.rules}
    assert snap.sources.get("S1", "").startswith("Loewenstein")


def test_parse_source_titles() -> None:
    md = "# Sources\n\n### [S1] First source\n- x\n### [S12] Twelfth\n#### [S1] duplicate ignored\n"
    assert parse_source_titles(md) == {"S1": "First source", "S12": "Twelfth"}
