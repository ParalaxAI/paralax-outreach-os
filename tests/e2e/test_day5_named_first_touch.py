"""Day 5, end to end on fakes with the REAL pipeline: brief → research → Report Builder → target list approved
→ Buyer Mapper (Al Saqer's owner, named on the dealer's own team page) → Contact Finder (his email guessed and
verified; company contacts as before) → Person Profiler (a card with a sourced, recent hook from a press
article) → Copywriter (a first touch to Khalid by first name, the personal line CITED to the hook's finding)
→ sample approved → every message through the pool, all send gates and the outbox into the seed mailbox.

And the fallback: with the Buyer Mapper and Person Profiler NOT qualified the pipeline does not stall; it
records why and drafts company-level messages exactly as on Day 4.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from paralax import demo_day2, demo_day5
from paralax.adapters.impl import email_seed
from paralax.core.clock import FrozenClock
from paralax.core.config import Settings
from paralax.db.models import (
    Approval,
    CampaignCompany,
    Company,
    ContactPoint,
    Event,
    Finding,
    Job,
    Lead,
    Message,
    MessageClaim,
    Person,
    SendAttempt,
    User,
)
from paralax.orchestrator.sends import register_sender
from paralax.orchestrator.worker import Worker, load_handler_modules
from paralax.services.campaigns import decide_approval
from paralax.storage.blobs import BlobStore

WORLD = demo_day5.World5()


def _drain(factory, clock: FrozenClock, worker: Worker, max_rounds: int = 3000) -> None:
    for _ in range(max_rounds):
        if not worker.run_once():
            clock.advance(seconds=4)
            with factory() as s:
                if not s.scalar(select(func.count()).select_from(Job).where(Job.status == "queued")):
                    return
    raise AssertionError("the queue did not drain")


def _failed_jobs(factory) -> list[tuple[str, str]]:
    with factory() as s:
        return [(j.kind, j.last_error or "") for j in s.scalars(select(Job).where(Job.status == "failed"))]


@pytest.fixture
def seed_root(tmp_path, monkeypatch):
    load_handler_modules()
    root = tmp_path / "seed_mail"
    monkeypatch.setattr(email_seed, "DEFAULT_ROOT", root)
    register_sender("seed", email_seed.SeedEmailSender(root))
    yield root
    register_sender("seed", email_seed.SeedEmailSender())


@pytest.fixture
def fakes(tmp_path, monkeypatch):
    store = BlobStore(tmp_path / "blobs")
    monkeypatch.setattr("paralax.agents.proxy_researcher.persist.default_store", lambda: store)
    monkeypatch.setattr("paralax.agents.report_builder.persist.default_store", lambda: store)
    monkeypatch.setattr("paralax.agents.buyer_mapper.research.SLEEP", lambda s: None)  # no human pacing
    demo_day5.install_fakes(WORLD)
    yield store
    demo_day5.restore_handlers()


def _start(factory, clock, *, qualify: tuple[str, ...]):
    with factory() as s:
        admin = User(name="Ronit", email="ronit@example.com", password_hash="unused", role="admin")  # noqa: S106
        s.add(admin)
        s.flush()
        demo_day5.qualify_agents(s, clock, qualify)
        demo_day2.seed_account(s)
        camp = demo_day2.submit_and_approve_brief(
            s, name="UAE dealers: named people", geography="Dubai and Sharjah", admin=admin, clock=clock
        )
        s.commit()
        return admin.id, camp.id


def _worker(factory, clock) -> Worker:
    return Worker(
        factory,
        worker_id="e2e-day5",
        clock=clock,
        settings=Settings(_env_file=None, paralax_env="test", pipeline_mode="real"),
    )


def _approve(factory, clock, admin_id: str, kind: str) -> None:
    with factory() as s:
        ap = s.scalars(select(Approval).where(Approval.kind == kind, Approval.status == "pending")).one()
        decide_approval(s, ap.id, user=s.get_one(User, admin_id), decision="approved", clock=clock)
        s.commit()


def test_named_first_touch_cites_the_hook_end_to_end(factory, seed_root, fakes) -> None:
    clock = FrozenClock(demo_day2.START)
    admin_id, camp_id = _start(factory, clock, qualify=demo_day5.DAY5_AGENTS)
    worker = _worker(factory, clock)
    _drain(factory, clock, worker)
    assert _failed_jobs(factory) == []

    with factory() as s:  # test data: a press article about Al Saqer (a public fact with a source + date)
        saqer = s.scalars(select(Company).where(Company.name == "Al Saqer Used Cars")).one()
        press = demo_day5.add_press_finding(s, campaign_id=camp_id, company_id=saqer.id, clock=clock)
        s.commit()
        saqer_id, press_id = saqer.id, press.id
    _approve(factory, clock, admin_id, "target_list")
    _drain(factory, clock, worker)
    assert _failed_jobs(factory) == []

    with factory() as s:
        kinds = {j.kind for j in s.scalars(select(Job))}
        assert {"agent.buyer_mapper", "agent.contact_finder", "agent.person_profiler"} <= kinds
        assert not s.scalars(select(Event).where(Event.type == "pipeline.agent_skipped")).all()
        # Buyer Mapper: the owner, named on the team page, is a wave-1 lead
        khalid = s.scalars(select(Person).where(Person.full_name == "Khalid Al Saqer")).one()
        lead = s.scalars(select(Lead).where(Lead.person_id == khalid.id)).one()
        assert lead.wave == 1 and lead.state == "new"
        # Contact Finder: his email guessed on the dealer's domain and verified
        cp = s.scalars(
            select(ContactPoint).where(ContactPoint.person_id == khalid.id, ContactPoint.channel == "email")
        ).one()
        assert cp.verification == "verified" and cp.value_normalized.endswith("@saqercars.example")
        # Person Profiler: a card with a sourced, recent hook from the press article
        card = khalid.card
        assert card["card_version"] and not card.get("identity_uncertain")
        hook = card["hooks"][0]
        assert hook["source_url"] == demo_day5.PRESS_URL and hook["source"] == f"F:{press_id}"

        # Copywriter: Khalid gets a named first touch; the personal line cites the press finding
        drafts = s.scalars(select(Message).where(Message.direction == "out")).all()
        mine = [m for m in drafts if m.lead_id == lead.id]
        assert len(mine) == 1, [(m.lead_id, m.status) for m in drafts]
        m = mine[0]
        assert m.body.startswith("Hi Khalid,") and "I read that Al Saqer Used Cars opens" in m.body
        claims = s.scalars(select(MessageClaim).where(MessageClaim.message_id == m.id)).all()
        assert press_id in {c.finding_id for c in claims}
        hook_claim = next(c for c in claims if c.finding_id == press_id)
        assert hook_claim.claim_text in m.body and hook_claim.about == "prospect"
        # the company inbox at Al Saqer is not written to as well: the named owner was reached
        saqer_leads = {
            x.id
            for x in s.scalars(
                select(Lead)
                .join(CampaignCompany, CampaignCompany.id == Lead.campaign_company_id)
                .where(CampaignCompany.company_id == saqer_id)
            )
        }
        assert {d.lead_id for d in drafts if d.lead_id in saqer_leads} == {lead.id}
        # the other approved dealers still get their company-level message (Day-4 behaviour)
        assert len(drafts) == 6
        msg_id = m.id

    _approve(factory, clock, admin_id, "message_sample")
    _drain(factory, clock, worker)
    assert _failed_jobs(factory) == []

    with factory() as s:
        out = s.scalars(select(Message).where(Message.direction == "out")).all()
        diag = [(x.status, (x.gate_results or {}).get("blocks")) for x in out]
        assert all(x.status == "sent" for x in out), diag
        m = s.get_one(Message, msg_id)
        assert m.gate_results["allowed"] is True and m.gate_results["blocks"] == []
        assert s.get_one(ContactPoint, m.contact_point_id).person_id == khalid.id
        assert s.scalar(select(func.count(SendAttempt.id))) == 6
        assert len(list(seed_root.joinpath("sent").rglob("*.eml"))) == 6


def test_unqualified_day5_agents_fall_back_to_company_level(factory, seed_root, fakes) -> None:
    clock = FrozenClock(demo_day2.START)
    admin_id, camp_id = _start(factory, clock, qualify=demo_day2.AGENTS)  # BM + profiler NOT qualified
    worker = _worker(factory, clock)
    _drain(factory, clock, worker)
    _approve(factory, clock, admin_id, "target_list")
    _drain(factory, clock, worker)
    assert _failed_jobs(factory) == []

    with factory() as s:
        kinds = {j.kind for j in s.scalars(select(Job))}
        assert "agent.buyer_mapper" not in kinds and "agent.person_profiler" not in kinds
        skipped = s.scalars(select(Event).where(Event.type == "pipeline.agent_skipped")).all()
        assert [e.payload["agent"] for e in skipped] == ["buyer_mapper"]
        assert "not qualified" in skipped[0].payload["why"]
        assert not s.scalars(select(Person).where(Person.is_company_contact.is_(False))).all()
        drafts = s.scalars(select(Message).where(Message.direction == "out")).all()
        assert len(drafts) == 6
        for m in drafts:
            person = s.get_one(Person, s.get_one(Lead, m.lead_id).person_id)
            assert person.is_company_contact and " team," in m.body.splitlines()[0]
            claims = s.scalars(select(MessageClaim).where(MessageClaim.message_id == m.id)).all()
            assert claims and all(c.finding_id for c in claims)
        assert not s.scalars(select(Finding).where(Finding.kind == "hook")).all()

    _approve(factory, clock, admin_id, "message_sample")
    _drain(factory, clock, worker)
    assert _failed_jobs(factory) == []
    with factory() as s:
        assert {m.status for m in s.scalars(select(Message).where(Message.direction == "out"))} == {"sent"}
