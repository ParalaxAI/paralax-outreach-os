"""Durable review/lookup operations. All domain mutations use the existing job writer."""

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from paralax.adapters.registry import get_adapter
from paralax.core.ids import new_id
from paralax.db.models import Campaign, ClientProject, CreationSession, ProjectProfileVersion, User
from paralax.db.models.workflow_addons import WorkflowOperation
from paralax.orchestrator.errors import Retryable
from paralax.orchestrator.handlers import handler
from paralax.orchestrator.queue import enqueue
from paralax.services.campaign_creator import generate_creation
from paralax.services.campaigns import canonical_json, create_campaign, latest_brief, sha256_hex, submit_brief
from paralax.services.prospect_exclusions import exclusion_reason
from paralax.services.workflow_filters import validate_filters


def native_adapter(ctx, capability, campaign_id):
    # Only our own parser and index are used here. Existing Contact Finder owns external lookups.
    return get_adapter(
        capability,
        "native" if capability == "search_parser" else "index",
        session=ctx.session,
        campaign_id=campaign_id,
        clock=ctx.clock,
    )


TERMINAL = {"completed", "approved", "cancelled", "failed", "reconciliation"}


def owned_project(session, project_id, user, *, lock=False):
    row = session.get(ClientProject, project_id, with_for_update=lock)
    if row is None or (row.owner_user_id != user.id and user.role != "admin"):
        raise LookupError("Business not found.")
    return row


def owned_operation(session, operation_id, user, *, lock=False):
    row = session.get(WorkflowOperation, operation_id, with_for_update=lock)
    if row is None:
        raise LookupError("Operation not found.")
    owned_project(session, row.project_id, user)
    return row


def queue_operation(session, *, project_id, campaign_id, user, kind, payload, request_key, clock):
    owned_project(session, project_id, user)
    session.get_one(User, user.id, with_for_update=True)
    if campaign_id:
        campaign = session.get(Campaign, campaign_id)
        if campaign is None or campaign.project_id != project_id:
            raise ValueError("Choose a campaign in this business.")
        if kind in ("enrich", "import") and (campaign.options or {}).get("retargeted_by"):
            raise ValueError("Choose the replacement campaign for new prospect work.")
    if kind not in ("refresh", "filters", "enrich", "import"):
        raise ValueError("Unknown workflow operation.")
    if kind != "refresh" and not campaign_id:
        raise ValueError("Choose a destination campaign.")
    if kind == "filters" and not 1 <= len(str(payload.get("query") or "").strip()) <= 2000:
        raise ValueError("Describe a search in at most 2,000 characters.")
    if kind == "import":
        from paralax.services.workflow_imports import parse_csv

        parse_csv(payload.get("csv"))
    if not request_key or len(request_key) > 64:
        raise ValueError("Supply a request key of at most 64 characters.")
    key = f"{user.id}:{project_id}:{kind}:{request_key}"
    digest = sha256_hex(canonical_json({"campaign": campaign_id, "payload": payload}))
    old = session.scalar(select(WorkflowOperation).where(WorkflowOperation.request_key == key))
    if old:
        if old.payload_hash != digest:
            raise ValueError("This request key was already used with different input.")
        return old
    if kind == "enrich":
        plan = owned_operation(session, payload.get("filter_operation_id"), user)
        if plan.status != "approved" or plan.kind != "filters" or plan.project_id != project_id:
            raise ValueError("Review and approve a filter preview first.")
        if plan.campaign_id != campaign_id:
            raise ValueError("The filter preview belongs to another campaign.")
        if not 1 <= payload.get("max_contacts", 0) <= payload.get("scan_limit", 0) <= 1000:
            raise ValueError("Use 1–500 target contacts and a scan limit of at most 1,000.")
        if payload["max_contacts"] > 500 or payload.get("preset") not in ("basic", "premium"):
            raise ValueError("Invalid target count or preset.")
        if payload.get("confirm_paid") is not True:
            raise ValueError("Explicitly confirm the contact lookup operation.")
        payload = {**payload, "filters": plan.result["filters"]}
    row = WorkflowOperation(
        owner_user_id=user.id,
        project_id=project_id,
        campaign_id=campaign_id,
        kind=kind,
        request_key=key,
        payload_hash=digest,
        payload=payload,
        result={},
        status="queued",
        revision=1,
        created_at=clock.now(),
        updated_at=clock.now(),
    )
    session.add(row)
    session.flush()
    schedule(session, row, clock)
    return row


