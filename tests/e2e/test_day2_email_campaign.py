"""Day 2 definition of done, end to end on fakes (no keys, no network) with the REAL pipeline:

brief approved → Market Mapper (fake Places + websites, English/Arabic duplicates merged, role emails
verified) → Qualifier (P1/P2/P3 with evidence) → Proxy Researcher (fake Google reviews + website check:
findings with evidence) → Report Builder (one report per researched company) → target list approved →
Copywriter (a first-touch email per lead, claims linked to findings) → sample approved → every message goes
through the pool, all send gates and the outbox into the local seed mailbox (.eml) → a normal reply and a
STOP come back through the inbox poll; a stranger's email is ignored.
"""

from __future__ import annotations

from email import message_from_bytes, policy
from email.utils import parseaddr

import pytest
from sqlalchemy import func, select

from paralax import demo_day2
from paralax.adapters.impl import email_seed
from paralax.agents.conversation_manager import fakes as cm_fakes
from paralax.core.clock import FrozenClock
from paralax.core.config import Settings
from paralax.db.models import (
    Approval,
    CampaignCompany,
    Company,
    ContactPoint,
    Evidence,
    Finding,
    Job,
    Lead,
    Message,
    MessageClaim,
    Report,
    SendAttempt,
    Suppression,
    User,
)
from paralax.orchestrator.queue import enqueue
from paralax.orchestrator.sends import register_sender
from paralax.orchestrator.worker import Worker, load_handler_modules
from paralax.storage.blobs import BlobStore

WORLD = demo_day2.World(demo_day2.DUBAI_SHARJAH)


def _drain(factory, clock: FrozenClock, worker: Worker, max_rounds: int = 2000) -> None:
    for _ in range(max_rounds):
        if not worker.run_once():
            clock.advance(seconds=4)  # let delayed steps (research check, sample request) become due
            with factory() as s:
                if not s.scalar(select(func.count()).select_from(Job).where(Job.status == "queued")):
                    return
    raise AssertionError("the queue did not drain")


def _failed_jobs(factory) -> list[tuple[str, str]]:
    with factory() as s:
        return [(j.kind, j.last_error or "") for j in s.scalars(select(Job).where(Job.status == "failed"))]


@pytest.fixture
def seed_root(tmp_path, monkeypatch):
    load_handler_modules()  # the pipeline registers the default seed sender on import; re-bind it below
    root = tmp_path / "seed_mail"
    monkeypatch.setattr(email_seed, "DEFAULT_ROOT", root)
    register_sender("seed", email_seed.SeedEmailSender(root))
    yield root
    register_sender("seed", email_seed.SeedEmailSender())


@pytest.fixture
def fakes(tmp_path, monkeypatch):
    store = BlobStore(tmp_path / "blobs")  # evidence snapshots and report HTML stay under tmp_path
    monkeypatch.setattr("paralax.agents.proxy_researcher.persist.default_store", lambda: store)
    monkeypatch.setattr("paralax.agents.report_builder.persist.default_store", lambda: store)
    demo_day2.install_fakes(WORLD)
    cm_fakes.install_fake(demo_day2.LLM_LABEL)
    yield store
    demo_day2.restore_handlers()
    cm_fakes.restore()


