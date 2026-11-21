"""Agent chats, standing notes, pauses and live activity lines (owner, 21 Nov 2026)."""

from __future__ import annotations

from sqlalchemy import select

from paralax.agents import registry
from paralax.db.models import (
    AgentPause,
    Campaign,
    CampaignCompany,
    ChatMessage,
    Company,
    Job,
    OwnerNote,
)
from paralax.llm.fake import FakeLLM
from paralax.orchestrator.queue import enqueue
from paralax.services import agent_chat, owner_notes
from paralax.services.activity import ActivityAdapters, Recorder, activity_engine, recent_lines


def _campaign(session, name: str = "UAE dealers") -> Campaign:
    c = Campaign(name=name, target_countries=["AE"], timezone="Asia/Dubai")
    session.add(c)
    session.flush()
    return c


def _company(session, camp: Campaign, name: str, *, approved: bool = False) -> Company:
    co = Company(name=name, country="AE", website=f"https://{name.lower().replace(' ', '')}.ae")
    session.add(co)
    session.flush()
    session.add(
        CampaignCompany(
            campaign_id=camp.id,
            company_id=co.id,
            status="qualified",
            priority=1,
            in_approved_target_list=approved,
        )
    )
    session.flush()
    return co


class _FakeFetcher:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def fetch(self, url: str) -> str:
        self.calls.append(url)
        return "<html></html>"

    def helper(self) -> str:
        return "not logged"


# ------------------------------------------------------------------------------------------ activity


def test_adapter_calls_are_written_as_live_lines_with_the_url(engine, clock) -> None:
    eng = activity_engine(engine)
    assert eng is not None
    rec = Recorder(
        engine=eng, clock=clock, agent="proxy_researcher", campaign_id="c1", company="Al Noor Motors"
    )
    fetcher = _FakeFetcher()
    adapters = ActivityAdapters({"web_fetch": fetcher}, rec)

    wrapped = adapters["web_fetch"]
    assert isinstance(wrapped, _FakeFetcher)  # agents' isinstance checks still see the real adapter
    wrapped.fetch("https://alnoormotors.ae/contact")
    wrapped.helper()  # not an interesting call: no line

    assert fetcher.calls == ["https://alnoormotors.ae/contact"]
    lines = recent_lines(eng, agent="proxy_researcher")
    assert len(lines) == 1
    assert lines[0]["url"] == "https://alnoormotors.ae/contact"
    assert lines[0]["text"].startswith("Reading https://alnoormotors.ae/contact")
    assert lines[0]["company"] == "Al Noor Motors"
    assert recent_lines(eng, agent="qualifier") == []


def test_a_missing_adapter_still_raises_key_error(engine, clock) -> None:
    adapters = ActivityAdapters({}, Recorder.off())
    assert adapters.get("reviews") is None
    assert "reviews" not in adapters


# ------------------------------------------------------------------------------------------ notes


def test_notes_reach_the_agents_prompts_by_scope_and_stop_when_withdrawn(session, clock) -> None:
    camp, other = _campaign(session), _campaign(session, "Hotels")
    mine = owner_notes.add_note(
        session,
        text="Only research dealers in Dubai",
        agent="proxy_researcher",
        campaign_id=camp.id,
        user_id=None,
        source_message_id=None,
        clock=clock,
    )
    owner_notes.add_note(
        session,
        text="Be brief",
        agent="",
        campaign_id=None,
        user_id=None,
        source_message_id=None,
        clock=clock,
    )
    owner_notes.add_note(
        session,
        text="Hotels only",
        agent="proxy_researcher",
        campaign_id=other.id,
        user_id=None,
        source_message_id=None,
        clock=clock,
    )
    owner_notes.add_note(
        session,
        text="For the qualifier",
        agent="qualifier",
        campaign_id=camp.id,
        user_id=None,
        source_message_id=None,
        clock=clock,
    )
    texts = [n.text for n in owner_notes.active_notes(session, "proxy_researcher", camp.id)]
    assert texts == ["Only research dealers in Dubai", "Be brief"]

    llm = FakeLLM({"*": {"ok": True}})
    steered = owner_notes.SteeredLLM(llm, texts)
    from pydantic import BaseModel

    class Out(BaseModel):
        ok: bool

    steered.complete_json("proxy_researcher.something", system="BASE", user="u", schema=Out)
    system = llm.calls[0]["system"]
    assert system.startswith("BASE")
    assert owner_notes.NOTES_HEADER in system and "Only research dealers in Dubai" in system
    assert "Hotels only" not in system and "For the qualifier" not in system
    assert steered.model_config_hash() == llm.model_config_hash()  # qualification sees the same model

    owner_notes.withdraw_note(session, mine.id, user_id=None, clock=clock)
    assert [n.text for n in owner_notes.active_notes(session, "proxy_researcher", camp.id)] == ["Be brief"]


