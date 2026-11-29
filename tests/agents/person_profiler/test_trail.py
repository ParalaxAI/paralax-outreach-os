"""Agent trail: the Person Profiler records why it read a profile (the reading switch, PP-002), and each card
is an output based on the identity and hook rules and the stored facts its hooks cite (owner, 29 Nov 2026)."""

from __future__ import annotations

from sqlalchemy import select

from paralax.agents.knowledge import KnowledgeBase, register_version
from paralax.db.models import Person, TrailOutput, TrailStep
from paralax.services import trail
from paralax.services.trail import TrailAdapters, TrailRecorder
from tests.agents.person_profiler import world


def test_profile_reads_and_cards_carry_their_reasons(session, clock, monkeypatch) -> None:
    w = world.build(session, clock)
    pv = register_version(session, KnowledgeBase.load("person_profiler"), clock)
    rec = TrailRecorder(
        agent="person_profiler",
        clock=clock,
        campaign_id=w["campaign"].id,
        job_id="job-pp",
        company_id=w["cc"].company_id,
        playbook_version_id=pv.id,
    )
    real_ctx = world.ctx

    def traced_ctx(*a, **k):  # type: ignore[no-untyped-def]
        c = real_ctx(*a, **k)
        c.adapters = TrailAdapters(c.adapters, rec)
        c.trail = rec
        return c

    monkeypatch.setattr(world, "ctx", traced_ctx)
    li, _fake = world.reader(session, clock, w)
    world.run(session, clock, w, {"linkedin_profile": li})
    trail.write(session, rec)
    steps = session.scalars(select(TrailStep).order_by(TrailStep.seq)).all()
    reads = [s for s in steps if s.kind == "read"]
    assert reads and all(s.target == "a LinkedIn profile" for s in reads)
    assert all({"PP-002", "linkedin_profile_reading"} <= {c["ref"] for c in s.causes} for s in reads)
    outs = session.scalars(select(TrailOutput)).all()
    assert outs and all(o.output_type == "person_card" and session.get(Person, o.output_id) for o in outs)
    assert all({"PP-005", "PP-020", "PP-025"} <= {b["ref"] for b in o.based_on} for o in outs)
