"""Resumable generation-first creator; all mutations occur in services/job transactions."""

from __future__ import annotations

from datetime import date
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.brief_drafter.engine import draft_business
from paralax.core.clock import Clock
from paralax.core.ids import new_id
from paralax.db.models import (
    Approval,
    ClientProject,
    Company,
    CreationSession,
    ProjectProfileVersion,
    User,
)
from paralax.orchestrator.handlers import JobContext, handler
from paralax.orchestrator.queue import enqueue
from paralax.services.campaigns import canonical_json, create_campaign, sha256_hex, submit_brief
from paralax.services.site_snapshots import canonical_url, snapshot_site


def owned_creation(session: Session, creation_id: str, user: User, *, lock: bool = False) -> CreationSession:
    row = session.get(CreationSession, creation_id, with_for_update=lock)
    if row is None or (row.owner_user_id != user.id and user.role != "admin"):
        raise LookupError("Creation draft not found.")
    return row


def start_creation(session: Session, *, user: User, inputs: dict, clock: Clock) -> CreationSession:
    # Serialize request identity checks for one owner on production Postgres.
    session.get_one(User, user.id, with_for_update=True)
    request_key = str(inputs.get("request_key") or new_id())
    if len(request_key) > 36:
        raise ValueError("Invalid creation request.")
    request_key = f"{user.id}:{request_key}"
    previous = session.scalar(select(CreationSession).where(CreationSession.request_key == request_key))
    mode = str(inputs.get("mode") or "agency")
    if mode == "agency":
        from paralax.services.agency_campaigns import start

        return start(
            session, user=user, inputs=inputs, request_key=request_key, previous=previous, clock=clock
        )
    if previous is not None:
        return previous
    cleaned = {
        key: str(inputs.get(key) or "").strip()
        for key in (
            "website",
            "business",
            "customer",
            "geography",
            "project_id",
            "audience",
        )
    }
    if any(len(value) > 3000 for value in cleaned.values()):
        raise ValueError("Keep each answer under 3,000 characters.")
    cleaned["mode"] = mode
    if mode == "website":
        cleaned["website"] = canonical_url(cleaned["website"])
        name = urlsplit(cleaned["website"]).hostname or "New business"
    elif mode == "manual":
        if not all(cleaned[k] for k in ("business", "customer", "geography")):
            raise ValueError("Answer all three questions before generating campaigns.")
        name = cleaned["business"][:100]
    elif mode == "existing":
        if not cleaned["audience"]:
            raise ValueError("Describe the audience for this campaign.")
        project = session.get(ClientProject, cleaned["project_id"])
        if (
            project is None
            or project.status == "archived"
            or (project.owner_user_id != user.id and user.role != "admin")
        ):
            raise ValueError("Choose one of your available businesses.")
        profile = session.scalar(
            select(ProjectProfileVersion)
            .where(
                ProjectProfileVersion.project_id == project.id,
                ProjectProfileVersion.approved_at.is_not(None),
            )
            .order_by(ProjectProfileVersion.version.desc())
        )
        if profile is None:
            raise ValueError("Approve a profile before reusing this business.")
        cleaned.update(
            {
                k: str(profile.content.get(k) or "")
                for k in (
                    "business",
                    "customer",
                    "geography",
                )
            }
        )
        cleaned["offer"] = str(profile.content.get("offer") or "")
        name = project.name
    else:
        raise ValueError("Unknown creation method.")
    if mode != "existing":
        project = ClientProject(
            name=name, domain=urlsplit(cleaned["website"]).hostname or "", owner_user_id=user.id
        )
        session.add(project)
        session.flush()
    row = CreationSession(
        request_key=request_key,
        owner_user_id=user.id,
        project_id=project.id,
        inputs=cleaned,
        status="queued",
        progress=["Waiting for analysis"],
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


def generate_creation(
    session: Session,
    row: CreationSession,
    *,
    clock: Clock,
    llm=None,
    fetcher=None,
    force_refresh=False,
) -> None:
    if row.status in ("ready", "submitted", "cancelled"):
        return
    if row.inputs.get("mode") == "agency":
        from paralax.services.agency_campaigns import prepare

        row.draft = prepare(row)
        row.status, row.revision = "ready", row.revision + 1
        row.progress = ["Target criteria saved", "Target brief ready for review"]
        return
    sources: list[dict] = [{"id": "owner_input", "text": canonical_json(row.inputs), "url": ""}]
    warnings: list[str] = []
    if row.inputs.get("website"):
        try:
            snapshots = snapshot_site(
                session, row.inputs["website"], clock=clock, fetcher=fetcher, force_refresh=force_refresh
            )
            sources.extend(
                {"id": s.id, "text": s.text[:16000], "url": s.fetched_url}
                for s in snapshots
                if s.status == "ok"
            )
            if not any(s.status == "ok" for s in snapshots):
                warnings.append("Website unreadable. Complete the business description manually.")
        except ValueError:
            warnings.append("Website address is invalid. Continue with a manual description.")
    project = session.get_one(ClientProject, row.project_id)
    draft: dict[str, Any] = {
        "name": project.name,
        "description": row.inputs.get("business", ""),
        "offer": row.inputs.get("offer") or row.inputs.get("business", ""),
        "geography": row.inputs.get("geography", ""),
        "segments": [
            {
                "name": row.inputs.get("audience") or row.inputs.get("customer") or "Your first audience",
                "buyer_role": row.inputs.get("customer", ""),
                "problem": "",
                "rationale": "Owner-provided audience; confirm the buyer problem before approval.",
                "source_ids": ["owner_input"],
                "inclusion": [],
                "exclusion": [],
            }
        ],
    }
    if llm is not None and (len(sources) > 1 or row.inputs.get("business")):
        try:
            draft = draft_business(llm, row.inputs, sources)
        except Exception:  # noqa: BLE001 - failure is visible; never fabricate a model result
            warnings.append("AI analysis unavailable. Your editable draft is saved; complete it manually.")
    else:
        warnings.append("No generation provider configured. Complete this editable draft manually.")
    # Store source references, not another permanent copy of cached website/person text.
    row.draft = {
        **draft,
        "sources": [{"id": s["id"], "url": s["url"]} for s in sources],
        "warnings": warnings,
    }
    row.status = "ready"
    row.progress = ["Sources checked", "Draft ready for your review"]
    row.revision += 1


@handler("creator.prepare")
def prepare_creation(ctx: JobContext, job) -> dict:
    from paralax.agents.brief_drafter.agent import BriefDrafter
    from paralax.agents.knowledge import KnowledgeBase, register_version
    from paralax.llm import LLMClient
    from paralax.training.harness import is_qualified

    row = ctx.session.get(CreationSession, job.payload.get("creation_id"), with_for_update=True)
    if row is None or row.status != "queued":
        return {"skipped": True}
    if row.inputs.get("mode") == "agency":
        generate_creation(ctx.session, row, clock=ctx.clock)
        return {"creation_id": row.id, "status": row.status}
    kb = KnowledgeBase.load(BriefDrafter.name)
    register_version(ctx.session, kb, ctx.clock)
    llm = LLMClient(session=ctx.session, clock=ctx.clock, settings=ctx.settings)
    qualified = is_qualified(ctx.session, BriefDrafter.name, llm.model_config_hash())
    generate_creation(ctx.session, row, clock=ctx.clock, llm=llm if qualified else None)
    if not qualified:
        row.draft = {
            **row.draft,
            "warnings": [
                "AI drafting awaits a qualifying eval. Your manual draft is ready to edit.",
            ]
            + [w for w in row.draft.get("warnings", []) if not w.startswith("No generation")],
        }
    return {"creation_id": row.id, "status": row.status}


def save_draft(session: Session, row: CreationSession, *, revision: int, draft: dict) -> None:
    if row.status != "ready" or row.revision != revision:
        raise ValueError("This draft changed. Reload before saving your edits.")
    current = row.draft
    # Only human-editable fields; source evidence and warnings cannot be overwritten by form input.
    editable = {
        k: str(draft.get(k) or "").strip()[:3000]
        for k in (
            "name",
            "description",
            "offer",
            "geography",
        )
    }
    segments = draft.get("segments", current.get("segments", []))
    if not isinstance(segments, list) or not 1 <= len(segments) <= 5:
        raise ValueError("Keep between one and five audience drafts.")
    row.draft = {**current, **editable, "segments": segments}
    row.revision += 1


def submit_creation(
    session: Session,
    row: CreationSession,
    *,
    user: User,
    revision: int,
    selected: list[int],
    goal_number: str,
    goal_date: str,
    goal_metric: str,
    channel: str,
    budget: str,
    sender_name: str,
    clock: Clock,
) -> list[str]:
    if row.status == "submitted":
        return list(row.campaign_ids)
    if row.status != "ready" or row.revision != revision:
        raise ValueError("Draft changed. Reload and review before submitting.")
    if channel not in ("email", "whatsapp", "linkedin") or not sender_name.strip():
        raise ValueError("Choose an allowed channel and enter the sender name.")
    draft = row.draft
    segments = draft.get("segments", [])
    selected = list(dict.fromkeys(selected))
    if not selected or any(i < 0 or i >= len(segments) for i in selected):
        raise ValueError("Choose at least one audience.")
    from paralax.agents.market_mapper.brief_validation import validate_brief

    # Validate everything before creating any campaign/approval; budget is a per-campaign limit.
    if row.inputs.get("mode") == "agency":
        from paralax.services.campaign_targeting import normalize_targeting

        for i in selected:
            segment = segments[i]
            normalize_targeting(
                {
                    "audience": segment.get("name", ""),
                    "buyer_role": segment.get("buyer_role", ""),
                    "inclusion": segment.get("inclusion", []),
                    "exclusion": segment.get("exclusion", []),
                    "geography": draft.get("geography", ""),
                    "countries": draft.get("target_countries", []),
                }
            )
    for i in selected:
        validation = validate_brief(
            segments[i].get("problem", ""),
            draft.get("offer"),
            draft.get("geography"),
            goal_number,
            goal_metric,
            goal_date,
            {"channels": [channel], "budget": budget},
            today=clock.now().date(),
        )
        if not validation.ok:
            raise ValueError("; ".join(validation.reasons))
    project = session.get_one(ClientProject, row.project_id, with_for_update=True)
    previous = session.scalar(
        select(ProjectProfileVersion)
        .where(
            ProjectProfileVersion.project_id == project.id,
        )
        .order_by(ProjectProfileVersion.version.desc())
        .with_for_update()
    )
    if (
        row.inputs.get("mode") == "agency"
        and row.inputs.get("base_profile_id")
        and (previous is None or previous.id != row.inputs["base_profile_id"])
    ):
        raise ValueError("Your agency profile changed. Start a new draft using the current agency details.")
    profile_content = {
        **draft,
        "business": draft.get("description", ""),
        "customer": row.inputs.get("customer", ""),
    }
    if row.inputs.get("mode") == "agency":
        # Audiences/target geography belong to this campaign, never the seller's reusable identity.
        base = (
            session.get(ProjectProfileVersion, row.inputs.get("base_profile_id"))
            if row.inputs.get("base_profile_id")
            else None
        )
        profile_content = {
            "name": draft["name"],
            "description": draft.get("description", ""),
            "business": draft.get("description", ""),
            "offer": draft["offer"],
            "geography": (base.content if base else {}).get("geography", ""),
            "sources": draft.get("sources", []),
        }
    profile = ProjectProfileVersion(
        project_id=project.id,
        version=(previous.version + 1 if previous else 1),
        content=profile_content,
        content_hash=sha256_hex(canonical_json(profile_content)),
        approved_at=clock.now(),
    )
    session.add(profile)
    session.flush()
    ids = []
    for i in selected:
        segment = segments[i]
        campaign = create_campaign(
            session,
            name=f"{draft['name']} · {segment['name']}"[:200],
            owner_user_id=user.id,
            clock=clock,
            target_countries=draft.get("target_countries"),
        )
        campaign.project_id, campaign.profile_id = project.id, profile.id
        campaign.segment = {**segment, "creation_id": row.id, "source_revision": revision}
        targeting = {
            "audience": segment.get("name", ""),
            "buyer_role": segment.get("buyer_role", ""),
            "inclusion": segment.get("inclusion", []),
            "exclusion": segment.get("exclusion", []),
            "geography": draft.get("geography", ""),
            "countries": campaign.target_countries,
            "basis": "Owner-defined guidance; confirm each company's fit from evidence.",
        }
        limits = {"channels": [channel], "budget": budget}
        if row.inputs.get("mode") == "agency":
            limits["targeting"] = targeting
        submit_brief(
            session,
            campaign,
            direction=segment["problem"],
            offer=draft["offer"],
            geography=draft["geography"],
            goal_number=goal_number,
            goal_metric=goal_metric,
            goal_date=date.fromisoformat(goal_date),
            limits=limits,
            sender_name=sender_name,
            sender_company=draft["name"],
            research_guidance=canonical_json(
                {
                    "audience": segment.get("name", ""),
                    "buyer_role": segment.get("buyer_role", ""),
                    "inclusion": segment.get("inclusion", []),
                    "exclusion": segment.get("exclusion", []),
                    "basis": "Owner-reviewed guidance; verify evidence and target eligibility.",
                }
            ),
            user_id=user.id,
            clock=clock,
        )
        # Existing approval page remains Gate 1; creation does not activate campaigns itself.
        assert session.scalar(select(Approval).where(Approval.campaign_id == campaign.id)) is not None
        ids.append(campaign.id)
    row.status, row.campaign_ids, row.profile_id = "submitted", ids, profile.id
    row.revision += 1
    project.name, project.status = draft["name"][:200], "active"
    return ids


def autocomplete(session: Session, query: str) -> list[dict]:
    query = query.strip().lower()[:200]
    if len(query) < 2:
        return []
    # Local public-company index only: no private project descriptions or implicit paid lookups.
    rows = session.scalars(
        select(Company)
        .where(
            Company.normalized_domain.contains(query, autoescape=True),
        )
        .limit(6)
    )
    return [{"name": c.name, "domain": c.normalized_domain, "description": c.city} for c in rows]
