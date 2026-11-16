"""Channel Strategist improvements (14 Nov 2026): a one-channel brief reads as a decision, an honest
early read for small samples, and real results per channel."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from paralax.agents.channel_strategist import engine as en
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.db.models import Campaign, CampaignCompany, Company, Event, Lead, Message, Person
from paralax.services.channel_results import channel_results

_KB = KnowledgeBase.load("channel_strategist")
D = EffectiveDefaults(agent="channel_strategist", base=dict(_KB.defaults))
RANGE = {"low": 0.10, "base": 0.15, "high": 0.20}
NOW = datetime(2026, 11, 16, 9, 0, tzinfo=UTC)


def _person() -> en.PersonFacts:
    return en.PersonFacts(
        id="p1",
        details=[
            en.Detail(
                channel="whatsapp",
                state="verified",
                value="+971500000000",
                contact_point_id="cp1",
                publicly_listed=True,
                key="mobile_whatsapp_live",
            )
        ],
    )


def _plan(brief_channels: list[str] | None) -> dict:
    inputs = en.PlanInputs(switches={"whatsapp_cold_first_touch": True}, brief_channels=brief_channels)
    return en.plan_person(_person(), inputs, D)


# ---------------------------------------------------------------------------- one channel by the brief


def test_a_brief_with_one_channel_makes_the_single_channel_the_owners_choice() -> None:
    plan = _plan(["whatsapp"])
    assert plan["channels"] == ["whatsapp"]
    assert plan["single_channel_flag"] is True  # the locked flag and the Contact Finder ask are unchanged
    assert plan["single_channel_by_brief"] is True
    assert any(h["to"] == "contact_finder" for h in plan["handoffs"])
    assert any(
        r["rule_id"] == "CS-001" and "your choice, not a gap" in r["text"] for r in plan["reasons"]
    )


def test_a_single_channel_with_a_wider_brief_is_still_a_gap() -> None:
    plan = _plan(["whatsapp", "email"])  # email is allowed but nobody has a verified address
    assert plan["single_channel_flag"] is True and plan["single_channel_by_brief"] is False
    assert not any("your choice" in r["text"] for r in plan["reasons"])


def test_no_brief_channel_list_is_not_a_choice() -> None:
    assert _plan(None)["single_channel_by_brief"] is False


# ---------------------------------------------------------------------------- the early read


def test_too_few_people_say_so_and_nothing_else() -> None:
    r = en.early_read("whatsapp", 10, 1, RANGE, d=D)
    assert (r["stage"], r["status"]) == ("too_few", "not_enough_to_read")
    assert r["label"] == "Too few to read (n = 10)" and "20 more" in r["text"] and r["actions"] == []


@pytest.mark.parametrize(
    ("replied", "status"), [(2, "below_forecast"), (15, "consistent_with_forecast"), (40, "above_forecast")]
)
def test_an_early_read_is_labelled_and_never_proposes_a_replan(replied: int, status: str) -> None:
    r = en.early_read("whatsapp", 100, replied, RANGE, d=D)
    assert r["stage"] == "early_read" and r["status"] == status
    assert r["label"] == "Early read (n = 100)" and "no re-plan is proposed before 200" in r["text"]
    assert r["actions"] == ["watch"] and r["plan_changed"] is False and "proposal" not in r


def test_at_the_checkpoint_it_is_the_real_checkpoint() -> None:
    r = en.early_read("whatsapp", 300, 6, RANGE, d=D)
    assert r["stage"] == "checkpoint" and r["decision"] == "propose_replan"


# ---------------------------------------------------------------------------- real results


def _campaign_with_leads(session, n: int):
    camp = Campaign(name="t")
    session.add(camp)
    session.flush()
    co = Company(name="Dune Line Motors", country="AE")
    session.add(co)
    session.flush()
    cc = CampaignCompany(campaign_id=camp.id, company_id=co.id, status="qualified")
    session.add(cc)
    session.flush()
    leads = []
    for i in range(n):
        p = Person(company_id=co.id, full_name=f"Person {i}")
        session.add(p)
        session.flush()
        lead = Lead(campaign_id=camp.id, campaign_company_id=cc.id, person_id=p.id, state="contacted")
        session.add(lead)
        session.flush()
        leads.append(lead)
    return camp, leads


def _msg(session, lead, direction: str, *, channel="whatsapp", status="sent") -> Message:
    m = Message(
        lead_id=lead.id,
        channel=channel,
        direction=direction,
        status=status,
        sent_at=NOW if direction == "out" else None,
        received_at=NOW if direction == "in" else None,
    )
    session.add(m)
    session.flush()
    return m


def test_results_count_people_contacted_and_replies_not_test_sends(session) -> None:
    camp, leads = _campaign_with_leads(session, 5)
    real = leads[:3]
    for lead in real:
        _msg(session, lead, "out")
    _msg(session, real[0], "in")  # one real reply
    test_msg = _msg(session, leads[3], "out")  # sent to the owner's own phone in testing mode
    session.add(
        Event(
            entity_type="message",
            entity_id=test_msg.id,
            type="sandbox.redirected",
            actor_type="system",
            actor_id="sandbox",
            payload={"lead_id": leads[3].id},
            occurred_at=NOW,
        )
    )
    _msg(session, leads[3], "in")  # the owner answering their own test is not a prospect replying
    _msg(session, leads[4], "out", status="draft")  # never sent
    session.flush()

    rep = channel_results(session, camp.id)["channels"]["whatsapp"]
    assert (rep["people_contacted"], rep["replied"], rep["test_sends_not_counted"]) == (3, 1, 1)
    assert rep["read"]["stage"] == "too_few" and rep["read"]["label"] == "Too few to read (n = 3)"


def test_no_sends_means_no_channels(session) -> None:
    camp, _ = _campaign_with_leads(session, 2)
    assert channel_results(session, camp.id)["channels"] == {}
    assert session.scalars(select(Event)).all() == []