def test_day2_email_campaign(factory, seed_root, fakes) -> None:
    clock = FrozenClock(demo_day2.START)  # Monday 10:00 Dubai: inside the UAE allowed hours
    with factory() as s:
        admin = User(name="Ronit", email="ronit@example.com", password_hash="unused", role="admin")  # noqa: S106
        s.add(admin)
        s.flush()
        demo_day2.qualify_agents(s, clock)  # test qualification for the FakeLLM's model config
        cm_fakes.qualify_fake(s, clock, demo_day2.LLM_LABEL)
        account = demo_day2.seed_account(s)
        camp = demo_day2.submit_and_approve_brief(
            s, name="UAE dealers: speed to lead", geography="Dubai and Sharjah", admin=admin, clock=clock
        )
        s.commit()
        admin_id, camp_id, account_addr = admin.id, camp.id, account.address

    worker = Worker(
        factory,
        worker_id="e2e-day2",
        clock=clock,
        settings=Settings(_env_file=None, paralax_env="test", pipeline_mode="real"),
    )
    _drain(factory, clock, worker)
    assert _failed_jobs(factory) == []

    # ---- research: companies, leads, scores, findings with evidence, reports
    with factory() as s:
        ccs = s.scalars(select(CampaignCompany).where(CampaignCompany.campaign_id == camp_id)).all()
        names = {s.get_one(Company, cc.company_id).name for cc in ccs}
        assert len(ccs) == 8, names  # 10 Places listings, two Arabic duplicates merged
        assert "الصقر للسيارات المستعملة" not in names and "Al Saqer Used Cars" in names
        prio = {s.get_one(Company, cc.company_id).name: cc.priority for cc in ccs}
        assert prio["Al Saqer Used Cars"] == 1, prio  # big + the sales-coordinator job post (hard intent)
        assert prio["Corner Cars"] == 3 and prio["Quick Deal Motors"] == 3, prio
        targets = [cc for cc in ccs if cc.priority in (1, 2)]
        assert len(targets) == 6, prio
        for cc in ccs:
            assert {"size", "hard_intent", "soft_intent"} <= set(cc.scores or {}), cc.scores
        leads = s.scalars(select(Lead).where(Lead.campaign_id == camp_id)).all()
        assert len(leads) == 8 and {lead.state for lead in leads} == {"new"}
        emails = s.scalars(select(ContactPoint).where(ContactPoint.channel == "email")).all()
        assert emails and all(cp.verification == "verified" for cp in emails)

        researched = s.scalars(
            select(Finding).where(Finding.campaign_id == camp_id, Finding.captured_by == "proxy_researcher")
        ).all()
        # the Qualifier runs after the research (owner, 14 Nov 2026): every mapped company is researched,
        # then scored; only the P1/P2 ones get a report
        assert {f.company_id for f in researched} == {cc.company_id for cc in ccs}
        for f in researched:
            assert f.source_url and f.observed_at is not None
            assert s.scalars(select(Evidence).where(Evidence.finding_id == f.id)).first() is not None
        assert {f.metric_key for f in researched} >= {"owner_response_rate", "whatsapp_click_to_chat"}
        # the merged dealer is researched on its main listing (240 ratings), not its Arabic duplicate
        rated = {f.company_id for f in researched if f.metric_key == "google_rating"}
        assert rated == {cc.company_id for cc in ccs}
        reports = s.scalars(
            select(Report).where(Report.campaign_company_id.in_([cc.id for cc in targets]))
        ).all()
        assert len(reports) == 6 and all(
            r.headline and r.body_html and r.headline_finding_id for r in reports
        )
        assert all(fakes.verify(r.blob_key) for r in reports)
        # "we measured N dealers" is citable: one measured peer_count finding per reported company
        peer = [f for f in s.scalars(select(Finding)) if f.metric_key == "peer_count"]
        assert {f.company_id for f in peer} == {cc.company_id for cc in targets}
        assert all(
            f.kind == "measured" and f.value_num == 6 and f.source_url.startswith("report:") for f in peer
        )

        # Gate 2 is waiting for a human; nothing drafted or sent yet.
        tl = s.scalars(select(Approval).where(Approval.kind == "target_list")).one()
        assert tl.status == "pending" and len(tl.snapshot["companies"]) == 6, tl.snapshot
        assert s.scalar(select(func.count(Message.id))) == 0
        decide = tl.id

    from paralax.services.campaigns import decide_approval

    with factory() as s:
        decide_approval(s, decide, user=s.get_one(User, admin_id), decision="approved", clock=clock)
        s.commit()
    _drain(factory, clock, worker)
    assert _failed_jobs(factory) == []

    # ---- Copywriter drafts, each claim linked to a finding; Gate 3 sample waiting
    with factory() as s:
        drafts = s.scalars(select(Message).where(Message.direction == "out")).all()
        assert len(drafts) == 6, [(m.lead_id, m.status) for m in drafts]
        skeletons = set()
        for m in drafts:
            claims = s.scalars(select(MessageClaim).where(MessageClaim.message_id == m.id)).all()
            assert claims and all(c.finding_id for c in claims), m.body
            assert m.status in ("draft", "in_sample") and m.is_first_touch
            # owner report 9 Nov: every draft is built on ITS company's findings, and is not one template
            # with the name swapped
            lead = s.get_one(Lead, m.lead_id)
            company_id = s.get_one(CampaignCompany, lead.campaign_company_id).company_id
            company = s.get_one(Company, company_id)
            own = [
                c
                for c in claims
                if (f := s.get(Finding, c.finding_id)) is not None and f.company_id == company_id
            ]
            assert len(own) >= 2, m.body
            assert all(c.claim_text in m.body for c in own)
            skeletons.add(m.body.replace(company.name, "<co>"))
        assert len(skeletons) >= 3, skeletons
        sample = s.scalars(select(Approval).where(Approval.kind == "message_sample")).one()
        assert sample.status == "pending" and sample.snapshot["batch_size"] == 6
        # Nothing has been sent before the human approves the sample.
        assert s.scalar(select(func.count(SendAttempt.id))) == 0
        assert not list(seed_root.rglob("*.eml"))
        sample_id = sample.id

    with factory() as s:
        approved = decide_approval(
            s, sample_id, user=s.get_one(User, admin_id), decision="approved", clock=clock
        )
        s.commit()
        approved_at = approved.decided_at
    _drain(factory, clock, worker)
    assert _failed_jobs(factory) == []

    # ---- sent through the pool, all gates and the outbox into the seed mailbox
    with factory() as s:
        out = s.scalars(select(Message).where(Message.direction == "out")).all()
        diag = [(m.status, (m.gate_results or {}).get("blocks")) for m in out]
        assert all(m.status == "sent" for m in out), diag
        files = sorted(seed_root.joinpath("sent").rglob("*.eml"))
        assert len(files) == len(out) == 6
        by_id = {}
        for f in files:
            eml = message_from_bytes(f.read_bytes(), policy=policy.default)
            by_id[eml["Message-ID"]] = eml
        for m in out:
            assert m.gate_results["allowed"] is True and m.gate_results["blocks"] == []
            assert m.sending_account_id and m.contact_point_id and m.sent_at >= approved_at
            assert "STOP" not in m.body  # no opt-out line on outgoing messages (owner, 16 Nov 2026)
            assert "http" not in m.body and "www." not in m.body  # no links in a first touch
            eml = by_id[m.provider_message_id]  # Message-ID header == provider_message_id
            cp = s.get_one(ContactPoint, m.contact_point_id)
            assert parseaddr(eml["To"])[1] == cp.value_normalized and eml["List-Unsubscribe"]
            body = eml.get_content()
            assert "STOP" not in body and "http" not in body  # no opt-out line (owner, 16 Nov 2026)
        # No duplicate sends: one outbox attempt per message.
        attempts = s.scalars(select(SendAttempt)).all()
        assert len(attempts) == len({a.message_id for a in attempts}) == 6
        assert all(a.status == "sent" for a in attempts)
        assert {s.get_one(Lead, m.lead_id).state for m in out} == {"contacted"}
        replier, stopper = out[0], out[1]
        replier_lead, stopper_lead = replier.lead_id, stopper.lead_id
        replier_to = s.get_one(ContactPoint, replier.contact_point_id).value_normalized
        stopper_to = s.get_one(ContactPoint, stopper.contact_point_id).value_normalized
        replies = [
            (replier_to, replier.provider_message_id, replier.subject, "Sounds interesting, send it over."),
            (stopper_to, stopper.provider_message_id, stopper.subject, "STOP"),
        ]

    # ---- replies come back through the inbox poll
    clock.advance(minutes=20)
    email_seed.write_reply(
        to_account=account_addr,
        from_address="buyer@stranger.example",
        in_reply_to="<not-ours@stranger.example>",
        subject="Is the Patrol still available?",
        text="Hi, is the car available?",
        root=seed_root,
        now=clock.now(),
    )
    for to, mid, subject, text in replies:
        clock.advance(minutes=1)
        email_seed.write_reply(
            to_account=account_addr,
            from_address=to,
            in_reply_to=mid,
            subject=subject,
            text=text,
            root=seed_root,
            now=clock.now(),
        )
    with factory() as s:
        enqueue(s, kind="inbox.poll", idempotency_key="e2e-day2-poll-1", clock=clock)
        s.commit()
    _drain(factory, clock, worker)
    assert _failed_jobs(factory) == []

    with factory() as s:
        inbound = s.scalars(select(Message).where(Message.direction == "in")).all()
        assert len(inbound) == 2  # the stranger's email was never stored
        assert {m.lead_id for m in inbound} == {replier_lead, stopper_lead}
        r_lead, x_lead = s.get_one(Lead, replier_lead), s.get_one(Lead, stopper_lead)
        assert r_lead.state == "replied"
        assert s.get_one(CampaignCompany, r_lead.campaign_company_id).company_lock_at is not None
        assert x_lead.state == "do_not_contact"
        assert s.scalars(select(Suppression).where(Suppression.reason == "opt_out")).all()
        # still exactly one send per message after the poll
        assert s.scalar(select(func.count(SendAttempt.id))) == 6
        assert len(list(seed_root.joinpath("sent").rglob("*.eml"))) == 6