def schedule(session, row, clock, *, delay=0):
    enqueue(
        session,
        kind="workflow.operation",
        payload={"operation_id": row.id},
        campaign_id=row.campaign_id,
        idempotency_key=f"workflow:{row.id}:{row.revision}",
        run_after=clock.now() + timedelta(seconds=delay),
        clock=clock,
    )


def latest_profile(session, project_id):
    return session.scalar(
        select(ProjectProfileVersion)
        .where(
            ProjectProfileVersion.project_id == project_id,
            ProjectProfileVersion.approved_at.is_not(None),
        )
        .order_by(ProjectProfileVersion.version.desc())
    )


def accept_refresh(session, row, *, user, revision, fields, edits, clock):
    owned_project(session, row.project_id, user, lock=True)
    if row.kind != "refresh" or row.status != "ready" or row.revision != revision:
        raise ValueError("Reload and review the current refresh draft.")
    previous = latest_profile(session, row.project_id)
    if (previous.id if previous else None) != row.result.get("base_profile_id"):
        raise ValueError("The approved profile changed; refresh again before accepting.")
    allowed = {"name", "description", "offer", "geography"}
    if not fields or not set(fields) <= allowed:
        raise ValueError("Select the profile fields to accept.")
    content = dict(previous.content if previous else {})
    for field in fields:
        content[field] = str(edits.get(field, row.result["draft"].get(field, ""))).strip()[:3000]
    if not content.get("name") or not content.get("offer"):
        raise ValueError("The business needs a name and offer.")
    if "name" in fields:
        session.get_one(ClientProject, row.project_id).name = content["name"][:200]
    content["business"] = content.get("description", "")
    content["sources"] = row.result["draft"].get("sources", [])
    profile = ProjectProfileVersion(
        project_id=row.project_id,
        version=previous.version + 1 if previous else 1,
        content=content,
        content_hash=sha256_hex(canonical_json(content)),
        approved_at=clock.now(),
    )
    session.add(profile)
    session.flush()
    row.result = {**row.result, "accepted_fields": fields, "profile_id": profile.id}
    row.status, row.revision = "approved", row.revision + 1
    return profile


def approve_filters(session, row, *, user, revision, filters):
    owned_project(session, row.project_id, user)
    if row.kind != "filters" or row.revision != revision or row.status not in ("ready", "failed"):
        raise ValueError("Reload the filter draft before approving it.")
    filters = validate_filters(filters)
    campaign = session.get(Campaign, row.campaign_id)
    if campaign is None or not filters["company_filters"].get("geo_include"):
        raise ValueError("Choose a campaign and explicit company countries.")
    if not set(filters["company_filters"]["geo_include"]) <= set(campaign.target_countries):
        raise ValueError("Filter countries must be within the campaign's target countries.")
    row.result = {"filters": filters}
    row.status, row.revision = "approved", row.revision + 1