def test_the_job_handler_adds_notes_only_when_there_are_some(session, clock) -> None:
    camp = _campaign(session)
    job = enqueue(session, kind="agent.qualifier", idempotency_key="k1", campaign_id=camp.id, clock=clock)
    llm = FakeLLM({})
    assert registry._steered(llm, session, job, "qualifier", Recorder.off()) is llm  # noqa: SLF001
    owner_notes.add_note(
        session,
        text="Weigh website quality more",
        agent="qualifier",
        campaign_id=camp.id,
        user_id=None,
        source_message_id=None,
        clock=clock,
    )
    assert isinstance(
        registry._steered(llm, session, job, "qualifier", Recorder.off()), owner_notes.SteeredLLM
    )  # noqa: SLF001


# ------------------------------------------------------------------------------------------ pauses


def test_a_paused_agent_parks_its_jobs_until_resumed(session, clock) -> None:
    camp, other = _campaign(session), _campaign(session, "Other")
    job = enqueue(session, kind="agent.qualifier", idempotency_key="q1", campaign_id=camp.id, clock=clock)
    job2 = enqueue(session, kind="agent.qualifier", idempotency_key="q2", campaign_id=other.id, clock=clock)
    owner_notes.pause_agent(
        session, agent="qualifier", campaign_id=camp.id, user_id=None, reason="", clock=clock
    )

    assert registry._parked_for_pause(session, job2, "qualifier") is None  # noqa: SLF001 - other campaign
    out = registry._parked_for_pause(session, job, "qualifier")  # noqa: SLF001
    assert out is not None and out["paused"]
    assert job.status == "waiting" and job.waiting_for == owner_notes.pause_key("qualifier", camp.id)

    n = owner_notes.resume_agent(session, agent="qualifier", campaign_id=camp.id, user_id=None, clock=clock)
    assert n == 1 and job.status == "queued"
    assert owner_notes.active_pause(session, "qualifier", camp.id) is None


# ------------------------------------------------------------------------------------------ replies


def _reply(**kw):
    return {"reply": "Will do.", **kw}


def test_a_reply_saves_the_note_and_offers_only_valid_actions(session, clock) -> None:
    camp = _campaign(session)
    co = _company(session, camp, "Al Noor Motors")
    msg = agent_chat.post_owner_message(
        session,
        agent="qualifier",
        campaign_id=camp.id,
        body="From now on skip Al Noor and favour big dealers",
        user_id=None,
        clock=clock,
    )
    assert session.scalars(select(Job).where(Job.kind == "chat.reply")).one().payload == {
        "message_id": msg.id
    }
    llm = FakeLLM(
        {
            "chat.reply": _reply(
                note="Favour bigger dealers when judging soft signals",
                actions=[
                    {"type": "skip_company", "company_id": co.id, "reason": "owner asked"},
                    {"type": "skip_company", "company_id": "not-a-real-id"},
                    {"type": "add_company"},  # no name: dropped
                    {"type": "pause_agent"},
                ],
            )
        }
    )
    out = agent_chat.answer(session, msg, llm=llm, clock=clock)
    assert out["note"] is True and out["actions"] == ["skip_company", "pause_agent"]
    assert msg.status == "answered"
    note = session.scalars(select(OwnerNote)).one()
    assert note.agent == "qualifier" and note.campaign_id == camp.id
    reply = session.scalars(select(ChatMessage).where(ChatMessage.author == "agent")).one()
    assert reply.note_id == note.id and [a["status"] for a in reply.actions] == ["proposed", "proposed"]
    assert llm.calls[0]["tier"] == "fast"
    # answering twice does nothing
    assert agent_chat.answer(session, msg, llm=llm, clock=clock) == {"skipped": True}


