from __future__ import annotations

import pytest
from sqlalchemy import select

from paralax.db.models import (
    Campaign,
    CampaignCompany,
    Company,
    Event,
    HumanTask,
    Lead,
    Message,
    Person,
    SendAttempt,
)
from paralax.orchestrator import outbox
from paralax.orchestrator.errors import ChannelProblem, OutcomeUnknown


def _message(factory) -> str:
    with factory() as s:
        camp = Campaign(name="t")
        comp = Company(name="Acme", country="AE")
        s.add_all([camp, comp])
        s.flush()
        cc = CampaignCompany(campaign_id=camp.id, company_id=comp.id)
        person = Person(company_id=comp.id, full_name="Feras")
        s.add_all([cc, person])
        s.flush()
        lead = Lead(campaign_id=camp.id, person_id=person.id, campaign_company_id=cc.id)
        s.add(lead)
        s.flush()
        msg = Message(lead_id=lead.id, channel="email", subject="hi", body="hello", status="approved")
        s.add(msg)
        s.commit()
        return msg.id


class Provider:
    def __init__(self, exc: Exception | None = None) -> None:
        self.calls: list[tuple[str, str]] = []
        self.exc = exc

    def __call__(self, message_id: str, key: str) -> dict:
        self.calls.append((message_id, key))
        if self.exc:
            raise self.exc
        return {"provider_message_id": f"pm-{len(self.calls)}"}


def test_send_happy_path(factory, clock) -> None:
    mid = _message(factory)
    p = Provider()
    att = outbox.send_via_outbox(factory, mid, p, clock=clock)
    assert p.calls == [(mid, f"msg:{mid}")]
    assert att.status == "sent" and att.resolved_at == clock.now()
    with factory() as s:
        msg = s.get_one(Message, mid)
        assert msg.status == "sent" and msg.sent_at == clock.now() and msg.provider_message_id == "pm-1"
        assert s.scalars(select(Event).where(Event.type == "message.sent")).one().entity_id == mid
    # Same key again: no second provider call.
    again = outbox.send_via_outbox(factory, mid, p, clock=clock)
    assert again.id == att.id and len(p.calls) == 1


def test_crash_after_intent_is_never_resent(factory, clock, monkeypatch) -> None:
    mid = _message(factory)

    class Died(BaseException):
        pass

    def dies(message_id: str, key: str) -> dict:
        raise Died  # process killed mid-send: nothing after step 1 runs

    with pytest.raises(Died):
        outbox.send_via_outbox(factory, mid, dies, clock=clock)
    with factory() as s:
        att = s.scalars(select(SendAttempt)).one()
        assert att.status == "intent"

    clock.advance(seconds=60)
    with factory() as s:
        assert outbox.mark_stale_intents_unknown(s, clock) == 0  # too young
    clock.advance(seconds=61)
    with factory() as s:
        assert outbox.mark_stale_intents_unknown(s, clock) == 1
        s.commit()

    lookups: list[str] = []

    def not_found(key: str) -> dict | None:
        lookups.append(key)
        return None

    with factory() as s:
        assert outbox.reconcile_unknown(s, not_found, clock) == 0
        s.commit()
    with factory() as s:
        att = s.scalars(select(SendAttempt)).one()
        assert att.status == "unknown"
        task = s.scalars(select(HumanTask)).one()
        assert task.kind == "manual_review" and task.status == "open" and att.id in task.reason
        assert task.lead_id == s.get_one(Message, mid).lead_id
    # A second reconcile does not open a duplicate task.
    with factory() as s:
        outbox.reconcile_unknown(s, not_found, clock)
        s.commit()
        assert len(s.scalars(select(HumanTask)).all()) == 1
    assert lookups == [f"msg:{mid}", f"msg:{mid}"]

    p = Provider()
    returned = outbox.send_via_outbox(factory, mid, p, clock=clock)
    assert p.calls == []
    assert returned.status == "unknown"


def test_reconcile_found_marks_sent(factory, clock) -> None:
    mid = _message(factory)
    with pytest.raises(OutcomeUnknown):
        outbox.send_via_outbox(factory, mid, Provider(OutcomeUnknown("read timeout")), clock=clock)
    with factory() as s:
        assert s.scalars(select(SendAttempt)).one().status == "unknown"
    with factory() as s:
        n = outbox.reconcile_unknown(s, lambda key: {"provider_message_id": "pm-found"}, clock)
        s.commit()
    assert n == 1
    with factory() as s:
        att = s.scalars(select(SendAttempt)).one()
        assert att.status == "sent"
        msg = s.get_one(Message, mid)
        assert msg.status == "sent" and msg.provider_message_id == "pm-found"
        assert s.scalars(select(HumanTask)).all() == []


def test_definite_failure_recorded_and_reraised(factory, clock) -> None:
    mid = _message(factory)
    err = ChannelProblem("mailbox suspended", account_id="acct-1")
    with pytest.raises(ChannelProblem):
        outbox.send_via_outbox(factory, mid, Provider(err), clock=clock)
    with factory() as s:
        att = s.scalars(select(SendAttempt)).one()
        assert att.status == "failed" and att.provider_response["error"] == "ChannelProblem"
        assert s.get_one(Message, mid).status == "failed"
    # A definite failure may be retried with the same key.
    p = Provider()
    att = outbox.send_via_outbox(factory, mid, p, clock=clock)
    assert len(p.calls) == 1 and att.status == "sent"
    with factory() as s:
        assert len(s.scalars(select(SendAttempt)).all()) == 1


def test_custom_idempotency_key(factory, clock) -> None:
    mid = _message(factory)
    p = Provider()
    att = outbox.send_via_outbox(factory, mid, p, clock=clock, idempotency_key="custom-1")
    assert att.idempotency_key == "custom-1" and p.calls == [(mid, "custom-1")]
