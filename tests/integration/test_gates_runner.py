from __future__ import annotations

from sqlalchemy import select

from paralax.db.models import Event
from paralax.domain.suppression import suppress
from paralax.orchestrator.gates.runner import build_context, run_send_gates
from tests.guardrails.builders import build_world

# Owner switches (decision record 2026-11-09) are always present in the gate policies.
OWNER_SWITCHES = {
    "campaign.whatsapp_cold_first_touch": True,
    "campaign.linkedin_automation": True,
    "campaign.review_scraping": True,
    "campaign.arabic_auto_send": True,
    "campaign.linkedin_profile_reading": True,
    "campaign.mystery_shop_pilot": False,
}


def _gate_events(session, message_id):
    return session.scalars(
        select(Event).where(Event.entity_id == message_id, Event.type == "gate.blocked")
    ).all()


def test_blocked_message_gets_events_status_and_gate_results(session, clock):
    w = build_world(session, clock)
    w.message.gate_results = {"is_reply": False, "note": "kept"}
    suppress(session, type="email", value="feras@acmemotors.ae", reason="opt_out", clock=clock)
    w.campaign.status = "paused"
    report = run_send_gates(session, w.message, clock=clock)

    assert not report.allowed
    assert {(b.gate, b.reason) for b in report.blocks} == {
        ("approvals", "approvals:campaign_not_active"),
        ("dnc", "dnc:suppressed:email:opt_out"),
    }
    events = _gate_events(session, w.message.id)
    assert len(events) == 2
    assert {e.payload["reason"] for e in events} == {
        "approvals:campaign_not_active",
        "dnc:suppressed:email:opt_out",
    }
    assert all(
        e.entity_type == "message" and e.campaign_id == w.campaign.id and e.actor_type == "system"
        for e in events
    )
    assert w.message.status == "blocked"
    gr = w.message.gate_results
    assert gr["allowed"] is False
    assert {(b["gate"], b["reason"]) for b in gr["blocks"]} == {(b.gate, b.reason) for b in report.blocks}
    assert gr["checked"] == report.checked and len(gr["checked"]) == 9
    assert gr["checked_at"].startswith("2026-11-09T08:00")
    assert gr["note"] == "kept"  # existing keys survive

    session.commit()
    session.expire_all()
    assert session.get(type(w.message), w.message.id).status == "blocked"


def test_allowed_message_keeps_status_and_writes_no_block_events(session, clock):
    w = build_world(session, clock)
    report = run_send_gates(session, w.message, clock=clock)
    assert report.allowed and report.blocks == []
    assert w.message.status == "approved"
    assert w.message.gate_results["allowed"] is True
    assert _gate_events(session, w.message.id) == []


def test_all_gates_run_even_after_a_block(session, clock):
    w = build_world(session, clock)
    w.campaign.status = "paused"
    w.cp.verification = "failed"
    report = run_send_gates(session, w.message, clock=clock)
    assert report.blocked_gates == {"approvals", "target"}
    assert len(report.checked) == 9


def test_build_context_loads_everything(session, clock):
    w = build_world(session, clock)
    ctx = build_context(session, w.message, clock=clock)
    assert ctx.lead is w.lead and ctx.company is w.company and ctx.brief is w.brief
    assert ctx.contact_point is w.cp and ctx.sending_account is w.account and ctx.pool is w.pool
    assert set(ctx.findings_by_id) == {w.finding.id}
    assert {(a.value, a.unit) for a in ctx.allowlist} >= {(2.0, "minutes"), (20.0, "minutes")}
    assert ctx.other_company_names == ["Zenith Autos"]
    assert ctx.is_first_touch and not ctx.is_reply
    assert ctx.policies == OWNER_SWITCHES


def test_policies_scope_and_campaign_override(session, clock):
    from paralax.db.models import Policy

    w = build_world(session, clock)
    session.add_all(
        [
            Policy(campaign_id=None, default_key="content.max_words.email", value=90),
            Policy(campaign_id=w.campaign.id, default_key="content.max_words.email", value=100),
            Policy(
                campaign_id=w.campaign.id,
                default_key="whatsapp.max_unanswered",
                value=3,
                scope_filter={"channel": "whatsapp"},
            ),
            Policy(
                campaign_id=w.campaign.id,
                default_key="content.single_question",
                value=False,
                scope_filter={"mystery_key": 1},
            ),  # unknown scope key -> never applies
            Policy(
                campaign_id=w.campaign.id, default_key="content.banned_phrases", value=False, active=False
            ),
        ]
    )
    session.flush()
    ctx = build_context(session, w.message, clock=clock)
    assert ctx.policies == {"content.max_words.email": 100, **OWNER_SWITCHES}
