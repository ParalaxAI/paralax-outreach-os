"""Chat steering end to end (owner, 30 Nov 2026): the owner blocks a company's website while the campaign
runs. No agent reads it afterwards, and the trail shows each refusal with the owner's instruction as its
cause."""

from __future__ import annotations

from sqlalchemy import select

import paralax.training  # noqa: F401  (real modules first)
from paralax import demo_day2
from paralax.core.clock import FrozenClock
from paralax.db.models import TrailStep
from paralax.services import owner_notes, steering
from tests.e2e.test_whatsapp_campaign import (  # noqa: F401  (the fixture is used by name)
    _run_to_sample,
    _start,
    fakes,
)


def test_a_blocked_site_is_never_read_again(factory, fakes) -> None:  # noqa: F811
    clock = FrozenClock(demo_day2.START)
    admin_id, campaign_id = _start(factory, clock, held=False)
    host = "saqercars.example"  # a dealer in the Day-2 fixture world
    with factory() as s:
        note = owner_notes.add_note(
            s,
            text=f"Do not use {host}.",
            agent="proxy_researcher",
            campaign_id=campaign_id,
            user_id=None,
            source_message_id=None,
            clock=clock,
            kind="block_source",
            params={"host": host},
        )
        s.commit()
        note_id = note.id
    _run_to_sample(factory, clock, admin_id)
    with factory() as s:
        steps = s.scalars(select(TrailStep).where(TrailStep.campaign_id == campaign_id)).all()
        read = [x for x in steps if x.outcome == "done" and steering.host_matches(x.target, host)]
        refused = [x for x in steps if x.kind == "skip" and steering.host_matches(x.target, host)]
    assert read == []
    assert refused and all(any(c["ref"] == note_id for c in x.causes) for x in refused)