def retarget(session, campaign, *, user, edits, request_key, clock):
    owned_project(session, campaign.project_id, user, lock=True)
    session.refresh(campaign, with_for_update=True)
    if not request_key or len(request_key) > 64 or not isinstance(edits, dict):
        raise ValueError("Supply a targeting object and request key of at most 64 characters.")
    digest = sha256_hex(canonical_json(edits))
    if (campaign.options or {}).get("retarget_request_key") == request_key:
        if (campaign.options or {}).get("retarget_payload_hash") != digest:
            raise ValueError("This request key already belongs to different targeting edits.")
        return session.get_one(Campaign, campaign.options["retargeted_by"])
    if (campaign.options or {}).get("retargeted_by"):
        raise ValueError("Retarget the latest replacement campaign instead.")
    allowed = {"name", "offer", "problem", "geography", "buyer_role", "inclusion", "exclusion"}
    if not edits or not set(edits) <= allowed:
        raise ValueError("Unknown or empty targeting change.")
    previous = latest_brief(session, campaign.id)
    if previous is None:
        raise ValueError("Create the original direction brief first.")
    for key, value in edits.items():
        if key in ("inclusion", "exclusion"):
            if (
                not isinstance(value, list)
                or len(value) > 20
                or any(not isinstance(v, str) or len(v) > 300 for v in value)
            ):
                raise ValueError("Criteria must contain at most 20 text items of 300 characters.")
        elif not isinstance(value, str) or len(value) > 3000:
            raise ValueError("Target fields must be text of at most 3,000 characters.")
    old = {
        "name": campaign.name,
        "offer": previous.offer,
        "problem": previous.direction,
        "geography": previous.geography,
        **{k: (campaign.segment or {}).get(k, []) for k in ("inclusion", "exclusion")},
        "buyer_role": (campaign.segment or {}).get("buyer_role", ""),
    }
    updated = {**old, **edits}
    if canonical_json(updated) == canonical_json(old):
        return campaign
    replacement = create_campaign(
        session, name=str(updated["name"])[:200], owner_user_id=user.id, clock=clock
    )
    replacement.project_id, replacement.profile_id = campaign.project_id, campaign.profile_id
    replacement.target_countries, replacement.timezone = campaign.target_countries, campaign.timezone
    replacement.segment = {**(campaign.segment or {}), **updated, "replaces_campaign_id": campaign.id}
    replacement.options = {
        **(campaign.options or {}),
        "auto_target_list_in_testing": False,
        "mystery_shop_pilot": False,
        "retargeted_by": None,
        "retarget_request_key": None,
    }
    limits = dict(previous.limits or {})
    if "targeting" in limits:
        limits["targeting"] = {
            **limits["targeting"],
            **{key: updated[key] for key in ("buyer_role", "geography", "inclusion", "exclusion")},
        }
    brief = submit_brief(
        session,
        replacement,
        direction=updated["problem"],
        offer=updated["offer"],
        geography=updated["geography"],
        goal_number=previous.goal_number,
        goal_metric=previous.goal_metric,
        goal_date=previous.goal_date,
        limits=limits,
        sender_name=previous.sender_name,
        sender_company=previous.sender_company,
        research_guidance=canonical_json(updated),
        user_id=user.id,
        clock=clock,
    )
    if not brief.validation.get("ok"):
        raise ValueError(
            "The replacement brief is invalid: " + "; ".join(brief.validation.get("reasons", []))
        )
    campaign.options = {
        **(campaign.options or {}),
        "retargeted_by": replacement.id,
        "retarget_request_key": request_key,
        "retarget_payload_hash": digest,
    }
    return replacement


def _eligible(session, campaign, person):
    from paralax.db.models import Company, Person
    from paralax.domain.normalize import normalize_domain
    from paralax.services.site_snapshots import canonical_url

    domain = normalize_domain(person.get("company_domain") or "")
    try:
        canonical_url(domain)
    except ValueError:
        return None
    if person.get("company_geo") not in campaign.target_countries:
        return None
    first, last = str(person.get("first_name") or "")[:100], str(person.get("last_name") or "")[:100]
    if not first or not last:
        return None
    existing = session.scalar(
        select(Person.id)
        .join(Company, Person.company_id == Company.id)
        .where(
            Company.normalized_domain == domain,
            Person.full_name == f"{first} {last}",
        )
        .limit(1)
    )
    if exclusion_reason(
        session, campaign.id, domain=domain, linkedin=person.get("linkedin_url") or "", person_id=existing
    ):
        return None
    return {"first_name": first, "last_name": last, "company_domain": domain}


