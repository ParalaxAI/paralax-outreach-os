"""Copywriter improvements (14 Nov 2026): examples and a quality bar in the prompt, a company contact gets a
real first message, the last rewrite gets the exact facts, a note's length is spelled out, how templated a
message is, and which checks make it rewrite or give up."""

from __future__ import annotations

from types import SimpleNamespace

from paralax.agents.copywriter import writer
from paralax.agents.copywriter.information import PEERS_ID, STEPS, build_brief
from paralax.agents.copywriter.quality import template_signal
from paralax.agents.knowledge import KnowledgeBase
from paralax.db.models import Campaign, CampaignCompany, Company, DecisionLog, Lead, Message, Person
from paralax.services.copywriter_failures import copywriter_failures
from tests.agents.copywriter.helpers import NOW, case_input, defaults

KB = KnowledgeBase.load("copywriter")
D = defaults()
TEMPLATE = (
    "Hi {p}, Ali from Paralax. We measured first reply times at 115 UAE used-car dealers, {c} included. "
    "Would you like to see where {c} ranks?"
)


def _brief(case: str):
    return build_brief(case_input(case), defaults=D, now=NOW)


# ---------------------------------------------------------------------------- the prompt


def test_the_prompt_has_a_quality_bar_and_good_examples_for_the_step() -> None:
    prompt = writer.build_system_prompt(KB, D, _brief("cw-001"))  # a WhatsApp jab 1
    assert "Quality bar" in prompt and "one person writing to one person" in prompt
    assert "Examples of good messages for this step and channel" in prompt
    shown = prompt.split("Examples of good messages")[1].split("Step:")[0]
    assert "Reply STOP" not in shown  # the opt-out line is added by code, never part of an example


def test_examples_never_show_a_pass_it_on_ask() -> None:
    for case in ("cw-001", "cw-003", "cw-009"):
        section = writer.examples_section(KB, _brief(case), limit=10).lower()
        assert "pass this" not in section and "whoever handles" not in section


def test_a_company_contact_is_not_asked_to_pass_the_message_on() -> None:
    brief = _brief("cw-009")  # an info@ inbox
    assert brief.is_company_contact
    rule = writer.build_system_prompt(KB, D, brief).split("[CW-008]")[1].split("[CW-009]")[0]
    assert "Do NOT ask them to pass the message on" in rule
    example = next(r.example for r in KB.rules if r.id == "CW-008")
    assert "Would you like to see where" in example and "pass this" not in example.lower()


def test_the_last_rewrite_gets_the_exact_facts_it_may_cite() -> None:
    brief = _brief("cw-001")
    brief.peers = SimpleNamespace(value=115)
    table = writer.claims_table(brief)
    assert table.startswith("FINAL ATTEMPT")
    assert f"fact_id '{brief.proof.id}'" in table and f"fact_id '{PEERS_ID}': 115" in table
    assert "Use no other number" in table


def test_a_too_long_note_gets_its_real_count() -> None:
    note = "x" * 190 + "\nReply STOP to opt out."  # a LinkedIn connection note
    hint = writer.note_length_hint(_brief("cw-007"), note)
    assert "your note is 190 characters" in hint and "may be 200 characters" in hint
    assert "Cut " in hint and "drop a clause, not the question" in hint


# ---------------------------------------------------------------------------- how templated


def _world(session):
    camp = Campaign(name="t")
    session.add(camp)
    session.flush()
    out = []
    for name, person in (
        ("Alpha Motors", "Omar Saleh"),
        ("Beta Motors", "Sara Noor"),
        ("Gamma Motors", "Khalid Aziz"),
        ("Delta Motors", "Lina Haddad"),
    ):
        co = Company(name=name, country="AE")
        session.add(co)
        session.flush()
        cc = CampaignCompany(campaign_id=camp.id, company_id=co.id, status="qualified")
        session.add(cc)
        session.flush()
        p = Person(company_id=co.id, full_name=person)
        session.add(p)
        session.flush()
        lead = Lead(campaign_id=camp.id, campaign_company_id=cc.id, person_id=p.id, state="new")
        session.add(lead)
        session.flush()
        out.append((lead, name, person))
    return camp, out


