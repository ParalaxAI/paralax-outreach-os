"""Paid-lookup exclusions are independent of permanent do-not-contact suppression."""

from sqlalchemy import or_, select

from paralax.db.models import Campaign, Company, ContactPoint, Person, ProspectExclusion
from paralax.domain.normalize import normalize_domain, normalize_email
from paralax.domain.suppression import hash_value, is_suppressed
from paralax.services.site_snapshots import canonical_url


def add_exclusion(session, project_id, *, kind, value, label):
    if kind not in ("domain", "email", "linkedin"):
        raise ValueError("Choose domain, email or linkedin.")
    if kind == "domain":
        value = normalize_domain(canonical_url(value))
    elif kind == "email":
        value = normalize_email(value)
        if value.count("@") != 1 or not normalize_domain(value.split("@")[-1]):
            raise ValueError("Invalid email identifier.")
    elif "linkedin.com/in/" not in value:
        raise ValueError("Use a person's LinkedIn profile URL.")
    digest = hash_value(kind, value)
    row = session.scalar(
        select(ProspectExclusion).where(
            ProspectExclusion.project_id == project_id,
            ProspectExclusion.kind == kind,
            ProspectExclusion.value_hash == digest,
        )
    )
    if row:
        row.active = True
        return row
    row = ProspectExclusion(project_id=project_id, kind=kind, value_hash=digest, label=label[:120])
    session.add(row)
    session.flush()
    return row


def exclusion_reason(
    session,
    campaign_id,
    *,
    domain="",
    email="",
    linkedin="",
    person_id=None,
    channels=("email",),
    include_unverified=True,
):
    campaign = session.get(Campaign, campaign_id)
    if campaign and (campaign.options or {}).get("retargeted_by"):
        return "audience_superseded"
    domain = normalize_domain(domain)
    email = normalize_email(email)
    person = session.get(Person, person_id) if person_id else None
    if person and person.erased_at is not None:
        return "do_not_contact"
    known = (
        list(session.scalars(select(ContactPoint).where(ContactPoint.person_id == person_id)))
        if person
        else []
    )
    identifiers = [("domain", domain), ("email", email), ("linkedin", linkedin)]
    identifiers.extend((p.channel, p.value_normalized) for p in known if p.channel in ("email", "linkedin"))
    company_id = session.scalar(select(Company.id).where(Company.normalized_domain == domain).limit(1))
    if is_suppressed(
        session,
        company_id=company_id,
        person_id=person_id,
        contact_values=([("email", email)] if email else [])
        + [(p.channel, p.value_normalized) for p in known if p.erased_at is None],
        email_domains=[domain] if domain else [],
    ):
        return "do_not_contact"
    if campaign and campaign.project_id:
        for kind, value in identifiers:
            if value and session.scalar(
                select(ProspectExclusion.id)
                .where(
                    ProspectExclusion.project_id == campaign.project_id,
                    ProspectExclusion.kind == kind,
                    ProspectExclusion.value_hash == hash_value(kind, value),
                    ProspectExclusion.active.is_(True),
                )
                .limit(1)
            ):
                return "excluded_from_lookup"
    matches = []
    if person_id:
        matches.append(ContactPoint.person_id == person_id)
    if email:
        matches.append((ContactPoint.channel == "email") & (ContactPoint.value_normalized == email))
    if linkedin:
        person = session.scalar(select(Person.id).where(Person.profile_url == linkedin).limit(1))
        if person:
            matches.append(ContactPoint.person_id == person)
    owned = (
        session.scalar(
            select(ContactPoint.verification)
            .where(
                or_(*matches),
                ContactPoint.verification.in_(
                    ("verified", "unverified") if include_unverified else ("verified",)
                ),
                ContactPoint.channel.in_(channels),
                ContactPoint.erased_at.is_(None),
            )
            .limit(1)
        )
        if matches
        else None
    )
    if owned:
        return "already_owned_verified_contact" if owned == "verified" else "already_owned_contact"
    return ""