def advance_enrichment(ctx, row, adapter):
    from paralax.domain.normalize import email_domain, normalize_email

    result = {**row.result, "provider": adapter.name}
    campaign = ctx.session.get_one(Campaign, row.campaign_id)
    target, scan_limit = row.payload["max_contacts"], row.payload["scan_limit"]
    if (campaign.options or {}).get("retargeted_by") and row.status != "polling":
        row.status, row.error = "cancelled", "Audience replaced; no further lookup work is submitted."
        return
    if row.status in ("queued", "searching"):
        scanned = int(result.get("scanned", 0))
        remaining = scan_limit - scanned
        # The API offset is (page-1)*page_size. Preserve it even for a smaller final page.
        limit = next(size for size in range(min(100, remaining), 0, -1) if scanned % size == 0)
        page = scanned // limit + 1
        response = adapter.search_people(
            row.payload["filters"], page=page, limit=limit, intent_key=f"wf:{row.id}:search:{scanned}"
        )
        candidates = list(result.get("candidates", []))
        seen = {canonical_json(c) for c in candidates}
        for person in response.get("people") or []:
            candidate = _eligible(ctx.session, campaign, person)
            if candidate and canonical_json(candidate) not in seen:
                candidates.append(candidate)
                seen.add(canonical_json(candidate))
        received = len(response.get("people") or [])
        result.update(candidates=candidates, scanned=scanned + limit, page=page + 1)
        row.status = "searching" if received == limit and scanned + limit < scan_limit else "enriching"
    elif row.status == "enriching":
        candidates = result.get("candidates", [])
        cursor, found = int(result.get("cursor", 0)), list(result.get("contacts", []))
        if cursor >= len(candidates) or len(found) >= target:
            row.status = "completed"
        else:
            raw = candidates[cursor : cursor + min(100, target - len(found))]
            # Recheck exclusions at the last possible moment before a paid submission.
            selected = [
                c
                for c in raw
                if _eligible(ctx.session, campaign, {**c, "company_geo": campaign.target_countries[0]})
            ]
            key = f"wf:{row.id}:batch:{cursor}"
            if not selected:
                result["cursor"] = cursor + len(raw)
            else:
                task_id = adapter.submit_batch(selected, preset=row.payload["preset"], intent_key=key)
                result["pending"] = {
                    "task_id": task_id,
                    "intent_key": key,
                    "contacts": selected,
                    "next_cursor": cursor + len(raw),
                }
                row.status = "polling"
    elif row.status == "polling":
        pending = result["pending"]
        response = adapter.meter.call(
            "people_enrichment",
            adapter.name,
            lambda: adapter.poll_batch(pending["task_id"], intent_key=pending["intent_key"]),
            cost_usd=0,
            units=1,
            cost_of=lambda r: (
                float(Decimal(str(r.get("meta", {}).get("cost_usd", 0))))
                if r.get("meta", {}).get("status") == "completed"
                else 0
            ),
        )
        status = response["meta"]["status"]
        if status == "failed":
            raise ValueError("Lookup task failed; review its recorded status.")
        if status == "completed":
            allowed = {canonical_json(c) for c in pending["contacts"]}
            found = list(result.get("contacts", []))
            seen = {c["email"] for c in found}
            for contact in response.get("contacts") or []:
                identity = {k: contact.get(k) for k in ("first_name", "last_name", "company_domain")}
                email = normalize_email(contact.get("email"))
                if (
                    canonical_json(identity) in allowed
                    and email
                    and email.count("@") == 1
                    and len(email) <= 254
                    and email not in seen
                    and email_domain(email) == identity["company_domain"]
                    and not exclusion_reason(
                        ctx.session, campaign.id, domain=identity["company_domain"], email=email
                    )
                ):
                    found.append(
                        {
                            **identity,
                            "email": email,
                            "verification": "unverified",
                            "source": adapter.name,
                            "provider_task_id": pending["task_id"],
                        }
                    )
                    seen.add(email)
            result.update(contacts=found[:target], cursor=pending["next_cursor"], pending=None)
            row.status = "enriching"
    row.result = result


