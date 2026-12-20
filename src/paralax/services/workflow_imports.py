"""Every input row has a durable outcome; imports never verify contacts or activate outreach."""

import csv
import io
from email.utils import parseaddr

from sqlalchemy import select, text

from paralax.db.models import (
    Campaign,
    CampaignCompany,
    ClientProject,
    Company,
    ContactPoint,
    Industry,
    Lead,
    Person,
)
from paralax.db.models.workflow_addons import ImportRowAudit
from paralax.domain.normalize import email_domain, normalize_domain, normalize_email
from paralax.domain.suppression import hash_value
from paralax.services.company_import import SOURCE
from paralax.services.prospect_exclusions import exclusion_reason
from paralax.services.site_snapshots import canonical_url

FIELDS = {"client_ref", "first_name", "last_name", "company_name", "company_domain", "email"}


def parse_csv(value):
    if not value or len(value.encode()) > 1_000_000:
        raise ValueError("Supply a CSV of at most 1 MB.")
    reader = csv.reader(io.StringIO(value))
    try:
        headers = [c.strip().lower().removeprefix("\ufeff") for c in next(reader)]
    except StopIteration as exc:
        raise ValueError("The CSV has no header.") from exc
    if len(headers) != len(set(headers)) or not set(headers) <= FIELDS:
        raise ValueError("Use only the documented CSV columns, without duplicate headers.")
    if not {"first_name", "last_name", "company_domain", "email"} <= set(headers):
        raise ValueError("CSV needs first_name,last_name,company_domain,email columns.")
    rows = []
    for index, cells in enumerate(reader, 1):
        if index > 1000:
            raise ValueError("Import at most 1,000 rows at a time.")
        row = dict(zip(headers, cells, strict=False))
        row["_bad_columns"] = len(cells) != len(headers)
        rows.append(row)
    if not rows:
        raise ValueError("The CSV contains no input rows.")
    return rows


def _apply_row(session, operation, row, seen, *, index, clock):
    campaign = session.get_one(Campaign, operation.campaign_id)
    email, raw_domain = normalize_email(row.get("email")), row.get("company_domain") or ""
    domain = normalize_domain(raw_domain)
    audit = ImportRowAudit(
        operation_id=operation.id,
        row_index=index,
        client_ref=str(row.get("client_ref") or "")[:120],
        outcome="skipped",
        company_domain=domain[:253],
        email_hash=hash_value("email", email) if email else "",
    )
    session.add(audit)
    if row.get("_bad_columns"):
        audit.reason = "invalid_column_count"
        return
    if not all(str(row.get(k) or "").strip() for k in ("first_name", "last_name", "company_domain", "email")):
        audit.reason = "missing_fields"
        return
    if (
        len(email) > 254
        or parseaddr(email)[1] != email
        or email.count("@") != 1
        or any(c.isspace() for c in email)
    ):
        audit.reason = "invalid_email"
        return
    try:
        if len(domain) > 253:
            raise ValueError("Domain too long")
        canonical_url(domain)
    except ValueError:
        audit.reason = "invalid_company_domain"
        return
    if email_domain(email) != domain:
        audit.reason = "wrong_employer_domain"
        return
    if email in seen:
        audit.reason = "duplicate_in_file"
        return
    seen.add(email)
    if session.get_bind().dialect.name == "postgresql":
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": "import-contact:" + email},
        )
    reason = exclusion_reason(session, campaign.id, domain=domain, email=email)
    if reason:
        audit.reason = reason
        return
    cp = session.scalar(
        select(ContactPoint)
        .where(ContactPoint.channel == "email", ContactPoint.value_normalized == email)
        .limit(1)
    )
    person = session.get(Person, cp.person_id) if cp and cp.person_id else None
    if cp is not None and person is None:
        audit.reason = "identity_conflict"
        return
    if person:
        prior = list(session.scalars(select(Lead).where(Lead.person_id == person.id)))
        if any(lead.state != "new" for lead in prior):
            audit.reason = "already_contacted"
            return
        if any(session.get(Campaign, lead.campaign_id).project_id == campaign.project_id for lead in prior):
            audit.reason = "already_in_project"
            return
    company = session.scalar(select(Company).where(Company.normalized_domain == domain).order_by(Company.id))
    if company is None:
        company = Company(
            name=str(row.get("company_name") or domain)[:300],
            normalized_domain=domain,
            website="https://" + domain,
            country=campaign.target_countries[0],
        )
        session.add(company)
        session.flush()
    if person and person.company_id != company.id:
        audit.reason = "identity_conflict"
        return
    if person is None:
        person = Person(
            company_id=company.id, full_name=f"{row['first_name'].strip()} {row['last_name'].strip()}"[:200]
        )
        session.add(person)
        session.flush()
    cc = session.scalar(
        select(CampaignCompany).where(
            CampaignCompany.campaign_id == campaign.id, CampaignCompany.company_id == company.id
        )
    )
    if cc is None:
        label = str((campaign.segment or {}).get("name") or "Owner-imported audience")[:200]
        industry = session.scalar(
            select(Industry).where(Industry.campaign_id == campaign.id, Industry.name == label).limit(1)
        )
        if industry is None:
            industry = Industry(campaign_id=campaign.id, name=label, reason="Owner-provided import audience")
            session.add(industry)
            session.flush()
        cc = CampaignCompany(
            campaign_id=campaign.id,
            company_id=company.id,
            industry_id=industry.id,
            status="imported",
            priority=2,
            scores={"source": SOURCE, "note": "owner-approved import; not scored by the Qualifier"},
        )
        session.add(cc)
        session.flush()
    if cp is None:
        session.add(
            ContactPoint(
                person_id=person.id,
                company_id=company.id,
                channel="email",
                value_normalized=email,
                verification="unverified",
                publicly_listed=False,
                source=(
                    f"lookup_operation:{operation.payload['source_operation_id']}:{index}"
                    if operation.payload.get("source_operation_id")
                    else f"owner_csv:{operation.id}:{index}"
                ),
                collected_at=clock.now(),
            )
        )
    session.add(Lead(campaign_id=campaign.id, person_id=person.id, campaign_company_id=cc.id, state="new"))
    audit.outcome, audit.reason, audit.person_id = "imported", "", person.id
    session.flush()


def apply_import(session, operation, *, clock):
    if operation.status == "completed":
        return
    rows = parse_csv(operation.payload["csv"])
    session.get_one(ClientProject, operation.project_id, with_for_update=True)
    if session.get_bind().dialect.name == "postgresql":
        for domain in sorted({normalize_domain(r.get("company_domain")) for r in rows}):
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": "company-domain:" + domain},
            )

    seen = set()
    for index, row in enumerate(rows, 1):
        if session.scalar(
            select(ImportRowAudit.id).where(
                ImportRowAudit.operation_id == operation.id, ImportRowAudit.row_index == index
            )
        ):
            continue
        _apply_row(session, operation, row, seen, index=index, clock=clock)
    outcomes = list(
        session.scalars(select(ImportRowAudit).where(ImportRowAudit.operation_id == operation.id))
    )
    operation.result = {
        "total": len(outcomes),
        "imported": sum(r.outcome == "imported" for r in outcomes),
        "skipped": sum(r.outcome == "skipped" for r in outcomes),
    }
    campaign = session.get_one(Campaign, operation.campaign_id)
    if campaign.approved_brief_id and not (campaign.options or {}).get("retargeted_by"):
        from paralax.orchestrator.pipeline import start_imported_research

        queued = start_imported_research(session, campaign.id, clock)
        operation.result = {**operation.result, "research_queued": queued}
    operation.status = "completed"
