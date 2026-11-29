"""Agent trail: the Buyer Mapper records why it read each page (read-only research from the strongest public
source), and each person it named is an output with the rules behind it (owner, 29 Nov 2026)."""

from __future__ import annotations

from sqlalchemy import select

from paralax.agents.buyer_mapper.persist import persist
from paralax.agents.knowledge import KnowledgeBase, register_version
from paralax.db.models import TrailOutput, TrailStep
from paralax.services import trail
from paralax.services.trail import TrailAdapters, TrailRecorder
from tests.agents.buyer_mapper import world


def test_reads_and_people_carry_their_reasons(session, clock, monkeypatch) -> None:
    w = world.build(session)
    pv = register_version(session, KnowledgeBase.load("buyer_mapper"), clock)
    rec = TrailRecorder(
        agent="buyer_mapper",
        clock=clock,
        campaign_id=w["campaign"].id,
        job_id="job-bm",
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
    t = world.tools(session, clock, w["campaign"].id)
    res = world.run(session, clock, w, t)
    stored = persist(session, res, campaign_id=w["campaign"].id, clock=clock)
    trail.write(session, rec, ref_map=stored["trail_refs"])
    steps = session.scalars(select(TrailStep).order_by(TrailStep.seq)).all()
    reads = [s for s in steps if s.kind == "read"]
    assert reads and all({"BM-015", "BM-017"} <= {c["ref"] for c in s.causes} for s in reads)
    outs = session.scalars(select(TrailOutput)).all()
    assert outs and all(o.output_type == "person" and o.output_id for o in outs)
    assert all({b["ref"] for b in o.based_on} == {"BM-004", "BM-012"} for o in outs)