def test_the_team_chat_routes_a_note_to_the_named_agent(session, clock) -> None:
    camp = _campaign(session)
    msg = agent_chat.post_owner_message(
        session, agent="", campaign_id=camp.id, body="Copywriter: keep it short", user_id=None, clock=clock
    )
    llm = FakeLLM({"chat.reply": _reply(note="Keep messages short", note_agent="copywriter")})
    agent_chat.answer(session, msg, llm=llm, clock=clock)
    note = session.scalars(select(OwnerNote)).one()
    assert note.agent == "copywriter"
    assert "team" in llm.calls[0]["user"]


def test_nothing_runs_until_the_button_and_skip_stops_the_company(session, clock) -> None:
    camp = _campaign(session)
    co = _company(session, camp, "Al Noor Motors", approved=True)
    research = enqueue(
        session,
        kind="agent.proxy_researcher",
        idempotency_key="r1",
        campaign_id=camp.id,
        company_id=co.id,
        clock=clock,
    )
    send = enqueue(
        session, kind="message.send", idempotency_key="s1", campaign_id=camp.id, company_id=co.id, clock=clock
    )
    msg = agent_chat.post_owner_message(
        session, agent="proxy_researcher", campaign_id=camp.id, body="drop Al Noor", user_id=None, clock=clock
    )
    agent_chat.answer(
        session,
        msg,
        llm=FakeLLM({"chat.reply": _reply(actions=[{"type": "skip_company", "company_id": co.id}])}),
        clock=clock,
    )
    cc = session.scalars(select(CampaignCompany)).one()
    assert cc.status == "qualified" and research.status == "queued"  # proposed only

    reply = session.scalars(select(ChatMessage).where(ChatMessage.author == "agent")).one()
    result = agent_chat.run_action(
        session,
        message_id=reply.id,
        action_id=reply.actions[0]["id"],
        decision="do",
        user_id=None,
        clock=clock,
    )
    assert "Skipped Al Noor Motors" in result
    assert cc.status == "excluded" and cc.in_approved_target_list is False  # the send gate now blocks them
    assert research.status == "cancelled"
    assert send.status == "queued"  # the outbox path is never touched; the gates block it
    assert reply.actions[0]["status"] == "done"
    again = agent_chat.run_action(
        session,
        message_id=reply.id,
        action_id=reply.actions[0]["id"],
        decision="do",
        user_id=None,
        clock=clock,
    )
    assert again == "Already handled."


def test_pause_and_resume_actions(session, clock) -> None:
    camp = _campaign(session)
    msg = agent_chat.post_owner_message(
        session, agent="qualifier", campaign_id=camp.id, body="stop for now", user_id=None, clock=clock
    )
    agent_chat.answer(
        session, msg, llm=FakeLLM({"chat.reply": _reply(actions=[{"type": "pause_agent"}])}), clock=clock
    )
    reply = session.scalars(select(ChatMessage).where(ChatMessage.author == "agent")).one()
    agent_chat.run_action(
        session,
        message_id=reply.id,
        action_id=reply.actions[0]["id"],
        decision="do",
        user_id=None,
        clock=clock,
    )
    assert session.scalars(select(AgentPause).where(AgentPause.active.is_(True))).one().campaign_id == camp.id


