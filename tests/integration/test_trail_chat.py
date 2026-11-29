"""Agent trail, task 9: "Tell <agent> something about this" opens the chat about one company; the message
says which company, and the reply sees what the agent did there and why, from the trail only."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from paralax.db.models import Job, TrailStep
from paralax.services import agent_chat
from tests.integration.test_agent_chat import _campaign, _company


def test_message_about_a_company_carries_its_trail(session, clock) -> None:
    camp = _campaign(session)
    co = _company(session, camp, "Atlantis The Palm")
    session.add(
        TrailStep(
            job_id="j",
            agent="proxy_researcher",
            campaign_id=camp.id,
            company_id=co.id,
            seq=1,
            at=clock.now(),
            kind="read",
            target="https://www.booking.com/hotel/atlantis",
            causes=[{"type": "rule", "ref": "PR-014"}],
        )
    )
    session.flush()
    msg = agent_chat.post_owner_message(
        session,
        agent="proxy_researcher",
        campaign_id=camp.id,
        body="don't use booking.com here, use their own site",
        user_id=None,
        clock=clock,
        about_company_id=co.id,
    )
    assert msg.body.startswith("About Atlantis The Palm: ")
    job = session.scalars(select(Job).where(Job.kind == "chat.reply")).one()
    assert job.payload == {"message_id": msg.id, "about_company_id": co.id}
    ctx = agent_chat.reply_context(session, msg, co.id)
    facts = ctx["the_owner_is_asking_about"]
    assert facts["company"] == "Atlantis The Palm"
    assert any(
        "booking.com/hotel/atlantis" in s and "why: rule PR-014" in s for s in facts["what_you_did_there"]
    )


def test_a_company_outside_the_campaign_is_refused(session, clock) -> None:
    camp, other = _campaign(session), _campaign(session, "Other")
    co = _company(session, other, "Elsewhere Motors")
    with pytest.raises(agent_chat.ChatError):
        agent_chat.post_owner_message(
            session,
            agent="qualifier",
            campaign_id=camp.id,
            body="x",
            user_id=None,
            clock=clock,
            about_company_id=co.id,
        )
