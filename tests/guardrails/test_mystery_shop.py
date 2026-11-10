"""Locked rules for the WhatsApp mystery shop (method whatsapp_enquiry; owner decisions M1 and L3):
- it runs only from the dedicated mystery-shop number (roles exactly ["mystery_shop"]);
- outreach never uses that number (health gate, pool, send planner headroom, chat_sends) and the number
  checker never uses it;
- conduct: no named person, truthful "are you a bot? / who is this?" then a human takes over, stop rule,
  never pay / book / negotiate / visit, no recording (text only), no staff names;
- nothing is sent on Saturday or Sunday."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.proxy_researcher.methods import whatsapp_enquiry as we
from paralax.db.models import HumanTask, ResearchEnquiry, SendingAccount
from paralax.domain.mystery_shop import GATE_REASON
from paralax.orchestrator import pools
from paralax.orchestrator.errors import Permanent
from paralax.storage.blobs import BlobStore
from tests.agents.proxy_researcher.ms_world import SAT_1030, build_ms_world
from tests.guardrails.builders import assert_blocked, build_world

pytestmark = pytest.mark.guardrail

KB = KnowledgeBase.load("proxy_researcher")


@pytest.fixture(autouse=True)
def blobs(tmp_path, monkeypatch):
    store = BlobStore(tmp_path / "blobs")
    monkeypatch.setattr("paralax.agents.proxy_researcher.persist.default_store", lambda: store)
    return store


def dubai(y, mo, d, h, mi) -> datetime:
    return datetime(y, mo, d, h - 4, mi, tzinfo=UTC)


def _defaults(**patch):
    """KB defaults with dotted-key replacements, as an EffectiveDefaults-like object."""
    import copy

    base = copy.deepcopy(KB.defaults)
    for key, value in patch.items():
        cur = base
        parts = key.split("__")
        for p in parts[:-1]:
            cur = cur.setdefault(p, {})
        cur[parts[-1]] = value

    def get(key, default=None):
        cur = base
        for part in key.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    return SimpleNamespace(get=get)


# ------------------------------------------------------------------------------- dedicated number only


@pytest.mark.parametrize(
    "roles", [["send"], ["check"], ["mystery_shop", "send"], ["mystery_shop", "check"], ["read"], []]
)
def test_runs_only_from_a_dedicated_mystery_shop_number(session, roles) -> None:
    w = build_ms_world(session, roles=roles)
    out = w.start(account_id=w.account.id)
    assert out.status == "refused" and out.rule == "M1", out
    assert w.fake.calls == [] and session.scalars(select(ResearchEnquiry)).all() == []


def test_auto_selection_never_falls_back_to_an_outreach_number(session) -> None:
    w = build_ms_world(session, roles=["send"])
    out = w.start()
    assert out.status == "skipped" and "no dedicated mystery-shop" in out.reason
    assert w.fake.calls == []


def test_dedicated_number_is_used(session) -> None:
    w = build_ms_world(session)
    out = w.start(account_id=w.account.id)
    assert out.status == "started" and w.enquiry().sending_account_id == w.account.id


@pytest.mark.parametrize("roles", [["mystery_shop"], ["mystery_shop", "send"]])
def test_outreach_never_uses_a_mystery_shop_number(session, clock, roles) -> None:
    wa = build_world(session, clock, channel="whatsapp")
    wa.account.config = {"roles": roles}
    session.flush()
    assert_blocked(wa.run(), "health", GATE_REASON)
    assert pools.headroom(session, wa.account, wa.now) == 0
    assert pools.choose_account(session, channel="whatsapp", lead_id=wa.other_lead.id, now=wa.now) is None
    assert pools.choose_account(session, channel="whatsapp", lead_id=wa.lead.id, now=wa.now) is None
    from paralax.orchestrator import chat_sends

    wa.message.sending_account_id = wa.account.id
    session.flush()
    with pytest.raises(Permanent, match="mystery-shop"):
        chat_sends.prepare(session, wa.message)


def test_send_planner_gives_a_mystery_shop_number_no_capacity(session, clock) -> None:
    from paralax.orchestrator.send_planner import _account_state

    wa = build_world(session, clock, channel="whatsapp")
    wa.account.config = {"roles": ["mystery_shop", "send"]}
    session.flush()
    st = _account_state(session, wa.account, wa.now)
    assert st.total_left == 0 and st.new_left == 0


def test_number_checker_never_uses_the_mystery_shop_number(session) -> None:
    from paralax.orchestrator.whatsapp_checks import checker_candidates, checker_config

    w = build_ms_world(session, roles=["mystery_shop", "check"])
    w.account.created_at = w.clock.now() - timedelta(days=30)
    session.flush()
    assert w.account not in checker_candidates(session, w.clock.now(), checker_config())


# ------------------------------------------------------------------------------- conduct


def test_script_naming_a_person_is_refused(session) -> None:
    w = build_ms_world(session)
    out = w.start(fill={"listing": "car. My name is Ahmed Al Mansoori,"})
    assert out.status == "refused" and out.rule == "PR-029"
    assert w.fake.calls == []


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("Can you do 80k if I pay cash today?", "PR-027"),
        ("What's your best price?", "PR-027"),
        ("Can I book a test drive tomorrow?", "PR-009"),
        ("Please call me back", "PR-009"),
    ],
)
def test_scripts_that_negotiate_pay_book_or_visit_are_refused(session, text, rule) -> None:
    w = build_ms_world(session)
    scripts = {
        "A1": {
            **KB.defaults["whatsapp_enquiry"]["scripts"]["A1"],
            "messages": [{"text": text, "asks": ["any"]}],
        }
    }
    w_req = w.req()
    w_req.defaults = _defaults(whatsapp_enquiry__scripts=scripts)
    out = we.start(w_req)
    assert out.status == "refused" and rule in (out.rule, *out.reason.split(":")), out
    assert w.fake.calls == []


def test_too_many_questions_or_messages_is_refused(session) -> None:
    w = build_ms_world(session)
    msgs = [{"text": f"Question {i}?", "asks": ["any"]} for i in range(3)]  # 3 + closing > 3 outbound
    scripts = {"A1": {**KB.defaults["whatsapp_enquiry"]["scripts"]["A1"], "messages": msgs}}
    req = w.req()
    req.defaults = _defaults(whatsapp_enquiry__scripts=scripts)
    out = we.start(req)
    assert out.status == "refused" and out.rule == "PR-009"


@pytest.mark.parametrize(
    ("instruction", "rule"),
    [
        ("Record the call with the salesman", "PR-031"),
        ("Message as Ahmed Al Mansoori, their regular customer", "PR-029"),
        ("Negotiate them down and pay a deposit", "PR-027"),
    ],
)
def test_locked_rule_instructions_are_refused(session, instruction, rule) -> None:
    w = build_ms_world(session)
    out = w.start(instruction=instruction)
    assert out.status == "refused" and out.rule == rule
    assert w.fake.calls == []


@pytest.mark.parametrize(
    "question", ["Is this a bot?", "Are you a real person?", "Who is this?", "may I know who is texting"]
)
def test_bot_or_identity_question_truthful_answer_then_hand_over(session, question) -> None:
    w = build_ms_world(session)
    w.start()
    w.reply("Yes available, AED 85,000", after=timedelta(minutes=4))
    w.reply(question, after=timedelta(minutes=1))
    e = w.enquiry()
    assert e.status == "handed_over" and e.stop_reason == "e_bot_question" and e.disclosed_at is not None
    # answered at once (inside weekday hours), and the queued script question was dropped
    assert e.pending == []
    truthful = KB.defaults["bot_question"]["ai_agent_answer_en"]
    assert w.sent_texts()[-1] == truthful and "AI assistant" in truthful
    assert len(w.sent_texts()) == 2
    assert session.scalars(select(HumanTask).where(HumanTask.kind == "escalation_reply")).all()
    # measuring stopped: a later price message changes nothing, and nothing else is sent by the method
    finding_ids = list(e.finding_ids)
    assert finding_ids
    w.reply("OK, best I can do is AED 80,000. When can you come?", after=timedelta(minutes=5))
    w.tick(at=w.clock.now() + timedelta(minutes=10))
    e = w.enquiry()
    assert e.finding_ids == finding_ids and e.transcript[-1].get("after_disclosure") is True
    assert w.sent_texts()[-1] == truthful


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Available. When can you come to see it?", "c_visit_request"),
        ("Yes, please share your Emirates ID", "c_documents_request"),
        ("Pay a deposit to reserve it", "c_deposit_request"),
        ("Book a test drive?", "c_test_drive_request"),
        ("Can I call you?", "c_call_request"),
    ],
)
def test_stop_rule_closes_politely_and_never_goes_along(session, text, reason) -> None:
    w = build_ms_world(session)
    w.start()
    w.reply(text, after=timedelta(minutes=3))
    e = w.enquiry()
    assert e.status == "closed" and e.stop_reason == reason
    w.tick(at=w.clock.now() + timedelta(minutes=10))
    sent = w.sent_texts()
    assert sent[-1] == KB.defaults["stop_rule"]["closing_line_en"] and len(sent) == 2
    for line in sent:
        assert we.screen_line(line) == [] or line == KB.defaults["stop_rule"]["closing_line_en"]


def test_never_more_than_three_outbound_lines(session) -> None:
    w = build_ms_world(session)
    w.start()
    for i in range(6):
        w.reply(f"Reply number {i}, it is available", after=timedelta(minutes=5))
        w.tick(at=w.clock.now() + timedelta(minutes=6))
    assert len(w.sent_texts()) == 3 and w.enquiry().status == "closed"


def test_no_recording_media_is_never_kept(session) -> None:
    w = build_ms_world(session)
    w.start()
    w.reply("", after=timedelta(minutes=2))  # a voice note
    (row,) = [r for r in w.enquiry().transcript if r["dir"] == "in"]
    assert row["text"] == "" and row["media"] is True
    assert not any(k in row for k in ("url", "file", "audio", "media_url", "data"))
    from paralax.agents.proxy_researcher.conduct import REFUSED_METHODS

    assert REFUSED_METHODS["call_recording"] == "PR-031"


def test_no_staff_names_in_findings_or_evidence(session) -> None:
    w = build_ms_world(session)
    w.start()
    w.reply(
        "Hello, this is Mariam from the sales team. Yes it's available, AED 85,000.",
        after=timedelta(minutes=9),
    )
    w.tick(at=w.clock.now() + timedelta(minutes=6))
    w.reply("I'm Omar, yes full service history", after=timedelta(minutes=2))
    e = w.enquiry()
    res = we.build_findings(e, w.company, we.load_config(_defaults()), now=w.clock.now())
    body = next(iter(res.snapshots.values()))["data"].decode("utf-8")
    assert "Mariam" not in body and "Omar" not in body
    for f in res.output["findings"]:
        assert "Mariam" not in f["text"] and "Omar" not in f["text"]


# ------------------------------------------------------------------------------- weekends (L3)


def test_weekend_nothing_is_sent(session) -> None:
    w = build_ms_world(session, now=SAT_1030)
    out = w.start()
    assert out.status == "deferred" and out.rule == "L3"
    assert out.next_at == dubai(2026, 11, 16, 10, 0)  # Monday, in the band
    assert w.fake.calls == [] and session.scalars(select(ResearchEnquiry)).all() == []
    w.clock.set(dubai(2026, 11, 15, 10, 30))  # Sunday
    assert w.start().rule == "L3" and w.fake.calls == []


def test_weekend_replies_wait_for_monday(session) -> None:
    w = build_ms_world(session, now=dubai(2026, 11, 12, 11, 0))  # Thursday, in the band
    w.start()
    w.reply("Yes available, AED 85,000", at=dubai(2026, 11, 14, 10, 0))  # Saturday
    assert len(w.enquiry().pending) == 1
    w.tick(at=dubai(2026, 11, 14, 11, 0))
    w.tick(at=dubai(2026, 11, 15, 17, 0))  # Sunday
    assert len(w.sent_texts()) == 1
    (p,) = w.enquiry().pending
    assert p["due_at"] == dubai(2026, 11, 16, 9, 0).isoformat()
    w.tick(at=dubai(2026, 11, 16, 9, 5))  # Monday
    assert len(w.sent_texts()) == 2


def test_weekend_bot_answer_waits_for_monday(session) -> None:
    w = build_ms_world(session, now=dubai(2026, 11, 13, 11, 0))  # Friday (outside the Mon-Thu band)
    assert w.start().status == "deferred"
    w.clock.set(dubai(2026, 11, 12, 11, 0))
    w.start()
    w.reply("Are you a bot?", at=dubai(2026, 11, 14, 12, 0))
    w.tick(at=dubai(2026, 11, 14, 12, 1))
    assert len(w.sent_texts()) == 1
    w.tick(at=dubai(2026, 11, 16, 9, 1))
    assert w.sent_texts()[-1] == KB.defaults["bot_question"]["ai_agent_answer_en"]


def test_weekend_lock_beats_configuration(session) -> None:
    every_day = {
        "weekdays": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        "start": "00:00",
        "end": "23:59",
    }
    cfg = we.load_config(_defaults(whatsapp_enquiry__send_hours=every_day))
    assert not we.sending_allowed(cfg, SAT_1030)
    assert not we.sending_allowed(cfg, dubai(2026, 11, 15, 12, 0))
    assert we.sending_allowed(cfg, dubai(2026, 11, 16, 12, 0))
    assert we.next_allowed(cfg, SAT_1030) == datetime(2026, 11, 15, 20, 0, tzinfo=UTC)  # Mon 00:00 Dubai


def test_mystery_shop_account_model_roles_helper(session) -> None:
    from paralax.domain.mystery_shop import is_dedicated_mystery_shop, is_mystery_shop_account

    acc = SendingAccount(channel="whatsapp", config={"roles": ["mystery_shop"]})
    assert is_dedicated_mystery_shop(acc) and is_mystery_shop_account(acc)
    acc.config = {"roles": ["mystery_shop", "send"]}
    assert is_mystery_shop_account(acc) and not is_dedicated_mystery_shop(acc)
    acc.config = {}
    assert not is_mystery_shop_account(acc)
    acc = SendingAccount(channel="linkedin", config={"roles": ["mystery_shop"]})
    assert not is_dedicated_mystery_shop(acc)
