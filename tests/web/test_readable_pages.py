"""Approval pages and the lead timeline are readable: plain words, evidence, ids only inside <details>."""

from __future__ import annotations

import html
import re

from sqlalchemy import func, select

from paralax.db.events import record_event, transition_lead
from paralax.db.models import Approval, Decision, Event, Finding, Message
from paralax.services.batches import request_sample_approval
from paralax.services.campaigns import brief_content
from paralax.services.target_lists import request_target_list_approval
from paralax.web.timeline import UUID_RE, humanize_timeline
from tests.guardrails.builders import OFFER_CLAIM, PROSPECT_CLAIM, build_world


def visible_text(page: str) -> str:
    """What a reader sees with every <details> closed: no tags, no attributes, no disclosure contents."""
    body = re.split(r"<main\b[^>]*>", page, maxsplit=1)[-1]
    body = re.sub(r"<details\b.*?</details>", " ", body, flags=re.S)
    body = re.sub(r"<[^>]+>", " ", body)
    return " ".join(html.unescape(body).split())


def assert_no_ids(page: str) -> None:
    text = visible_text(page)
    found = UUID_RE.findall(text)
    assert not found, f"ids visible outside <details>: {found[:3]} in …{text[:300]}…"


def _event_count(factory) -> int:  # type: ignore[no-untyped-def]
    with factory() as s:
        return int(s.scalar(select(func.count(Event.id))) or 0)


def _world(factory, clock):  # type: ignore[no-untyped-def]
    s = factory()
    w = build_world(s, clock)
    w.finding.source_url = "https://acmemotors.ae/whatsapp-test"
    return s, w


# ------------------------------------------------------------------------------------------ approvals


def test_target_list_shows_priority_reasons_and_sources(member_client, factory, clock) -> None:
    s, w = _world(factory, clock)
    size = w.add_finding(
        kind="public_fact",
        method="website_check",
        metric_key="qualifier.branch_count",
        value_num=3,
        unit="branch_count",
        text="We run 3 branches across Dubai and Sharjah.",
        source_url="https://acmemotors.ae/about",
    )
    w.cc.scores = {
        "size": {"value": 2, "finding_ids": [size.id], "how_judged": "X1 against thresholds (QL-010)"},
        "hard_intent": {"value": 0, "finding_ids": [], "how_judged": ""},
        "soft_intent": {"value": 2, "finding_ids": [w.finding.id], "how_judged": "model dependence: W1"},
        "rank": 1,
    }
    w.cc.in_approved_target_list = False
    w.other_cc.in_approved_target_list = False
    request_target_list_approval(
        s,
        campaign_id=w.campaign.id,
        campaign_company_ids=[w.cc.id, w.other_cc.id],
        requested_by="pipeline",
        clock=clock,
    )
    s.commit()
    s.close()

    page = member_client.get("/approvals?kind=target_list").text
    text = visible_text(page)
    assert "P1" in text and "P2" in text
    assert text.index("Acme Motors LLC") < text.index("Zenith Autos")  # P1 group first
    assert "We run 3 branches across Dubai and Sharjah." in text
    assert "First human reply to a WhatsApp enquiry took 126 minutes" in text
    assert (
        'href="https://acmemotors.ae/about"' in page and 'href="https://acmemotors.ae/whatsapp-test"' in page
    )
    assert "Not scored by the Qualifier yet." in text  # Zenith has no scores
    assert "<details" in page and "snapshot" in page.lower()
    assert_no_ids(page)


def test_message_sample_shows_finding_per_claim_and_gate_results(member_client, factory, clock) -> None:
    s, w = _world(factory, clock)
    w.batch.status = "drafting"
    w.message.status = "checked"
    approval = request_sample_approval(s, w.batch, requested_by="pipeline", clock=clock)
    s.commit()
    message_id, approval_id = w.message.id, approval.id
    s.close()

    page = member_client.get("/approvals?kind=message_sample").text
    text = visible_text(page)
    assert "Acme Motors: WhatsApp reply time" in text  # subject
    assert "we mystery-shopped Acme Motors last week" in text  # body
    assert PROSPECT_CLAIM in text and OFFER_CLAIM in text
    assert "First human reply to a WhatsApp enquiry took 126 minutes" in text  # the finding behind the claim
    assert "from the approved offer" in text
    assert "observed 6 Nov 2026" in text and 'href="https://acmemotors.ae/whatsapp-test"' in page
    assert "All 9 send gates pass" in text
    assert "the batch is released when you approve this sample" in text
    assert f'action="/approvals/{approval_id}"' in page
    assert_no_ids(page)
    with factory() as s2:
        m = s2.get(Message, message_id)
        assert m.status == "in_sample" and "checked" not in (m.gate_results or {})


