"""Owner note 2026-11-09: the sender name and signature come from the approved brief, never a placeholder.
The brief's sender wins over the job input and the campaign owner's name; an email ends with the brief's
signature exactly once; a signature with a link, domain or email address is refused (message 1 has no links).
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from paralax.db.models import Brief
from paralax.domain.optout import OPT_OUT_LINE_EN
from paralax.llm import FakeLLM
from paralax.services.campaigns import brief_hash, create_campaign, submit_brief
from paralax.web.auth import create_user
from tests.agents.copywriter.helpers import acme_draft, acme_input, add_peer_finding, run
from tests.guardrails.builders import build_world

SIGNATURE = "Ronit Pahuja\nPartner, Paralax"


@pytest.fixture
def world(session, clock):
    w = build_world(session, clock)
    w.peer = add_peer_finding(w)
    brief = session.get(Brief, w.campaign.approved_brief_id)
    brief.sender_name, brief.sender_company, brief.sender_signature = "Ronit", "Paralax", SIGNATURE
    session.flush()
    return w


def _write(world, clock, **kw):
    llm = FakeLLM({"copywriter.write": acme_draft(world.finding.id)})
    return run(
        llm, acme_input(world, **kw), session=world.session, clock=clock, campaign_id=world.campaign.id
    ).output


def test_email_ends_with_the_brief_signature_once(world, clock) -> None:
    out = _write(world, clock)
    assert out["decision"] == "write", out.get("reasons")
    body = out["message"]["body"]
    assert body.endswith(SIGNATURE + "\n" + OPT_OUT_LINE_EN)
    assert "Ronit, Paralax" not in body  # the writer's short sign-off is replaced, not doubled
    assert body.count("Partner, Paralax") == 1


def test_brief_sender_wins_over_job_input_placeholder(world, clock) -> None:
    out = _write(world, clock, sender={"name": "Demo"})
    assert out["decision"] == "write", out.get("reasons")
    assert out["message"]["sender_name"] == "Ronit"
    assert "Demo" not in out["message"]["body"]


def test_without_a_signature_the_short_sign_off_stays(world, clock, session) -> None:
    session.get(Brief, world.campaign.approved_brief_id).sender_signature = ""
    session.flush()
    out = _write(world, clock)
    assert out["message"]["body"].endswith("Ronit, Paralax\n" + OPT_OUT_LINE_EN)


@pytest.fixture
def owner(session):
    return create_user(session, "Ada Owner", "ada@paralax.test", "password-123", role="admin")


GOOD = {
    "direction": "Dealers lose leads because WhatsApp enquiries wait hours for a reply",
    "offer": "WhatsApp lead-handling system: first reply in under 2 minutes, 24 hours a day",
    "geography": "UAE",
    "goal_number": "10",
    "goal_metric": "meetings booked",
    "goal_date": "2026-12-15",
    "limits": {"channels_allowed": ["email"], "languages": ["en"]},
}


def test_submit_brief_stores_the_sender_and_hashes_it(session, owner, clock) -> None:
    camp = create_campaign(session, name="Sender test", owner_user_id=owner.id, clock=clock)
    b1 = submit_brief(
        session,
        camp,
        **GOOD,
        sender_name=" Ali ",
        sender_signature="Ali Khan  \nPartner, Paralax",
        user_id=owner.id,
        clock=clock,
    )
    assert (b1.sender_name, b1.sender_company, b1.sender_signature) == (
        "Ali",
        "Paralax AI",  # the default company since 10 Nov
        "Ali Khan\nPartner, Paralax",
    )
    b2 = submit_brief(session, camp, **GOOD, sender_name="Sara", user_id=owner.id, clock=clock)
    assert b1.content_hash != b2.content_hash  # changing who writes needs a fresh approval
    assert b2.content_hash == brief_hash(b2)


@pytest.mark.parametrize(
    "signature",
    [
        "Ali\nhttps://paralax.ae",
        "Ali\nwww.paralax.ae",
        "Ali | paralax.ae",
        "Ali\nali@paralax.ae",
    ],
)
def test_signature_with_a_link_is_refused(session, owner, clock, signature) -> None:
    camp = create_campaign(session, name="Sig test", owner_user_id=owner.id, clock=clock)
    with pytest.raises(ValueError, match="link"):
        submit_brief(session, camp, **GOOD, sender_signature=signature, user_id=owner.id, clock=clock)
    assert session.scalars(select(Brief).where(Brief.campaign_id == camp.id)).all() == []
