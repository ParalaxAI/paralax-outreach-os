"""A realistic, fully compliant first-touch message and everything around it, for guardrail tests.

`build_world()` creates: an active campaign with an approved brief, a UAE company in the approved target
list (plus a second campaign company, for the wrong-recipient check), a person + lead, a verified contact
point, an active sending account in an active pool, a thread, a measured finding, a released batch and a
compliant message with its claims. Each guardrail test changes ONE thing and expects a block.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from paralax.core.clock import FrozenClock
from paralax.db.models import (
    AccountPool,
    Brief,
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
    Thread,
)
from paralax.orchestrator.gates.base import GateReport
from paralax.orchestrator.gates.runner import run_send_gates

PROSPECT_CLAIM = "your team took 126 minutes to answer a WhatsApp enquiry"
OFFER_CLAIM = "We can get that under 2 minutes"
BODY = (
    f"Hi Feras, we mystery-shopped Acme Motors last week: {PROSPECT_CLAIM}. {OFFER_CLAIM}. "
    "Want to see how you compare with nearby dealers?\n\n"
    "Ronit, Paralax\n"
    "Reply STOP to opt out."
)
SUBJECT = "Acme Motors: WhatsApp reply time"

CONTACT_VALUES = {
    "email": "feras@acmemotors.ae",
    "whatsapp": "+971501234567",
    "linkedin": "linkedin.com/in/ferashaddad",
}
ACCOUNT_ADDRESSES = {
    "email": "ronit@paralax-mail.com",
    "whatsapp": "+971509999999",
    "linkedin": "ronit-paralax",
}


def _pt() -> str:
    return f"pt-{uuid.uuid4().hex[:12]}"


@dataclass
class World:
    session: Session
    clock: FrozenClock
    channel: str
    campaign: Campaign
    brief: Brief
    company: Company
    cc: CampaignCompany
    other_company: Company
    other_cc: CampaignCompany
    person: Person
    lead: Lead
    cp: ContactPoint
    pool: AccountPool
    account: SendingAccount
    thread: Thread
    batch: MessageBatch
    finding: Finding
    message: Message
    claims: list[MessageClaim]
    other_person: Person
    other_lead: Lead
    other_cp: ContactPoint
    extras: dict[str, Any] = field(default_factory=dict)

    @property
    def now(self) -> datetime:
        return self.clock.now()

    def run(self, **extras: Any) -> GateReport:
        self.session.flush()
        return run_send_gates(self.session, self.message, clock=self.clock, extras={**self.extras, **extras})

    def set_body(self, body: str) -> None:
        self.message.body = body

    def add_claim(
        self, claim_text: str, *, about: str = "prospect", finding_id: str | None = None
    ) -> MessageClaim:
        c = MessageClaim(
            message_id=self.message.id, claim_text=claim_text, about=about, finding_id=finding_id
        )
        self.session.add(c)
        self.session.flush()
        self.claims.append(c)
        return c

    def add_finding(self, **kw: Any) -> Finding:
        base: dict[str, Any] = dict(
            campaign_id=self.campaign.id,
            company_id=self.company.id,
            kind="measured",
            method="mystery_shop",
            metric_key="x",
            value_num=None,
            unit="",
            text="",
            observed_at=self.now - timedelta(days=3),
            stale_after=self.now + timedelta(days=60),
            source_url="",
        )
        base.update(kw)
        f = Finding(**base)
        self.session.add(f)
        self.session.flush()
        return f

    def add_sent(
        self,
        *,
        lead: Lead | None = None,
        body: str = "Earlier note, unrelated wording entirely.",
        channel: str | None = None,
        account: SendingAccount | None = None,
        sent_at: datetime | None = None,
        status: str = "sent",
        is_first_touch: bool = False,
        step: int = 0,
    ) -> Message:
        lead = lead or self.lead
        m = Message(
            lead_id=lead.id,
            sequence_step=step,
            channel=channel or self.channel,
            direction="out",
            sending_account_id=(account or self.account).id,
            body=body,
            status=status,
            sent_at=sent_at or (self.now - timedelta(hours=1)),
            is_first_touch=is_first_touch,
        )
        self.session.add(m)
        self.session.flush()
        return m

    def add_account(self, *, status: str = "active", channel: str | None = None) -> SendingAccount:
        a = SendingAccount(
            pool_id=self.pool.id,
            channel=channel or self.channel,
            provider="fake",
            address=f"acct-{uuid.uuid4().hex[:8]}",
            display_name="Harman",
            status=status,
        )
        self.session.add(a)
        self.session.flush()
        return a


def build_world(session: Session, clock: FrozenClock, *, channel: str = "email") -> World:
    now = clock.now()
    s = session

    camp = Campaign(
        name="UAE dealers: WhatsApp response",
        status="active",
        timezone="Asia/Dubai",
        target_countries=["AE"],
        lawful_basis="legitimate interest (B2B, public business contacts)",
    )
    s.add(camp)
    s.flush()
    brief = Brief(
        campaign_id=camp.id,
        version=1,
        direction="Dealers lose leads because WhatsApp enquiries wait hours for a reply",
        offer="WhatsApp lead-handling system: instant first reply, under 2 minutes, 20-minute call",
        geography="UAE",
        goal_number=10,
        goal_metric="meetings",
        limits={
            "channels_allowed": ["email", "whatsapp", "linkedin"],
            "do_not_target": ["Bad Corp", "blocked-dealer.ae"],
            "languages": ["en", "ar"],
        },
        approved_at=now - timedelta(days=1),
    )
    s.add(brief)
    s.flush()
    camp.approved_brief_id = brief.id

    company = Company(
        name="Acme Motors LLC",
        normalized_domain="acmemotors.ae",
        website="https://acmemotors.ae",
        city="Dubai",
        country="AE",
    )
    other = Company(
        name="Zenith Autos",
        normalized_domain="zenithautos.ae",
        website="https://zenithautos.ae",
        city="Sharjah",
        country="AE",
    )
    s.add_all([company, other])
    s.flush()
    cc = CampaignCompany(
        campaign_id=camp.id,
        company_id=company.id,
        priority=1,
        in_approved_target_list=True,
        status="qualified",
    )
    other_cc = CampaignCompany(
        campaign_id=camp.id, company_id=other.id, priority=2, in_approved_target_list=True, status="qualified"
    )
    s.add_all([cc, other_cc])
    s.flush()

    person = Person(company_id=company.id, full_name="Feras Haddad", title="Sales Manager")
    other_person = Person(company_id=other.id, full_name="Omar Saleh", title="General Manager")
    s.add_all([person, other_person])
    s.flush()
    lead = Lead(campaign_id=camp.id, person_id=person.id, campaign_company_id=cc.id, state="new")
    other_lead = Lead(
        campaign_id=camp.id, person_id=other_person.id, campaign_company_id=other_cc.id, state="new"
    )
    s.add_all([lead, other_lead])
    s.flush()

    cp = ContactPoint(
        person_id=person.id,
        company_id=company.id,
        channel=channel,
        value_normalized=CONTACT_VALUES[channel],
        source="https://acmemotors.ae/contact",
        verification="verified",
        verified_at=now - timedelta(days=1),
        verifier="fake",
        publicly_listed=True,
    )
    other_values = {
        "email": "omar@zenithautos.ae",
        "whatsapp": "+971502222222",
        "linkedin": "linkedin.com/in/omarsaleh",
    }
    other_cp = ContactPoint(
        person_id=other_person.id,
        company_id=other.id,
        channel=channel,
        value_normalized=other_values[channel],
        verification="verified",
        publicly_listed=True,
    )
    s.add_all([cp, other_cp])

    pool = AccountPool(channel=channel, name=f"{channel} pool", status="active")
    s.add(pool)
    s.flush()
    account = SendingAccount(
        pool_id=pool.id,
        channel=channel,
        provider="fake",
        address=ACCOUNT_ADDRESSES[channel],
        display_name="Ronit Pahuja",
        status="active",
        current_daily_volume=25,
        timezone="Asia/Dubai",
    )
    s.add(account)
    s.flush()
    thread = Thread(lead_id=lead.id, channel=channel, sending_account_id=account.id, provider_thread_id=_pt())
    batch = MessageBatch(
        campaign_id=camp.id, channel=channel, planned_for=now.date().isoformat(), status="released"
    )
    s.add_all([thread, batch])
    s.flush()

    finding = Finding(
        campaign_id=camp.id,
        company_id=company.id,
        kind="measured",
        method="mystery_shop",
        metric_key="whatsapp_first_reply_minutes",
        value_num=126,
        unit="minutes",
        text="First human reply to a WhatsApp enquiry took 126 minutes",
        observed_at=now - timedelta(days=3),
        stale_after=now + timedelta(days=60),
        captured_by="proxy_researcher",
    )
    s.add(finding)
    s.flush()

    message = Message(
        lead_id=lead.id,
        sequence_step=0,
        channel=channel,
        direction="out",
        sending_account_id=account.id,
        contact_point_id=cp.id,
        thread_id=thread.id,
        subject=SUBJECT if channel == "email" else "",
        body=BODY,
        language="en",
        batch_id=batch.id,
        is_first_touch=True,
        status="approved",
    )
    s.add(message)
    s.flush()
    claims = [
        MessageClaim(
            message_id=message.id, claim_text=PROSPECT_CLAIM, about="prospect", finding_id=finding.id
        ),
        MessageClaim(message_id=message.id, claim_text=OFFER_CLAIM, about="offer"),
    ]
    s.add_all(claims)
    s.flush()

    extras: dict[str, Any] = {}
    if channel == "linkedin":
        extras = {"linkedin_kind": "connection_note"}
    return World(
        session=s,
        clock=clock,
        channel=channel,
        campaign=camp,
        brief=brief,
        company=company,
        cc=cc,
        other_company=other,
        other_cc=other_cc,
        person=person,
        lead=lead,
        cp=cp,
        pool=pool,
        account=account,
        thread=thread,
        batch=batch,
        finding=finding,
        message=message,
        claims=claims,
        other_person=other_person,
        other_lead=other_lead,
        other_cp=other_cp,
        extras=extras,
    )


def assert_blocked(report: GateReport, gate: str, reason: str, *, also: tuple[str, ...] = ()) -> None:
    """`reason` (exact or prefix) was raised by `gate`, and no gate outside {gate, *also} blocked."""
    assert not report.allowed, "expected a block, but the message passed every gate"
    hits = [
        b for b in report.blocks if b.gate == gate and (b.reason == reason or b.reason.startswith(reason))
    ]
    assert hits, f"expected {gate}:{reason}; got {[(b.gate, b.reason) for b in report.blocks]}"
    extra = report.blocked_gates - {gate, *also}
    assert not extra, (
        f"unexpected gates blocked: {[(b.gate, b.reason) for b in report.blocks if b.gate in extra]}"
    )


def assert_passes(report: GateReport) -> None:
    assert report.allowed, f"expected a pass; blocked by {[(b.gate, b.reason) for b in report.blocks]}"