@handler("workflow.operation")
def run_operation(ctx, job, *, adapter=None, llm=None, fetcher=None):
    row = ctx.session.get(WorkflowOperation, job.payload["operation_id"], with_for_update=True)
    if row is None or row.status in TERMINAL or row.status == "ready":
        return {"skipped": True}
    own_adapter = adapter is None
    try:
        if row.kind == "refresh":
            project = ctx.session.get_one(ClientProject, row.project_id)
            profile = latest_profile(ctx.session, row.project_id)
            temporary = CreationSession(
                owner_user_id=row.owner_user_id,
                project_id=row.project_id,
                request_key=new_id(),
                status="queued",
                revision=1,
                inputs={
                    "website": project.domain,
                    "offer": (profile.content if profile else {}).get("offer", ""),
                    "business": (profile.content if profile else {}).get("description", ""),
                    "geography": (profile.content if profile else {}).get("geography", ""),
                },
            )
            if llm is None:
                from paralax.agents.brief_drafter.agent import BriefDrafter
                from paralax.agents.knowledge import KnowledgeBase, register_version
                from paralax.llm import LLMClient
                from paralax.training.harness import is_qualified

                register_version(ctx.session, KnowledgeBase.load(BriefDrafter.name), ctx.clock)
                candidate_llm = LLMClient(session=ctx.session, clock=ctx.clock, settings=ctx.settings)
                if is_qualified(ctx.session, BriefDrafter.name, candidate_llm.model_config_hash()):
                    llm = candidate_llm
            generate_creation(
                ctx.session, temporary, clock=ctx.clock, llm=llm, fetcher=fetcher, force_refresh=True
            )
            row.result = {"draft": temporary.draft, "base_profile_id": profile.id if profile else None}
            row.status = "ready"
        elif row.kind == "filters":
            adapter = adapter or native_adapter(ctx, "search_parser", row.campaign_id)
            filters = adapter.parse_filters(row.payload["query"])
            if row.campaign_id and not filters["company_filters"].get("geo_include"):
                filters["company_filters"]["geo_include"] = ctx.session.get_one(
                    Campaign, row.campaign_id
                ).target_countries
            row.result, row.status = {"filters": filters}, "ready"
        elif row.kind == "enrich":
            if row.result.get("provider") == "explee":
                row.status, row.error = (
                    "reconciliation",
                    "Retired provider task: reconcile its saved receipt manually.",
                )
                return {"operation_id": row.id, "status": row.status}
            adapter = adapter or native_adapter(ctx, "people_enrichment", row.campaign_id)
            advance_enrichment(ctx, row, adapter)
        elif row.kind == "import":
            from paralax.services.workflow_imports import apply_import

            apply_import(ctx.session, row, clock=ctx.clock)
    except SQLAlchemyError:
        raise  # the worker must roll back database failures before retrying
    except Retryable:
        attempts = int(row.result.get("read_retries", 0)) + 1
        row.result = {**row.result, "read_retries": attempts}
        if attempts > 5:
            row.status, row.error = "failed", "Provider reads remain unavailable; input is saved."
    except Exception as exc:
        row.status = "reconciliation" if row.kind == "enrich" else "failed"
        row.error = f"{type(exc).__name__}: operation stopped; review configuration and recorded intent."
    finally:
        if own_adapter and adapter is not None and hasattr(adapter, "close"):
            adapter.close()
    row.revision += 1
    if row.status not in TERMINAL | {"ready"}:
        schedule(ctx.session, row, ctx.clock, delay=15)
    return {"operation_id": row.id, "status": row.status}
