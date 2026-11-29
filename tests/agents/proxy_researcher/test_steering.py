"""Chat steering in the Proxy Researcher: a page the owner named is read for that company (the instruction is
its cause in the trail), and a method switched off is not run (owner, 30 Nov 2026)."""

from __future__ import annotations

from sqlalchemy import select

from paralax.agents.proxy_researcher.agent import ProxyResearcher
from paralax.db.models import OwnerNote
from paralax.services.trail import TrailAdapters, TrailRecorder
from tests.agents.proxy_researcher.world import build_world

AGENT = "proxy_researcher"


def _run(w, inp=None):  # type: ignore[no-untyped-def]
    ctx = w.ctx(AGENT)
    rec = TrailRecorder(agent=AGENT, clock=w.clock, campaign_id=w.campaign.id, company_id=w.ccs[0].company_id)
    ctx.adapters = TrailAdapters(ctx.adapters, rec)
    ctx.trail = rec
    out = ProxyResearcher().run(ctx, {"campaign_company_id": w.ccs[0].id, **(inp or {})})
    return out, rec


def _rule(w, kind, params):  # type: ignore[no-untyped-def]
    n = OwnerNote(agent=AGENT, campaign_id=w.campaign.id, text="x", kind=kind, params=params)
    w.session.add(n)
    w.session.flush()
    return n


def test_the_page_the_owner_named_is_read_with_the_instruction_as_cause(session, clock) -> None:
    w = build_world(session, clock)
    co = w.companies[0]
    url = (co.website or "https://example.ae").rstrip("/") + "/page-the-owner-chose"
    note = _rule(w, "use_source", {"url": url, "company_id": co.id})
    _, rec = _run(w, {"methods": ["website_check"]})
    reads = [s for s in rec.steps if s.target.startswith(url)]
    assert reads and all(any(c.ref == note.id for c in s.causes) for s in reads)


def test_a_method_switched_off_is_not_run(session, clock) -> None:
    w = build_world(session, clock)
    note = _rule(w, "method_off", {"method": "google_reviews"})
    out, rec = _run(w)
    assert "google_reviews" not in out.output["methods"]["run"]
    skip = next(s for s in rec.steps if s.kind == "skip" and "google reviews" in s.target)
    assert [c.ref for c in skip.causes] == [note.id]
    assert session.scalars(select(OwnerNote)).one().status == "active"
