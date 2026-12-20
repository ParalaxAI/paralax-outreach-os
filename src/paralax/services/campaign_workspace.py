"""Read-only, campaign-scoped company/person/message views over existing records."""

from sqlalchemy import func, or_, select

from paralax.db.models import (
    Brief,
    Campaign,
    CampaignCompany,
    ClientProject,
    Company,
    ContactPoint,
    Finding,
    Lead,
    Message,
    MessageClaim,
    Person,
    ProjectProfileVersion,
    WorkflowOperation,
)
from paralax.services.campaigns import latest_brief


def owned_campaign(session, campaign_id, user, *, lock=False):
    campaign = session.get(Campaign, campaign_id, with_for_update=lock)
    if campaign is None or (campaign.owner_user_id != user.id and user.role != "admin"):
        raise LookupError("Campaign not found.")
    return campaign


def view(session, campaign, *, tab="companies", company_id=None, lead_id=None, message_id=None, q="", page=1):
    if tab not in ("strategy", "companies", "people", "messages") or not 1 <= page <= 10000:
        raise ValueError("Choose a valid workspace view/page.")
    company_q = (
        select(CampaignCompany, Company)
        .join(Company, Company.id == CampaignCompany.company_id)
        .where(CampaignCompany.campaign_id == campaign.id)
    )
    if company_id and not session.scalar(
        select(CampaignCompany.id).where(
            CampaignCompany.campaign_id == campaign.id, CampaignCompany.company_id == company_id
        )
    ):
        raise LookupError("Company not found in this campaign.")
    people_q = (
        select(Lead, Person, Company)
        .join(Person, Person.id == Lead.person_id)
        .join(Company, Company.id == Person.company_id)
        .where(Lead.campaign_id == campaign.id, Person.erased_at.is_(None))
    )
    if lead_id and not session.scalar(
        select(Lead.id)
        .join(Person)
        .where(Lead.id == lead_id, Lead.campaign_id == campaign.id, Person.erased_at.is_(None))
    ):
        raise LookupError("Person not found in this campaign.")
    messages_q = (
        select(Message, Lead, Person, Company)
        .join(Lead, Lead.id == Message.lead_id)
        .join(Person, Person.id == Lead.person_id)
        .join(Company, Company.id == Person.company_id)
        .where(Lead.campaign_id == campaign.id, Person.erased_at.is_(None), Message.direction == "out")
    )
    if company_id:
        company_q = company_q.where(Company.id == company_id)
        people_q = people_q.where(Company.id == company_id)
        messages_q = messages_q.where(Company.id == company_id)
    if lead_id:
        people_q = people_q.where(Lead.id == lead_id)
        messages_q = messages_q.where(Lead.id == lead_id)
    q = q.strip()[:160]
    if q:
        company_q = company_q.where(
            or_(
                Company.name.icontains(q, autoescape=True),
                Company.normalized_domain.icontains(q, autoescape=True),
            )
        )
        people_q = people_q.where(
            or_(
                Person.full_name.icontains(q, autoescape=True),
                Person.title.icontains(q, autoescape=True),
                Company.name.icontains(q, autoescape=True),
            )
        )
        messages_q = messages_q.where(
            or_(
                Person.full_name.icontains(q, autoescape=True),
                Message.subject.icontains(q, autoescape=True),
                Company.name.icontains(q, autoescape=True),
            )
        )
    limit = 40
    companies = (
        list(
            session.execute(
                company_q.order_by(Company.name, Company.id).offset((page - 1) * limit).limit(limit + 1)
            )
        )
        if tab == "companies"
        else []
    )
    people = (
        list(
            session.execute(
                people_q.order_by(Person.full_name, Lead.id).offset((page - 1) * limit).limit(limit + 1)
            )
        )
        if tab == "people"
        else []
    )
    messages = (
        list(
            session.execute(
                messages_q.order_by(Message.created_at.desc(), Message.id)
                .offset((page - 1) * limit)
                .limit(limit + 1)
            )
        )
        if tab == "messages"
        else []
    )
    selected = None
    if message_id:
        selected = session.execute(messages_q.where(Message.id == message_id)).first()
        if selected is None:
            raise LookupError("Message not found in the current campaign/filter.")
    elif messages:
        selected = messages[0]
    person_ids = [row[1].id for row in people[:limit]]
    points = {}
    if person_ids:
        for point in session.scalars(
            select(ContactPoint).where(
                ContactPoint.person_id.in_(person_ids), ContactPoint.erased_at.is_(None)
            )
        ):
            points.setdefault(point.person_id, []).append(point)
    selected_company = session.get(Company, company_id) if company_id else (selected[3] if selected else None)
    findings = (
        list(
            session.scalars(
                select(Finding)
                .where(
                    Finding.company_id == selected_company.id,
                    or_(Finding.campaign_id == campaign.id, Finding.campaign_id.is_(None)),
                )
                .order_by(Finding.observed_at.desc())
                .limit(30)
            )
        )
        if selected_company
        else []
    )
    claims = []
    if selected:
        for claim in session.scalars(select(MessageClaim).where(MessageClaim.message_id == selected[0].id)):
            finding = session.get(Finding, claim.finding_id) if claim.finding_id else None
            if finding and (
                finding.company_id != selected[3].id or finding.campaign_id not in (None, campaign.id)
            ):
                finding = None
            claims.append({"claim": claim, "finding": finding})
    latest = latest_brief(session, campaign.id)
    active = session.get(Brief, campaign.approved_brief_id) if campaign.approved_brief_id else None
    project = session.get(ClientProject, campaign.project_id) if campaign.project_id else None
    profile = session.get(ProjectProfileVersion, campaign.profile_id) if campaign.profile_id else None
    siblings = (
        list(
            session.scalars(
                select(Campaign)
                .where(Campaign.project_id == project.id, Campaign.status != "archived")
                .order_by(Campaign.created_at.desc())
                .limit(30)
            )
        )
        if project
        else [campaign]
    )
    strategy = (
        session.scalar(
            select(WorkflowOperation)
            .where(
                WorkflowOperation.project_id == project.id,
                WorkflowOperation.kind == "strategy",
                WorkflowOperation.status == "ready",
            )
            .order_by(WorkflowOperation.created_at.desc())
        )
        if project
        else None
    )
    counts = {
        "companies": session.scalar(
            select(func.count())
            .select_from(CampaignCompany)
            .where(CampaignCompany.campaign_id == campaign.id)
        )
        or 0,
        "people": session.scalar(
            select(func.count())
            .select_from(Lead)
            .join(Person)
            .where(Lead.campaign_id == campaign.id, Person.erased_at.is_(None))
        )
        or 0,
        "messages": session.scalar(
            select(func.count())
            .select_from(Message)
            .join(Lead)
            .join(Person)
            .where(Lead.campaign_id == campaign.id, Person.erased_at.is_(None), Message.direction == "out")
        )
        or 0,
    }
    visible = companies or people or messages
    return dict(
        campaign=campaign,
        project=project,
        profile=profile,
        siblings=siblings,
        latest=latest,
        active=active,
        strategy=strategy,
        tab=tab,
        companies=companies[:limit],
        people=people[:limit],
        messages=messages[:limit],
        selected=selected,
        points=points,
        findings=findings,
        claims=claims,
        counts=counts,
        company=selected_company,
        company_id=company_id,
        lead_id=lead_id,
        q=q,
        page=page,
        has_next=len(visible) > limit,
    )