def test_message_sample_block_in_plain_words(member_client, factory, clock) -> None:
    s, w = _world(factory, clock)
    w.batch.status = "drafting"
    w.brief.limits = {**w.brief.limits, "channels_allowed": ["whatsapp"]}
    request_sample_approval(s, w.batch, requested_by="pipeline", clock=clock)
    s.commit()
    s.close()
    text = visible_text(member_client.get("/approvals?kind=message_sample").text)
    assert "Do-not-contact check: channel not allowed by the brief" in text
    assert "All 9 send gates pass" not in text


def test_get_of_sample_page_writes_nothing(member_client, factory, clock) -> None:
    s, w = _world(factory, clock)
    w.batch.status = "drafting"
    w.brief.limits = {**w.brief.limits, "channels_allowed": ["whatsapp"]}  # a block would write gate.blocked
    request_sample_approval(s, w.batch, requested_by="pipeline", clock=clock)
    s.commit()
    message_id = w.message.id
    before_status, before_results = w.message.status, dict(w.message.gate_results or {})
    s.close()

    before = _event_count(factory)
    for _ in range(2):
        assert member_client.get("/approvals?kind=message_sample").status_code == 200
    assert _event_count(factory) == before
    with factory() as s2:
        m = s2.get(Message, message_id)
        assert m.status == before_status and (m.gate_results or {}) == before_results
        assert s2.scalars(select(Event).where(Event.type == "gate.blocked")).all() == []


def test_decision_and_brief_approvals_are_readable(member_client, factory, clock) -> None:
    s, w = _world(factory, clock)
    proof = w.add_finding(text="Portal leads wait 3 hours for a call-back", source_url="https://example.ae/p")
    d = Decision(
        agent="market_mapper",
        campaign_id=w.campaign.id,
        scope_type="campaign",
        scope_ref={"campaign_id": w.campaign.id},
        default_key="industries.adjacent",
        default_value=None,
        proposed_value=[
            {"id": "real_estate_brokers", "reason": "Portal leads call the next broker.", "rank": 1},
            {"id": "clinics", "reason": "Patients book elsewhere.", "rank": 2},
        ],
        reasoning="These industries share the brief's moment of pain.",
        evidence_finding_ids=[proof.id],
        risk="Places requests for industries the founder may not want",
        confidence=0.6,
    )
    s.add(d)
    s.flush()
    s.add(
        Approval(
            kind="decision",
            campaign_id=w.campaign.id,
            subject_type="decision",
            subject_id=d.id,
            snapshot={"default_key": d.default_key, "proposed_value": d.proposed_value, "agent": d.agent},
            requested_by="market_mapper",
        )
    )
    s.add(
        Approval(
            kind="brief",
            campaign_id=w.campaign.id,
            subject_type="brief",
            subject_id=w.brief.id,
            snapshot=brief_content(w.brief),
            requested_by="",
        )
    )
    s.commit()
    s.close()

    page = member_client.get("/approvals?kind=decision").text
    text = visible_text(page)
    assert "Market Mapper proposes a change to" in text
    assert "Which neighbouring industries to map next" in text
    assert "real estate brokers" in text and "Portal leads call the next broker." in text
    assert "60%" in text and "Places requests for industries" in text
    assert "Portal leads wait 3 hours for a call-back" in text
    assert "this campaign only" in text
    assert_no_ids(page)

    page = member_client.get("/approvals?kind=brief").text
    assert "Dealers lose leads because WhatsApp enquiries wait hours" in visible_text(page)
    assert_no_ids(page)


# ------------------------------------------------------------------------------------------ timeline


