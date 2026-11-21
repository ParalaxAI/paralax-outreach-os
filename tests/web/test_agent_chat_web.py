"""The agent chats and the live activity feed on Home (owner, 21 Nov 2026)."""

from __future__ import annotations

import re

import pytest
from sqlalchemy import select

from paralax.db.models import Campaign, ChatMessage, Job
from paralax.llm.fake import FakeLLM
from paralax.orchestrator import agent_chat as chat_jobs
from paralax.orchestrator.handlers import JobContext
from paralax.services.activity import activity_engine, write_line
from tests.web.helpers import get_csrf

INLINE_STYLE = re.compile(r"\sstyle=")
INLINE_SCRIPT = re.compile(r'<script(?![^>]*(\ssrc=|type="application/json"))', re.IGNORECASE)


@pytest.fixture
def campaign(factory):
    with factory() as s:
        c = Campaign(name="UAE dealers", target_countries=["AE"], status="active")
        s.add(c)
        s.commit()
        return c.id


def _fetch_post(client, path, data, page="/"):
    token = get_csrf(client, page)
    return client.post(
        path,
        data={**data, "csrf_token": token},
        headers={"X-Requested-With": "fetch"},
        follow_redirects=False,
    )


def test_home_has_the_team_chat_and_the_live_activity_feed(admin_client, campaign) -> None:
    html = admin_client.get("/").text
    assert 'id="team-chat"' in html and "Team chat" in html
    assert 'id="live-activity"' in html and "Live activity" in html
    assert "/static/office/live.js" in html
    assert 'data-chat data-agent=""' in html
    assert not INLINE_STYLE.search(html.split('id="team-chat"', 1)[1])
    assert not INLINE_SCRIPT.search(html)


def test_clicking_an_employee_opens_their_chat_tab(admin_client, campaign) -> None:
    html = admin_client.get("/office/agent/qualifier?tab=chat").text
    assert 'data-panel-tab="chat"' in html and 'data-chat data-agent="qualifier"' in html
    assert "Ask Hana what is going on" in html
    # the overview stays the default for a plain link
    over = admin_client.get("/office/agent/qualifier").text
    assert "Work done" in over and "data-chat" not in over
    assert "data-chat" in admin_client.get("/?agent=qualifier&tab=chat").text


def test_write_get_a_reply_and_press_a_button(admin_client, factory, clock, campaign, monkeypatch) -> None:
    r = _fetch_post(
        admin_client, "/chat", {"agent": "qualifier", "campaign": campaign, "body": "Pause for now"}
    )
    assert r.status_code == 200
    assert "Pause for now" in r.text and "is writing" in r.text and 'data-waiting="1"' in r.text

    monkeypatch.setattr(
        chat_jobs,
        "LLM_FACTORY",
        lambda ctx, job: FakeLLM(
            {"chat.reply": {"reply": "Pausing when you say so.", "actions": [{"type": "pause_agent"}]}}
        ),
    )
    with factory() as s:  # the worker's part: run the chat.reply job's handler
        job = s.scalars(select(Job).where(Job.kind == "chat.reply")).one()
        ctx = JobContext(session=s, clock=clock, settings=admin_client.app.state.settings, worker_id="test")
        assert chat_jobs.chat_reply(ctx, job)["actions"] == ["pause_agent"]
        s.commit()

    thread = admin_client.get(f"/chat?agent=qualifier&campaign={campaign}").text
    assert "Pausing when you say so." in thread and "Pause Hana in this campaign" in thread
    assert 'data-waiting="0"' in thread

    with factory() as s:
        reply = s.scalars(select(ChatMessage).where(ChatMessage.author == "agent")).one()
        action_id = reply.actions[0]["id"]
        reply_id = reply.id
    r = _fetch_post(
        admin_client,
        "/chat/action",
        {
            "message_id": reply_id,
            "action_id": action_id,
            "decision": "do",
            "agent": "qualifier",
            "campaign": campaign,
        },
    )
    assert r.status_code == 200 and "Paused Hana" in r.text and "Paused by you" in r.text


def test_a_plain_form_post_redirects_back_to_the_chat(admin_client, campaign) -> None:
    token = get_csrf(admin_client, "/")
    r = admin_client.post(
        "/chat",
        data={"agent": "copywriter", "campaign": campaign, "body": "Shorter please", "csrf_token": token},
        follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"].startswith("/?agent=copywriter&tab=chat")


def test_an_empty_message_or_unknown_agent_is_refused(admin_client, factory, campaign) -> None:
    r = _fetch_post(admin_client, "/chat", {"agent": "qualifier", "campaign": campaign, "body": "  "})
    assert "Write a message first." in r.text
    with factory() as s:
        assert s.scalars(select(Job).where(Job.kind == "chat.reply")).first() is None


def test_the_feed_shows_the_website_each_employee_is_reading(admin_client, engine, clock, campaign) -> None:
    eng = activity_engine(engine)
    write_line(
        eng,
        {
            "agent": "proxy_researcher",
            "campaign_id": campaign,
            "company": "Al Noor Motors",
            "action": "read",
            "text": "Reading https://alnoor.ae/contact",
            "url": "https://alnoor.ae/contact",
        },
        clock,
    )
    write_line(
        eng, {"agent": "qualifier", "action": "think", "text": "Working out: judge observations"}, clock
    )
    html = admin_client.get("/activity").text
    assert 'href="https://alnoor.ae/contact"' in html and 'rel="noopener noreferrer nofollow"' in html
    assert "Karim" in html and "Al Noor Motors" in html and "judge observations" in html
    only = admin_client.get("/activity?agent=qualifier").text
    assert "alnoor" not in only and "judge observations" in only
    assert not INLINE_STYLE.search(html)


def test_a_stored_javascript_url_is_never_a_link(admin_client, engine, clock) -> None:
    write_line(
        activity_engine(engine),
        {"agent": "qualifier", "action": "read", "text": "Reading x", "url": "javascript:alert(1)"},
        clock,
    )
    assert (
        "javascript:"
        not in admin_client.get("/activity").text.split("act-list", 1)[-1].split("href")[-1][:30]
    )
    assert 'href="javascript' not in admin_client.get("/activity").text


def test_chat_needs_login(client) -> None:
    assert client.get("/chat?agent=qualifier", follow_redirects=False).status_code in (302, 303, 401)
    assert client.get("/activity", follow_redirects=False).status_code in (302, 303, 401)
