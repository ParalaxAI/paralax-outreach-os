"""Agent trail: the Contact Finder records why it checked each detail (the person's channel plan, verified
contacts only), why it left a detail out (its rule), and each kept contact as an output (owner,
29 Nov 2026)."""

from __future__ import annotations

from sqlalchemy import select

from paralax.agents.contact_finder.persist import persist
from paralax.agents.knowledge import KnowledgeBase, register_version
from paralax.db.models import TrailOutput, TrailStep
from paralax.services import trail
from paralax.services.trail import TrailAdapters, TrailRecorder
from tests.agents.contact_finder import world


def test_checks_skips_and_contacts_carry_their_reasons(session, clock, monkeypatch) -> None:
    w = world.build(session)
    pv = register_version(session, KnowledgeBase.load("contact_finder"), clock)
    rec = TrailRecorder(
        agent="contact_finder",
        clock=clock,
        campaign_id=w["campaign"].id,
        job_id="job-cf",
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
    res = world.run(
        session,
        clock,
        w,
        world.fakes(
            clock, wa={world.WA_SITE: {"result": "found", "name": "Dune Line Motors", "is_business": True}}
        ),
    )
    stored = persist(session, res, campaign_id=w["campaign"].id, clock=clock)
    trail.write(session, rec, ref_map=stored["trail_refs"])
    steps = session.scalars(select(TrailStep).order_by(TrailStep.seq)).all()
    checks = [s for s in steps if s.kind == "check"]
    assert checks and all({"CF-003", "CF-001"} <= {c["ref"] for c in s.causes} for s in checks)
    assert all("@" not in s.target for s in checks)  # email addresses are shown as their domain only
    skips = [s for s in steps if s.kind == "skip"]
    assert all(len(s.causes) == 1 and s.causes[0]["type"] == "rule" for s in skips)
    outs = session.scalars(select(TrailOutput)).all()
    assert outs and all(o.output_type == "contact_point" and o.output_id for o in outs)
