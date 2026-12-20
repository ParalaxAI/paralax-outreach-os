"""Agency-owned audience intake; prospect websites are discovered later, never required here."""

from sqlalchemy import select

from paralax.db.models import ClientProject, CreationSession, ProjectProfileVersion
from paralax.domain.countries import to_iso
from paralax.orchestrator.queue import enqueue
from paralax.services.campaigns import canonical_json


def lines(value):
    return [line.strip() for line in value.splitlines() if line.strip()]


def start(session, *, user, inputs, request_key, previous, clock):
    fields = (
        "agency_name",
        "agency_description",
        "offer",
        "audience",
        "buyer_role",
        "geography",
        "problem",
        "inclusion",
        "exclusion",
        "project_id",
    )
    cleaned = {key: str(inputs.get(key) or "").strip() for key in fields}
    if any(len(value) > 2000 for value in cleaned.values()):
        raise ValueError("Keep each answer under 2,000 characters.")
    if len(cleaned["agency_name"]) > 200 or len(cleaned["audience"]) > 160:
        raise ValueError("Use an agency name under 200 and audience name under 160 characters.")
    if inputs.get("website"):
        raise ValueError("Describe the target audience; prospect websites are discovered later.")
    raw_countries = inputs.get("countries") or []
    if not isinstance(raw_countries, list) or not 1 <= len(raw_countries) <= 10:
        raise ValueError("Choose between one and ten target countries.")
    countries = [to_iso(str(value)) for value in raw_countries]
    if None in countries:
        raise ValueError("Choose recognised target countries.")
    cleaned["countries"] = list(dict.fromkeys(countries))
    for key in ("inclusion", "exclusion"):
        if len(lines(cleaned[key])) > 20 or any(len(line) > 300 for line in lines(cleaned[key])):
            raise ValueError("Use at most 20 criteria per field, each under 300 characters.")
    if previous is not None:
        if canonical_json(previous.inputs.get("agency_request")) != canonical_json(cleaned):
            raise ValueError("This request key already belongs to different campaign criteria.")
        return previous
    profile = None
    if cleaned["project_id"]:
        project = session.get(ClientProject, cleaned["project_id"])
        if (
            project is None
            or project.status != "active"
            or (project.owner_user_id != user.id and user.role != "admin")
        ):
            raise ValueError("Choose one of your active agency workspaces.")
        profile = session.scalar(
            select(ProjectProfileVersion)
            .where(
                ProjectProfileVersion.project_id == project.id,
                ProjectProfileVersion.approved_at.is_not(None),
            )
            .order_by(ProjectProfileVersion.version.desc())
        )
        if profile is None:
            raise ValueError("Choose an agency with an approved profile.")
        cleaned["agency_name"] = cleaned["agency_name"] or project.name
        cleaned["agency_description"] = cleaned["agency_description"] or str(
            profile.content.get("description") or ""
        )
        cleaned["offer"] = cleaned["offer"] or str(profile.content.get("offer") or "")
    if not all(
        cleaned[key] for key in ("agency_name", "offer", "audience", "buyer_role", "geography", "problem")
    ):
        raise ValueError(
            "Enter your agency, offer, target companies, location, buyer roles and problem hypothesis."
        )
    if not cleaned["project_id"]:
        project = ClientProject(name=cleaned["agency_name"], owner_user_id=user.id, domain="")
        session.add(project)
        session.flush()
    # Keep the request identity independent of defaults read from a mutable agency profile.
    original = {key: str(inputs.get(key) or "").strip() for key in fields}
    original["countries"] = list(dict.fromkeys(countries))
    row = CreationSession(
        request_key=request_key,
        owner_user_id=user.id,
        project_id=project.id,
        inputs={
            **cleaned,
            "agency_request": original,
            "mode": "agency",
            "website": "",
            "business": cleaned["agency_description"],
            "customer": cleaned["buyer_role"],
            "base_profile_id": profile.id if profile else None,
        },
        status="queued",
        progress=["Preparing your target brief"],
    )
    session.add(row)
    session.flush()
    enqueue(
        session,
        kind="creator.prepare",
        payload={"creation_id": row.id},
        idempotency_key=f"creator.prepare:{row.id}:1",
        clock=clock,
    )
    return row


def prepare(row):
    value = row.inputs
    return {
        "campaign_type": "agency_prospecting",
        "name": value["agency_name"],
        "description": value["agency_description"],
        "offer": value["offer"],
        "geography": value["geography"],
        "target_countries": value["countries"],
        "segments": [
            {
                "name": value["audience"],
                "buyer_role": value["buyer_role"],
                "problem": value["problem"],
                "rationale": "Owner-defined prospect audience; verify company fit through research.",
                "source_ids": ["owner_input"],
                "inclusion": lines(value["inclusion"]),
                "exclusion": lines(value["exclusion"]),
            }
        ],
        "sources": [{"id": "owner_input", "url": ""}],
        "warnings": [],
    }
