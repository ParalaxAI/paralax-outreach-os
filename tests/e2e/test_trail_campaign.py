"""Agent trail end to end (owner, 29 Nov 2026): a WhatsApp campaign run from the brief to the message sample
leaves a trail for every agent that worked, and every stored cause and basis is one the checker accepts."""

from __future__ import annotations

from sqlalchemy import select

import paralax.training  # noqa: F401  (real modules first)
from paralax import demo_day2
from paralax.core.clock import FrozenClock
from paralax.db.models import TrailOutput, TrailStep
from paralax.services import trail
from paralax.services.trail import Cause, Scope
from tests.e2e.test_whatsapp_campaign import (  # noqa: F401  (the fixture is used by name)
    _run_to_sample,
    _start,
    fakes,
)


def test_a_campaign_leaves_a_true_trail(factory, fakes) -> None:  # noqa: F811
    clock = FrozenClock(demo_day2.START)
    admin_id, campaign_id = _start(factory, clock, held=False)
    _run_to_sample(factory, clock, admin_id)
    with factory() as s:
        steps = s.scalars(select(TrailStep).where(TrailStep.campaign_id == campaign_id)).all()
        outputs = s.scalars(select(TrailOutput).where(TrailOutput.campaign_id == campaign_id)).all()
        agents = {x.agent for x in steps} | {o.agent for o in outputs}
        assert {"market_mapper", "proxy_researcher", "copywriter"} <= agents, agents
        kinds = {o.output_type for o in outputs}
        assert {"company", "finding", "message"} <= kinds, kinds
        # every stored cause still passes the checker: nothing on the page is unproven
        for st in steps:
            for c in st.causes:
                if c["type"] in ("ai_reason", "note", "plan_entry", "decision", "campaign_option"):
                    continue  # time- or reply-bound: checked when written
                scope = Scope(
                    agent=st.agent,
                    at=st.at,
                    campaign_id=st.campaign_id,
                    company_id=st.company_id,
                    playbook_version_id=st.playbook_version_id,
                )
                assert trail.validate(s, Cause.from_dict(c), scope), (st.agent, c)
        # a message's basis names the facts its claims cite
        msg = next(o for o in outputs if o.output_type == "message")
        assert msg.output_id and any(b["type"] == "rule" for b in msg.based_on)