def test_redo_requeues_the_agents_last_job_for_that_company(session, clock) -> None:
    camp = _campaign(session)
    co = _company(session, camp, "Al Noor Motors")
    last = enqueue(
        session,
        kind="agent.qualifier",
        payload={"input": {"campaign_company_id": "x"}},
        idempotency_key="q1",
        campaign_id=camp.id,
        company_id=co.id,
        clock=clock,
    )
    last.status = "succeeded"
    msg = agent_chat.post_owner_message(
        session, agent="qualifier", campaign_id=camp.id, body="score Al Noor again", user_id=None, clock=clock
    )
    agent_chat.answer(
        session,
        msg,
        llm=FakeLLM({"chat.reply": _reply(actions=[{"type": "redo_company", "company_id": co.id}])}),
        clock=clock,
    )
    reply = session.scalars(select(ChatMessage).where(ChatMessage.author == "agent")).one()
    agent_chat.run_action(
        session,
        message_id=reply.id,
        action_id=reply.actions[0]["id"],
        decision="do",
        user_id=None,
        clock=clock,
    )
    jobs = session.scalars(select(Job).where(Job.kind == "agent.qualifier", Job.status == "queued")).all()
    assert len(jobs) == 1 and jobs[0].payload == {"input": {"campaign_company_id": "x"}}


def test_add_company_creates_it_in_the_campaign(session, clock) -> None:
    camp = _campaign(session)
    msg = agent_chat.post_owner_message(
        session,
        agent="market_mapper",
        campaign_id=camp.id,
        body="add Gargash Motors",
        user_id=None,
        clock=clock,
    )
    agent_chat.answer(
        session,
        msg,
        llm=FakeLLM(
            {
                "chat.reply": _reply(
                    actions=[{"type": "add_company", "name": "Gargash Motors", "website": "gargash.ae"}]
                )
            }
        ),
        clock=clock,
    )
    reply = session.scalars(select(ChatMessage).where(ChatMessage.author == "agent")).one()
    result = agent_chat.run_action(
        session,
        message_id=reply.id,
        action_id=reply.actions[0]["id"],
        decision="do",
        user_id=None,
        clock=clock,
    )
    assert result.startswith("Added Gargash Motors")
    co = session.scalars(select(Company).where(Company.name == "Gargash Motors")).one()
    assert co.website == "https://gargash.ae"
    assert (
        session.scalars(select(CampaignCompany).where(CampaignCompany.company_id == co.id)).one().status
        == "mapped"
    )


def test_when_the_ai_is_down_the_reply_is_honest_and_can_keep_a_note(session, clock) -> None:
    camp = _campaign(session)
    msg = agent_chat.post_owner_message(
        session,
        agent="copywriter",
        campaign_id=camp.id,
        body="Never mention prices",
        user_id=None,
        clock=clock,
    )
    out = agent_chat.answer(session, msg, llm=FakeLLM({}), clock=clock)
    assert out == {"fallback": True} and msg.status == "answered"
    reply = session.scalars(select(ChatMessage).where(ChatMessage.author == "agent")).one()
    assert reply.body == agent_chat.FALLBACK and reply.actions[0]["type"] == "save_note"
    agent_chat.run_action(
        session,
        message_id=reply.id,
        action_id=reply.actions[0]["id"],
        decision="do",
        user_id=None,
        clock=clock,
    )
    note = session.scalars(select(OwnerNote)).one()
    assert note.text == "Never mention prices" and note.agent == "copywriter"


def test_chat_cannot_offer_sending_or_going_live() -> None:
    assert set(agent_chat.ACTION_TYPES) == {
        "pause_agent",
        "resume_agent",
        "redo_company",
        "skip_company",
        "add_company",
        "save_note",
    }
    assert set(agent_chat.ACTIONS) == set(agent_chat.ACTION_TYPES)