def _msg(session, lead, body: str, *, step: str = "jab1", channel: str = "whatsapp") -> None:
    session.add(
        Message(
            lead_id=lead.id,
            channel=channel,
            direction="out",
            sequence_step=STEPS.index(step),
            body=body,
            status="draft",
        )
    )
    session.flush()


def _signal(session, lead, body: str, names: list[str]):
    return template_signal(
        session, lead_id=lead.id, step_index=0, gate_channel="whatsapp", body=body, own_names=names
    )


def test_the_same_message_to_everyone_is_flagged_as_a_template(session) -> None:
    _, leads = _world(session)
    (a, an, ap), (b, bn, bp), (c, cn, cp), (d, dn, dp) = leads
    _msg(session, a, TEMPLATE.format(p=ap, c=an) + "\nReply STOP to opt out.")
    _msg(session, b, TEMPLATE.format(p=bp, c=bn))
    two = _signal(session, d, TEMPLATE.format(p=dp, c=dn), [dn, dp])
    assert two["compared"] == 2 and two["max_similarity"] == 1.0 and two["near_copies"] == 2
    assert two["template_like"] is False  # two near-copies are not yet a template; three are
    _msg(session, c, TEMPLATE.format(p=cp, c=cn))
    three = _signal(session, d, TEMPLATE.format(p=dp, c=dn), [dn, dp])
    assert three["near_copies"] == 3 and three["template_like"] is True


def test_a_message_with_something_of_its_own_is_not_close_to_the_others(session) -> None:
    _, leads = _world(session)
    (a, an, ap), (b, bn, bp), (c, cn, cp), _ = leads
    _msg(session, a, TEMPLATE.format(p=ap, c=an))
    _msg(session, b, TEMPLATE.format(p=bp, c=bn))
    body = "Saw the second showroom opening in Al Quoz last week. We timed enquiry replies across Dubai."
    sig = _signal(session, c, body, [cn, cp])
    assert sig["max_similarity"] < 0.5 and sig["near_copies"] == 0


def test_only_the_same_step_and_channel_are_compared(session) -> None:
    _, leads = _world(session)
    (a, an, ap), (b, bn, _bp), _, _ = leads
    _msg(session, a, TEMPLATE.format(p=ap, c=an), step="jab1", channel="email")  # another channel
    _msg(session, a, TEMPLATE.format(p=ap, c=an), step="jab2_report", channel="whatsapp")  # another step
    sig = _signal(session, b, TEMPLATE.format(p="Sara", c=bn), [bn])
    assert sig["compared"] == 0 and sig["template_like"] is False


# ---------------------------------------------------------------------------- why it fails


def _written(lead, first_failures: list[str]) -> Message:
    return Message(
        lead_id=lead.id,
        channel="whatsapp",
        direction="out",
        body="x",
        status="draft",
        gate_results={
            "copywriter": {
                "self_check": {
                    "passed": True,
                    "attempts": 1 + bool(first_failures),
                    "first_failures": first_failures,
                }
            }
        },
    )


def test_failures_are_counted_by_check_on_both_paths(session) -> None:
    camp, leads = _world(session)
    (a, _, _), (b, _, _), (c, _, _), _ = leads
    session.add_all(
        [_written(a, ["evidence:unsupported_number:3", "copy:note_too_long"]), _written(b, [])]
    )
    session.add(
        DecisionLog(
            agent="copywriter",
            campaign_id=camp.id,
            lead_id=c.id,
            choice="escalate",
            reasoning="self_check_failed: evidence:unsupported_number:40; copy:note_too_long",
        )
    )
    session.flush()
    rep = copywriter_failures(session, camp.id)
    assert (rep["written"], rep["needed_a_rewrite"], rep["escalated"], rep["drafted"]) == (2, 1, 1, 3)
    assert rep["escalated_share"] == 0.333
    assert rep["rewrite_reasons"] == {"evidence:unsupported_number": 1, "copy:note_too_long": 1}
    assert rep["escalation_reasons"] == {"evidence:unsupported_number": 1, "copy:note_too_long": 1}
