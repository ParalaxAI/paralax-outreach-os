"""Send-only LinkedIn campaigns (owner, 10 Dec 2026): upload, start, planner pacing, the profile check
before a request, company hold and the account caps. Invented people only."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from paralax.adapters.impl.chat_fake import FakeChatProvider
from paralax.db.models import (
    Alert,
    Approval,
    Brief,
    Campaign,
    CampaignAttachment,
    CampaignCompany,
    ContactPoint,
    Event,
    Job,
    Lead,
    Message,
    MessageBatch,
    SendingAccount,
)
from paralax.orchestrator import chat_sends
from paralax.orchestrator.errors import ChannelProblem
from paralax.orchestrator.send_planner import PLAN_KEY, plan_sends
from paralax.services import send_only as svc
from tests.integration import send_only_world as w


def _rng(seed: int) -> random.Random:
    return random.Random(seed)  # noqa: S311 - deterministic pacing jitter


MON_1000_DUBAI = datetime(2026, 11, 9, 6, 0, tzinfo=UTC)  # Mon 9 Nov 2026 10:00 Dubai


@pytest.fixture
def provider(clock):
    p = FakeChatProvider(channel="linkedin", now=clock.now())
    p.add_account(w.ACCOUNT_REF)
    previous = chat_sends._CHAT_SENDERS.get(("fake", "linkedin"))
    chat_sends.register_chat_sender("fake", "linkedin", p)
    yield p
    if previous is None:
        chat_sends._CHAT_SENDERS.pop(("fake", "linkedin"), None)
    else:
        chat_sends._CHAT_SENDERS[("fake", "linkedin")] = previous


def _notes(session, campaign_id):
    return list(
        session.scalars(
            select(Message)
            .join(Lead, Lead.id == Message.lead_id)
            .where(Lead.campaign_id == campaign_id, Message.linkedin_kind == "connection_note")
        )
    )


# ------------------------------------------------------------------------------------------ upload


def test_csv_upload_maps_headers_dedupes_and_records_already_sent(session, clock, tmp_path) -> None:
    world = w.make_world(session, clock)
    header = ["profile url", "FULL NAME", "Dealer", "designation", "Connection note", "#", "sent", "Sent at"]
    note = "Hi Rana, I follow Dune Motors Qq. Harman here, from Paralax. Happy to connect."
    rows = [
        ["https://linkedin.com/in/rana-q/?utm=x", "Rana Qasim", "Dune Motors Qq", "Owner", note, "2", "", ""],
        ["http://www.linkedin.com/in/rana-q", "Rana Copy", "Dune Motors Qq", "", "", "", "", ""],  # dup URL
        [
            "https://www.linkedin.com/in/omar-z",
            "Omar Zaki",
            "Sand Cars",
            "GM",
            "",
            "1",
            "Sent",
            "2026-11-08 10:00",
        ],
        ["https://www.linkedin.com/in/lina-k", "Lina Karam", "Sand Cars", "", "", "3", "skipped", ""],
        ["", "No Link", "Sand Cars", "", "", "", "", ""],
        ["https://www.linkedin.com/in/x-y", "Xavi Yunus", "", "", "", "", "", ""],
        ["https://www.linkedin.com/in/maybe", "May Be", "Sand Cars", "", "", "", "perhaps", ""],
    ]
    camp = session.get_one(Campaign, world.campaign_id)
    plan = svc.plan_upload(
        session, camp, svc.read_upload("list.csv", w.csv_bytes(rows, header)), now=clock.now()
    )
    s = plan.summary()
    assert (s["to_send"], s["already_sent"], s["marked_skipped"]) == (1, 1, 1)
    assert (s["duplicates"], s["missing"], s["unknown_status"]) == (1, 2, 1)
    assert plan.rows[0].name == "Omar Zaki"  # top order first
    res = svc.apply_upload(
        session,
        camp,
        plan,
        source_name="list.csv",
        user_id=world.admin_id,
        clock=clock,
        blob_dir=str(tmp_path),
    )
    session.commit()
    assert (res.added, res.to_send, res.already_sent, res.skipped) == (3, 1, 1, 1)
    notes = {m.contact_point_id: m for m in _notes(session, world.campaign_id)}
    cps = {cp.value_normalized: cp for cp in session.scalars(select(ContactPoint))}
    assert "linkedin.com/in/rana-q" in cps  # query, trailing slash and www gone
    sent = notes[cps["linkedin.com/in/omar-z"].id]
    assert sent.status == "sent" and sent.sending_account_id == world.account_id
    assert sent.sent_at.astimezone(w.svc.so.DUBAI).hour == 10
    assert session.get_one(Lead, sent.lead_id).state == "contacted"
    assert notes[cps["linkedin.com/in/lina-k"].id].status == "blocked"
    assert notes[cps["linkedin.com/in/rana-q"].id].status == "draft"  # not started yet
    assert notes[cps["linkedin.com/in/rana-q"].id].body == note
    # the already-sent request counts towards the account's caps (no provider call was made)
    from paralax.orchestrator.gates.runner import _linkedin_invite_counts

    acc = session.get_one(SendingAccount, world.account_id)
    assert _linkedin_invite_counts(session, acc, clock.now())[1] == 1
    # re-upload adds only new people
    plan2 = svc.plan_upload(
        session,
        camp,
        svc.read_upload("list.csv", w.csv_bytes([*rows, w.person_rows(1)[0]], header)),
        now=clock.now(),
    )
    assert plan2.summary()["to_send"] == 1 and len(plan2.already_in_campaign) == 3


def test_template_first_name_hey_there_and_failing_notes(session, clock, tmp_path) -> None:
    world = w.make_world(session, clock)
    rows = [
        [
            "https://www.linkedin.com/in/a1",
            "Dune Motors Aa",
            "Dune Motors Aa",
            "",
            "",
            "",
            "",
        ],  # company account
        ["https://www.linkedin.com/in/a2", "Karim Nassar", "Gulf Trading LLC", "", "", "", ""],
        [
            "https://www.linkedin.com/in/a3",
            "Huda Saleh",
            "Oasis Cars",
            "",
            "See https://x.example now",
            "",
            "",
        ],
        [
            "https://www.linkedin.com/in/a4",
            "Faris Odeh",
            "Palm Autos",
            "",
            "Hi Faris, free demo for Palm Autos?",
            "",
            "",
        ],
    ]
    plan, res = w.upload(session, clock, world, "l.xlsx", w.xlsx_bytes(rows), blob_dir=str(tmp_path))
    by_name = {r.name: r for r in plan.rows + plan.failing}
    assert by_name["Dune Motors Aa"].note.startswith("Hey there, I follow Dune Motors Aa")
    assert by_name["Karim Nassar"].note.startswith("Hi Karim, I follow Gulf Trading LLC")
    assert "it has a link" in by_name["Huda Saleh"].problems
    assert any("sales word" in p for p in by_name["Faris Odeh"].problems)
    assert res.to_send == 2 and len(plan.failing) == 2


def test_no_template_and_no_note_is_failing(session, clock, tmp_path) -> None:
    world = w.make_world(session, clock, settings={"template": ""})
    camp = session.get_one(Campaign, world.campaign_id)
    plan = svc.plan_upload(
        session, camp, svc.read_upload("l.csv", w.csv_bytes(w.person_rows(2))), now=clock.now()
    )
    assert len(plan.failing) == 2 and "no message template" in plan.failing[0].problems[0]


def test_zip_keeps_lists_and_attachments_and_ignores_mac_extras(session, clock, tmp_path) -> None:
    world = w.make_world(session, clock)
    body = w.zip_bytes(
        {
            "lists/part1.csv": w.csv_bytes(w.person_rows(2)),
            "lists/part2.xlsx": w.xlsx_bytes(w.person_rows(2, start=2)),
            "notes/brief.md": b"# Who these dealers are\n",
            "notes/readme.txt": b"plain notes",
            "__MACOSX/lists/._part1.csv": b"junk",
            ".DS_Store": b"junk",
            "tool.exe": b"MZ",
        }
    )
    plan, res = w.upload(session, clock, world, "bundle.zip", body, blob_dir=str(tmp_path))
    assert res.to_send == 4 and res.attachments == 2
    assert plan.ignored == ["tool.exe"]
    atts = svc.attachments(session, world.campaign_id)
    assert sorted(a.filename for a in atts) == ["notes/brief.md", "notes/readme.txt"]
    att, data = svc.attachment_bytes(session, world.campaign_id, atts[0].id, blob_dir=str(tmp_path))
    assert att is not None and data in (b"# Who these dealers are\n", b"plain notes")
    # the same files again are not stored twice
    w.upload(session, clock, world, "bundle.zip", body, blob_dir=str(tmp_path))
    assert session.scalar(
        select(CampaignAttachment.id).where(CampaignAttachment.filename == "notes/brief.md")
    )
    assert len(svc.attachments(session, world.campaign_id)) == 2


@pytest.mark.parametrize("bad", ["../evil.csv", "/etc/passwd.csv", "lists/../../x.md", "C:/win.md"])
def test_zip_with_an_unsafe_path_is_refused(bad) -> None:
    body = w.zip_bytes({"ok.csv": w.csv_bytes(w.person_rows(1)), bad: b"x"})
    with pytest.raises(svc.SendOnlyError, match="unsafe path"):
        svc.read_upload("bundle.zip", body)


def test_upload_limits() -> None:
    with pytest.raises(svc.SendOnlyError, match="25 MB"):
        svc.read_upload("big.csv", b"x" * (svc.UPLOAD_MAX_BYTES + 1))
    with pytest.raises(svc.SendOnlyError, match=".csv, .xlsx or .zip"):
        svc.read_upload("list.pdf", b"%PDF")


def test_already_sent_rows_need_the_account_first(session, clock, tmp_path) -> None:
    world = w.make_world(session, clock)
    camp = session.get_one(Campaign, world.campaign_id)
    svc.save_settings(
        session, camp, {**camp.options["send_only"], "account_id": ""}, user_id="u", clock=clock
    )
    rows = w.person_rows(1)
    rows[0][6] = "sent"
    plan = svc.plan_upload(session, camp, svc.read_upload("l.csv", w.csv_bytes(rows)), now=clock.now())
    with pytest.raises(svc.SendOnlyError, match="account they were sent from"):
        svc.apply_upload(
            session, camp, plan, source_name="l.csv", user_id="u", clock=clock, blob_dir=str(tmp_path)
        )


# ------------------------------------------------------------------------------------------ start


def test_start_approves_everything_and_never_researches(session, clock, tmp_path) -> None:
    world = w.make_world(session, clock)
    w.upload(session, clock, world, "l.csv", w.csv_bytes(w.person_rows(3)), blob_dir=str(tmp_path))
    assert w.start(session, clock, world) == 3
    camp = session.get_one(Campaign, world.campaign_id)
    brief = session.get_one(Brief, camp.approved_brief_id)
    assert camp.status == "active" and brief.approved_at is not None
    assert brief.limits["channels_allowed"] == ["linkedin"]
    assert session.scalars(select(Approval).where(Approval.subject_id == brief.id)).one().status == "approved"
    assert all(cc.in_approved_target_list for cc in session.scalars(select(CampaignCompany)))
    assert {m.status for m in _notes(session, world.campaign_id)} == {"approved"}
    assert session.scalars(select(MessageBatch)).one().status == "released"
    assert not session.scalars(
        select(Job).where(Job.kind.in_(("research.start", "agent.market_mapper")))
    ).all()
    with pytest.raises(svc.SendOnlyError, match="already started"):
        w.start(session, clock, world)
    # an upload after Start goes straight to "to send"
    w.upload(session, clock, world, "l2.csv", w.csv_bytes(w.person_rows(1, start=3)), blob_dir=str(tmp_path))
    assert sorted(m.status for m in _notes(session, world.campaign_id)) == ["approved"] * 4


def test_research_start_job_is_a_no_op_for_send_only(session, clock, factory) -> None:
    from paralax.orchestrator.handlers import JobContext
    from paralax.orchestrator.pipeline import research_start

    world = w.make_world(session, clock)
    job = Job(
        kind="research.start",
        payload={"campaign_id": world.campaign_id},
        idempotency_key="k",
        run_after=clock.now(),
    )
    ctx = JobContext(session=session, clock=clock, settings=None, worker_id="t", factory=factory)  # type: ignore[arg-type]
    assert research_start(ctx, job)["mode"] == "send_only"


# ------------------------------------------------------------------------------------------ planner


def _started(session, clock, tmp_path, *, rows, settings=None):
    world = w.make_world(session, clock, settings=settings)
    w.upload(session, clock, world, "l.csv", w.csv_bytes(rows), blob_dir=str(tmp_path))
    w.start(session, clock, world)
    return world


def test_planner_keeps_per_day_gap_order_and_one_per_company(session, clock, tmp_path) -> None:
    clock.set(MON_1000_DUBAI)
    rows = w.person_rows(12, per_company=2)
    world = _started(
        session, clock, tmp_path, rows=rows, settings={"per_day": 5, "gap_min": 20, "gap_max": 30}
    )
    plan_sends(session, clock, rng=_rng(1))
    session.commit()
    planned = [m for m in _notes(session, world.campaign_id) if m.status == "scheduled"]
    assert len(planned) == 5
    slots = sorted(datetime.fromisoformat(m.gate_results[PLAN_KEY]["slot"]) for m in planned)
    gaps = [(b - a).total_seconds() / 60 for a, b in zip(slots, slots[1:], strict=False)]
    assert all(20 <= g <= 31 for g in gaps), gaps
    leads = [session.get_one(Lead, m.lead_id) for m in planned]
    assert len({lead.campaign_company_id for lead in leads}) == 5  # one person per company a day
    ranks = sorted(m.gate_results["send_only"]["rank"] for m in planned)
    assert ranks == [0, 2, 4, 6, 8]  # top order first, second person of each company waits
    # idempotent: planning again adds nothing today
    plan_sends(session, clock, rng=_rng(2))
    assert len([m for m in _notes(session, world.campaign_id) if m.status == "scheduled"]) == 5


def test_planner_respects_days_hours_and_testing_mode(session, clock, tmp_path) -> None:
    from paralax.services.ops import set_go_live_hold

    clock.set(datetime(2026, 11, 14, 6, 0, tzinfo=UTC))  # Saturday 10:00 Dubai
    world = _started(session, clock, tmp_path, rows=w.person_rows(3))
    res = plan_sends(session, clock, rng=_rng(1))
    assert not res.planned  # Mon-Fri by default
    camp = session.get_one(Campaign, world.campaign_id)
    svc.save_settings(
        session, camp, {**camp.options["send_only"], "days": ["sat", "sun"]}, user_id="u", clock=clock
    )
    set_go_live_hold(session, held=True, user=None, actor="test", clock=clock)
    res = plan_sends(session, clock, rng=_rng(1))
    assert not res.planned and any("testing mode" in k for k in res.waiting)
    set_go_live_hold(session, held=False, user=session.get_one(w.User, world.admin_id), clock=clock)
    res = plan_sends(session, clock, rng=_rng(1))
    assert res.planned == 3  # owner, 10 Dec 2026 (D2): weekends when the campaign chooses them


def test_paused_campaign_plans_nothing_and_unschedules(session, clock, tmp_path) -> None:
    clock.set(MON_1000_DUBAI)
    world = _started(session, clock, tmp_path, rows=w.person_rows(3))
    plan_sends(session, clock, rng=_rng(1))
    camp = session.get_one(Campaign, world.campaign_id)
    assert svc.pause(session, camp, actor_id="u", clock=clock) == 3
    assert {m.status for m in _notes(session, world.campaign_id)} == {"approved"}
    assert not plan_sends(session, clock, rng=_rng(1)).planned
    svc.resume(session, camp, user_id="u", clock=clock)
    assert plan_sends(session, clock, rng=_rng(1)).planned == 3


# ------------------------------------------------------------------------------------------ sending


def _run(factory, clock, provider, until):
    from paralax.orchestrator.linkedin_rehearsal import play

    play(factory, clock, provider, until=until, rng=_rng(7))


def test_profile_check_skips_connected_pending_and_missing(
    session, clock, factory, provider, tmp_path
) -> None:
    clock.set(MON_1000_DUBAI)
    world = _started(session, clock, tmp_path, rows=w.person_rows(4), settings={"gap_min": 5, "gap_max": 6})
    provider.profiles["person-000"] = {"network_distance": "FIRST_DEGREE"}
    provider.profiles["person-001"] = {"invitation": {"type": "SENT", "status": "PENDING"}}
    provider.profiles["person-002"] = None
    _run(factory, clock, provider, until=clock.now() + timedelta(hours=3))
    with factory() as s:
        by_rank = {m.gate_results["send_only"]["rank"]: m for m in _notes(s, world.campaign_id)}
        assert [by_rank[i].gate_results["send_only"].get("why") for i in range(3)] == [
            "already connected",
            "a connection request is already waiting",
            "profile not found",
        ]
        assert by_rank[3].status == "sent"
        cp = s.get_one(ContactPoint, by_rank[3].contact_point_id)
        assert cp.provider_ref == "ACoAA-person-003"
        reads = s.scalars(select(Event).where(Event.type == "linkedin.profile_read")).all()
        assert len(reads) == 4
    assert [inv[1] for inv in provider.invitations] == ["ACoAA-person-003"]


def test_channel_problem_on_read_stops_account_and_campaign(
    session, clock, factory, provider, tmp_path
) -> None:
    clock.set(MON_1000_DUBAI)
    world = _started(session, clock, tmp_path, rows=w.person_rows(3))
    provider.fail_next = ChannelProblem("unipile v2 GET -> 401", account_id=w.ACCOUNT_REF)
    _run(factory, clock, provider, until=clock.now() + timedelta(hours=2))
    with factory() as s:
        assert s.get_one(SendingAccount, world.account_id).status == "paused"
        assert s.get_one(Campaign, world.campaign_id).status == "paused"
        assert s.scalars(select(Alert).where(Alert.kind == "send_only_stopped")).one()
        assert {m.status for m in _notes(s, world.campaign_id)} == {"approved"}  # nobody lost
    assert provider.invitations == []


def test_company_hold_after_an_accept(session, clock, factory, provider, tmp_path) -> None:
    clock.set(MON_1000_DUBAI)
    world = _started(session, clock, tmp_path, rows=w.person_rows(3, per_company=3))
    _run(factory, clock, provider, until=clock.now() + timedelta(hours=2))
    with factory() as s:
        sent = [m for m in _notes(s, world.campaign_id) if m.status == "sent"]
        assert len(sent) == 1  # one per company a day
        s.get_one(ContactPoint, sent[0].contact_point_id).linkedin_connected_at = clock.now()
        s.commit()
    clock.set(MON_1000_DUBAI + timedelta(days=1))
    _run(factory, clock, provider, until=clock.now() + timedelta(hours=9))
    with factory() as s:
        notes = _notes(s, world.campaign_id)
        assert sorted(m.status for m in notes) == ["blocked", "blocked", "sent"]
        held = [m for m in notes if m.status == "blocked"]
        assert all(m.gate_results["send_only"]["outcome"] == "held" for m in held)
        assert svc.counts(s, world.campaign_id)["held"] == 2
        assert svc.counts(s, world.campaign_id)["accepted"] == 1
    assert len(provider.invitations) == 1


def test_account_daily_cap_applies_across_campaign_per_day(
    session, clock, factory, provider, tmp_path
) -> None:
    """10 requests already sent today (the laptop run, from the list): with per_day 25 only 15 more go today;
    they count for the campaign and for the account's 25 a day (owner, 10 Dec 2026, D1)."""
    clock.set(MON_1000_DUBAI)
    rows = w.person_rows(40)
    for r in rows[:10]:
        r[6] = "sent"
    world = w.make_world(session, clock, settings={"per_day": 25, "gap_min": 3, "gap_max": 4, "end": "21:00"})
    w.upload(session, clock, world, "l.csv", w.csv_bytes(rows), blob_dir=str(tmp_path))
    w.start(session, clock, world)
    _run(factory, clock, provider, until=MON_1000_DUBAI + timedelta(hours=10))
    assert len(provider.invitations) == 15