def test_timeline_sentences_and_collapsed_duplicates(member_client, factory, clock) -> None:
    s, w = _world(factory, clock)
    merge = {"kept": "pl-acme#en", "merged": ["pl-acme#en"], "rule": "MM-016", "keys": ["place_id:pl-acme"]}
    for i in range(64):  # the old market_mapper bug, interleaved with another event at the same instant
        record_event(
            s,
            entity_type="company",
            entity_id=w.company.id,
            type="market_mapper.merged",
            actor_type="agent",
            actor_id="market_mapper",
            payload=dict(merge),
            clock=clock,
        )
        if i == 10:
            record_event(
                s,
                entity_type="campaign_company",
                entity_id=w.cc.id,
                type="proxy_research.persisted",
                actor_type="agent",
                actor_id="proxy_researcher",
                payload={"created": 13, "existing": 0, "evidence": 16},
                clock=clock,
            )
    clock.advance(minutes=1)
    w.cc.scores = {"size": {"value": 2, "finding_ids": [w.finding.id]}}
    record_event(
        s,
        entity_type="campaign_company",
        entity_id=w.cc.id,
        type="qualifier.scored",
        actor_type="agent",
        actor_id="qualifier",
        payload={"priority": 1, "size": 2, "hard_intent": 0, "soft_intent": 0},
        clock=clock,
    )
    clock.advance(minutes=1)
    record_event(
        s,
        entity_type="lead",
        entity_id=w.lead.id,
        type="message.sent",
        actor_type="agent",
        actor_id="channel_operator",
        payload={"message_id": w.message.id, "channel": "email"},
        clock=clock,
    )
    record_event(
        s,
        entity_type="message",
        entity_id=w.message.id,
        type="message.sent",
        actor_type="system",
        actor_id="outbox",
        payload={"idempotency_key": f"msg:{w.message.id}", "how": "provider_response"},
        clock=clock,
    )
    transition_lead(s, w.lead, "contacted", actor_type="agent", actor_id="channel_operator", clock=clock)
    clock.advance(minutes=30)
    reply = Message(lead_id=w.lead.id, channel="email", direction="in", body="STOP\n\nSent from my phone")
    s.add(reply)
    s.flush()
    from paralax.domain.suppression import suppress

    suppress(s, type="person", value=w.person.id, reason="opt_out", source=f"inbound:{reply.id}", clock=clock)
    record_event(
        s,
        entity_type="lead",
        entity_id=w.lead.id,
        type="message.received",
        actor_type="system",
        actor_id="inbox",
        payload={"message_id": reply.id, "channel": "email"},
        clock=clock,
    )
    record_event(
        s,
        entity_type="lead",
        entity_id=w.lead.id,
        type="brand_new.thing_happened",
        actor_type="agent",
        actor_id="some_agent",
        payload={"x": 1},
        clock=clock,
    )
    s.commit()
    lead_id = w.lead.id
    s.close()

    page = member_client.get(f"/leads/{lead_id}").text
    text = visible_text(page)
    merged = "Market Mapper merged 1 duplicate map listing into Acme Motors LLC"
    merged += " (same Google Maps place)"  # the rule code stays behind Details
    assert text.count(merged) == 1 and "×64" in text
    assert "Proxy Researcher saved 13 new findings for Acme Motors LLC" in text
    assert "Qualifier scored Acme Motors LLC P1 (size 2/3: 126 minutes)" in text
    assert (
        "Email sent to feras@acmemotors.ae from Ronit Pahuja (test account): "
        '"Acme Motors: WhatsApp reply time"' in text
    )
    assert "handed to the provider" not in text  # the outbox's event is folded into the send line
    assert "Status changed from new to contacted" in text
    assert 'Reply received by email: "STOP" — suppressed on every channel' in text
    assert "Brand new thing happened" in text  # unknown type: the type in plain words
    assert (
        text.index(merged)
        < text.index("Qualifier scored")
        < text.index("Email sent")
        < text.index("Reply received")
    )
    assert_no_ids(page)
    # raw type behind the disclosure
    assert "<summary>Details</summary>" in page and "market_mapper.merged" in page


def test_humanizer_collapses_only_identical_neighbours(factory, clock) -> None:
    s, w = _world(factory, clock)
    for to in ("contacted", "replied", "contacted", "contacted"):
        record_event(
            s,
            entity_type="lead",
            entity_id=w.lead.id,
            type="lead.state_changed",
            actor_type="agent",
            actor_id="op",
            payload={"from": "new", "to": to, "reason": ""},
            clock=clock,
        )
        clock.advance(minutes=5)
    s.flush()
    from paralax.services.campaigns import lead_timeline

    lines = humanize_timeline(s, lead_timeline(s, w.lead.id))
    # A, B, A, A at different times: the first A stays apart from the later ones; the last two are neighbours
    assert [(ln.sentence, ln.count) for ln in lines] == [
        ("Status changed from new to contacted", 1),
        ("Status changed from new to replied", 1),
        ("Status changed from new to contacted", 2),
    ]
    assert lines[2].last_at > lines[2].at
    assert all(not UUID_RE.search(ln.sentence) for ln in lines)
    s.rollback()
    s.close()


def test_finding_link_only_for_web_urls(member_client, factory, clock) -> None:
    s, w = _world(factory, clock)
    f = s.get(Finding, w.finding.id)
    f.source_url = "javascript:alert(1)"
    w.batch.status = "drafting"
    request_sample_approval(s, w.batch, requested_by="pipeline", clock=clock)
    s.commit()
    s.close()
    page = member_client.get("/approvals?kind=message_sample").text
    assert "javascript:alert" not in page.split("<details", 1)[0]
    assert "no source link" in visible_text(page)
