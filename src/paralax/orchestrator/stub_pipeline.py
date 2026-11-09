"""Day-1 stub pipeline: proves the orchestration end to end before the real agents land (Day 2+).

`research.start` (queued when a brief is approved) creates three demo companies with one lead each and a
measured finding, then asks for target-list approval. After a human approves the target list, each lead
walks a scripted path. Every outbound step goes through the real send path (all gates + outbox + fake
email sender); inbound steps go through the real inbound handler (opt-out → suppressed everywhere).

Paths cover the happy path and every side exit:
  won:   contacted → engaged → replied → warm → meeting_booked → proposal_sent → won
  lost:  contacted → replied → lost
  stop:  contacted → cold → contacted (recycled) → inbound "STOP" → do_not_contact → a further send is BLOCKED
The real Market Mapper / Qualifier / Proxy Researcher / Copywriter replace `research.start` on Day 2.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select

from paralax.core.clock import Clock
from paralax.db.events import record_event, transition_lead
from paralax.db.models import (
    AccountPool,
    Campaign,
    CampaignCompany,
    Company,
    ContactPoint,
    Finding,
    Lead,
    Message,
    MessageBatch,
    MessageClaim,
    Person,
    SendingAccount,
)
from paralax.orchestrator.handlers import JobContext, handler
from paralax.orchestrator.queue import enqueue

STEP_DELAY = timedelta(seconds=3)

DEMO_COMPANIES = [
    ("Falcon Demo Motors", "falcon-demo-motors.example", "won"),
    ("Oasis Demo Clinic", "oasis-demo-clinic.example", "lost"),
    ("Marina Demo Realty", "marina-demo-realty.example", "stop"),
]

PATHS: dict[str, list[str]] = {
    "won": ["send", "engaged", "reply", "warm", "meeting_booked", "proposal_sent", "won"],
    "lost": ["send", "reply", "lost"],
    "stop": ["send", "cold", "send", "reply_stop", "send_after_stop"],
}

OPT_OUT = "Reply STOP to opt out."


def _fake_account(session, clock: Clock) -> SendingAccount:  # type: ignore[no-untyped-def]
    acc = session.scalars(select(SendingAccount).where(SendingAccount.provider == "fake")).first()
    if acc:
        return acc
    pool = AccountPool(channel="email", name="Demo pool (fake sender)")
    session.add(pool)
    session.flush()
    acc = SendingAccount(
        pool_id=pool.id,
        channel="email",
        provider="fake",
        address="ali@paralax-demo.example",
        display_name="Paralax AI test inbox",
        status="active",
        prewarmed=True,
        timezone="Asia/Dubai",
        default_daily_volume=25,
        current_daily_volume=25,
    )
    session.add(acc)
    session.flush()
    return acc


@handler("stub.research_start")
def research_start(ctx: JobContext, job) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    s, clock = ctx.session, ctx.clock
    campaign = s.get_one(Campaign, job.payload.get("campaign_id") or job.campaign_id)
    _fake_account(s, clock)
    created = []
    for name, domain, path in DEMO_COMPANIES:
        company = Company(
            name=name,
            normalized_domain=domain,
            website=f"https://{domain}",
            country="AE",
            city="Dubai",
            sources=["stub:day1"],
        )
        s.add(company)
        s.flush()
        cc = CampaignCompany(campaign_id=campaign.id, company_id=company.id, priority=1, status="qualified")
        person = Person(company_id=company.id, full_name="", title="Enquiries", is_company_contact=True)
        s.add_all([cc, person])
        s.flush()
        s.add(
            ContactPoint(
                company_id=company.id,
                person_id=person.id,
                channel="email",
                value_normalized=f"info@{domain}",
                source=f"https://{domain}/contact",
                verification="verified",
                verified_at=clock.now(),
                verifier="stub",
            )
        )
        s.add(
            Finding(
                campaign_id=campaign.id,
                company_id=company.id,
                kind="measured",
                method="website_check",
                metric_key="enquiry_form_reply",
                text=f"We sent an enquiry via {name}'s website and timed the reply",
                observed_at=clock.now() - timedelta(days=1),
                source_url=f"https://{domain}/contact",
                captured_by="stub:proxy_researcher",
            )
        )
        lead = Lead(
            campaign_id=campaign.id,
            person_id=person.id,
            campaign_company_id=cc.id,
            wave=1,
            buying_role="company_contact",
        )
        s.add(lead)
        s.flush()
        created.append({"company": name, "campaign_company_id": cc.id, "lead_id": lead.id, "path": path})

    from paralax.orchestrator.queue import set_waiting
    from paralax.services.target_lists import request_target_list_approval

    approval = request_target_list_approval(
        s,
        campaign_id=campaign.id,
        campaign_company_ids=[c["campaign_company_id"] for c in created],
        requested_by="stub:research",
        clock=clock,
    )
    # Drafting waits until a human approves the target list (Gate 2).
    draft = enqueue(
        s,
        kind="stub.draft_batch",
        payload={
            "campaign_id": campaign.id,
            "leads": [{"lead_id": c["lead_id"], "path": c["path"]} for c in created],
        },
        idempotency_key=f"stub.draft_batch:{campaign.id}",
        campaign_id=campaign.id,
        clock=clock,
    )
    set_waiting(s, draft, f"approval:{approval.id}")
    record_event(
        s,
        entity_type="campaign",
        entity_id=campaign.id,
        type="research.stub_completed",
        actor_type="agent",
        actor_id="stub:research",
        campaign_id=campaign.id,
        payload={"companies": len(created), "target_list_approval_id": approval.id},
        clock=clock,
    )
    return {"created": created, "target_list_approval_id": approval.id}


def _compose_first_touch(  # type: ignore[no-untyped-def]
    s, lead: Lead, clock: Clock, step: int, *, batch_id: str | None = None, status: str = "approved"
) -> Message:
    cc = s.get_one(CampaignCompany, lead.campaign_company_id)
    company = s.get_one(Company, cc.company_id)
    finding = s.scalars(select(Finding).where(Finding.company_id == company.id)).first()
    cp = s.scalars(select(ContactPoint).where(ContactPoint.person_id == lead.person_id)).first()
    account = s.scalars(select(SendingAccount).where(SendingAccount.provider == "fake")).first()
    if step == 0:
        body = (
            "Hi, Ali from Paralax here.\n\n"
            f"We sent an enquiry to {company.name} through your website last week and timed how long the "
            f"reply took. Would you like to see how you compare with others in Dubai?\n\n{OPT_OUT}"
        )
    else:  # re-engagement after fresh research: new angle, new wording (one-to-one rule)
        body = (
            "Hello again from Ali at Paralax.\n\n"
            f"Since my last note we repeated our check on {company.name}'s website enquiry flow, and the "
            f"picture has changed. Shall I share the updated comparison?\n\n{OPT_OUT}"
        )
    msg = Message(
        lead_id=lead.id,
        sequence_step=step,
        channel="email",
        direction="out",
        sending_account_id=account.id if account else None,
        contact_point_id=cp.id if cp else None,
        subject=f"{company.name}: your enquiry reply time",
        body=body,
        is_first_touch=step == 0,
        status=status,
        batch_id=batch_id,
    )
    s.add(msg)
    s.flush()
    if finding:
        s.add(
            MessageClaim(
                message_id=msg.id,
                claim_text="timed how long the" if step == 0 else "repeated our check",
                about="prospect",
                finding_id=finding.id,
            )
        )
    return msg


def _inbound(s, lead: Lead, text: str, clock: Clock) -> Message:  # type: ignore[no-untyped-def]
    msg = Message(
        lead_id=lead.id,
        channel="email",
        direction="in",
        body=text,
        status="delivered",
        received_at=clock.now(),
    )
    s.add(msg)
    s.flush()
    return msg


@handler("stub.draft_batch")
def draft_batch(ctx: JobContext, job) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    """Stub Copywriter: one first-touch email per lead in a batch, then ask a human to approve a sample."""
    from paralax.orchestrator.queue import set_waiting
    from paralax.services.batches import request_sample_approval

    s, clock = ctx.session, ctx.clock
    campaign_id = job.payload["campaign_id"]
    batch = MessageBatch(campaign_id=campaign_id, channel="email", planned_for=clock.now().date().isoformat())
    s.add(batch)
    s.flush()
    for item in job.payload["leads"]:
        lead = s.get_one(Lead, item["lead_id"])
        _compose_first_touch(s, lead, clock, 0, batch_id=batch.id, status="draft")
    approval = request_sample_approval(s, batch, requested_by="stub:copywriter", clock=clock)
    # The walks (and their first sends) wait for the human sample approval (Gate 3).
    for item in job.payload["leads"]:
        walk = enqueue(
            s,
            kind="stub.walk_lead",
            payload={"lead_id": item["lead_id"], "path": item["path"], "step": 0},
            idempotency_key=f"stub.walk_lead:{item['lead_id']}:0",
            lead_id=item["lead_id"],
            campaign_id=campaign_id,
            clock=clock,
        )
        set_waiting(s, walk, f"approval:{approval.id}")
    return {"batch_id": batch.id, "sample_approval_id": approval.id}


@handler("stub.walk_lead")
def walk_lead(ctx: JobContext, job) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    s, clock = ctx.session, ctx.clock
    lead = s.get_one(Lead, job.payload["lead_id"])
    path, step = job.payload["path"], int(job.payload["step"])
    actions = PATHS[path]
    if step >= len(actions):
        return {"done": True}
    action = actions[step]
    result: dict[str, Any] = {"action": action}
    cc = s.get_one(CampaignCompany, lead.campaign_company_id)

    if action in ("send", "send_after_stop"):
        msg = None
        if step == 0:  # the first touch was drafted in the approved batch
            msg = s.scalars(
                select(Message).where(Message.lead_id == lead.id, Message.is_first_touch.is_(True))
            ).first()
        if msg is None:
            msg = _compose_first_touch(s, lead, clock, step)
        enqueue(
            s,
            kind="message.send",
            payload={"message_id": msg.id},
            idempotency_key=f"message.send:{msg.id}",
            lead_id=lead.id,
            campaign_id=lead.campaign_id,
            company_id=cc.company_id,
            clock=clock,
        )
        result["message_id"] = msg.id
    elif action in ("reply", "reply_stop"):
        from paralax.orchestrator.inbound import process_inbound

        text = "STOP" if action == "reply_stop" else "Yes, send it please."
        result.update(
            process_inbound(s, lead=lead, message=_inbound(s, lead, text, clock), clock=clock, job_id=job.id)
        )
        cc.company_lock_at = None  # demo only: the stub Conversation Manager has replanned
    else:
        if lead.state == action:
            result["skipped"] = "already there"
        else:
            transition_lead(
                s,
                lead,
                action,
                actor_type="agent",
                actor_id="stub:conversation_manager",
                reason=f"stub path {path}",
                job_id=job.id,
                clock=clock,
            )

    if step + 1 < len(actions):
        enqueue(
            s,
            kind="stub.walk_lead",
            payload={"lead_id": lead.id, "path": path, "step": step + 1},
            idempotency_key=f"stub.walk_lead:{lead.id}:{step + 1}",
            run_after=clock.now() + STEP_DELAY,
            lead_id=lead.id,
            campaign_id=lead.campaign_id,
            company_id=cc.company_id,
            clock=clock,
        )
    return result
