"""Owned agency strategy, bounded public competitor research and reviewable opportunities."""

from urllib.parse import urlsplit

from sqlalchemy import select, text

from paralax.agents.brief_drafter.engine import SegmentDraft, draft_business
from paralax.db.events import record_event
from paralax.db.models import ClientProject, Company, Finding, ProjectProfileVersion, User, WorkflowOperation
from paralax.domain.countries import to_iso
from paralax.orchestrator.handlers import handler
from paralax.orchestrator.queue import enqueue
from paralax.services.campaigns import canonical_json, sha256_hex
from paralax.services.site_snapshots import canonical_url, snapshot_site
from paralax.services.workflow_addons import latest_profile, owned_operation, owned_project


def _replay(session, user, key, value):
    if not key or len(key) > 180:
        raise ValueError("Supply a request key of at most 64 characters.")
    session.get_one(User, user.id, with_for_update=True)
    digest = sha256_hex(canonical_json(value))
    row = session.scalar(select(WorkflowOperation).where(WorkflowOperation.request_key == key))
    if row and row.payload_hash != digest:
        raise ValueError("This request key already belongs to different input.")
    return row, digest


def create_agency(session, *, user, name, offer, description, request_key, clock):
    name, offer, description = name.strip(), offer.strip(), description.strip()
    if not 1 <= len(name) <= 200 or not 6 <= len(offer) <= 2000 or len(description) > 3000:
        raise ValueError("Enter an agency name and offer within the displayed limits.")
    value = {"name": name, "offer": offer, "description": description}
    key = f"{user.id}:agency:{request_key}"
    if not request_key or len(request_key) > 64:
        raise ValueError("Invalid request key.")
    old, digest = _replay(session, user, key, value)
    if old:
        return session.get_one(ClientProject, old.project_id)
    project = ClientProject(name=name, owner_user_id=user.id, status="active")
    session.add(project)
    session.flush()
    content = {**value, "business": description, "geography": "", "sources": [{"id": "owner_input"}]}
    session.add(
        ProjectProfileVersion(
            project_id=project.id,
            version=1,
            content=content,
            content_hash=sha256_hex(canonical_json(content)),
            approved_at=clock.now(),
        )
    )
    session.add(
        WorkflowOperation(
            owner_user_id=user.id,
            project_id=project.id,
            kind="agency_setup",
            request_key=key,
            payload_hash=digest,
            payload=value,
            result={"source": "owner_input"},
            status="completed",
        )
    )
    session.flush()
    record_event(
        session,
        entity_type="project",
        entity_id=project.id,
        type="agency.created",
        actor_type="user",
        actor_id=user.id,
        payload={"source": "owner_input"},
        clock=clock,
    )
    return project


def request_strategy(session, *, project_id, user, values, request_key, clock):
    project = owned_project(session, project_id, user, lock=True)
    profile = latest_profile(session, project.id)
    if profile is None or not profile.content.get("offer") or not profile.content.get("name"):
        raise ValueError("Complete and approve your agency name and offer first.")
    category = str(values.get("category") or "").strip()
    geography = str(values.get("geography") or "").strip()
    positioning = str(values.get("positioning") or "").strip()
    terms = [v.strip() for v in str(values.get("search_terms") or "").splitlines() if v.strip()]
    raw_urls = [v.strip() for v in str(values.get("competitors") or "").splitlines() if v.strip()]
    countries = [to_iso(str(v)) for v in values.get("countries", [])]
    if (
        not 2 <= len(category) <= 160
        or not 1 <= len(geography) <= 200
        or len(positioning) > 2000
        or not 1 <= len(countries) <= 10
        or None in countries
        or len(terms) > 8
        or any(len(v) > 160 for v in terms)
        or len(raw_urls) > 3
    ):
        raise ValueError("Review the product category, target locations, countries and source limits.")
    urls = list(dict.fromkeys(canonical_url(url) for url in raw_urls))
    payload = {
        "profile_id": profile.id,
        "category": category,
        "geography": geography,
        "positioning": positioning,
        "search_terms": terms or [category, f"{category} alternatives"],
        "competitors": urls,
        "countries": list(dict.fromkeys(countries)),
        "use_index": values.get("use_index") is True,
    }
    if not request_key or len(request_key) > 64:
        raise ValueError("Invalid request key.")
    key = f"{user.id}:{project.id}:strategy:{request_key}"
    old, digest = _replay(session, user, key, payload)
    if old:
        return old
    row = WorkflowOperation(
        owner_user_id=user.id,
        project_id=project.id,
        kind="strategy",
        request_key=key,
        payload_hash=digest,
        payload=payload,
        result={},
        status="queued",
        created_at=clock.now(),
    )
    session.add(row)
    session.flush()
    enqueue(
        session,
        kind="strategy.prepare",
        payload={"operation_id": row.id},
        idempotency_key=f"strategy:{row.id}",
        max_attempts=1,
        clock=clock,
    )
    return row


def _source_company(session, url):
    domain = urlsplit(url).hostname
    if session.get_bind().dialect.name == "postgresql":
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": "company-domain:" + domain},
        )
    row = session.scalar(select(Company).where(Company.normalized_domain == domain).order_by(Company.id))
    if row is None:
        row = Company(name=domain, normalized_domain=domain, website=url)
        session.add(row)
        session.flush()
    return row


@handler("strategy.prepare")
def prepare_strategy(ctx, job, *, llm=None, fetcher=None):
    row = ctx.session.get(WorkflowOperation, job.payload["operation_id"], with_for_update=True)
    if row is None or row.status != "queued":
        return {"skipped": True}
    profile = ctx.session.get(ProjectProfileVersion, row.payload["profile_id"])
    if profile is None or profile.project_id != row.project_id:
        row.status, row.error = "failed", "The source agency profile is unavailable."
        return {"status": row.status}
    candidates = [{"url": url, "basis": "Owner-supplied candidate"} for url in row.payload["competitors"]]
    warnings, sources, competitors = (
        [],
        [
            {
                "id": "owner_input",
                "url": "",
                "text": canonical_json({"agency": profile.content, "strategy": row.payload}),
            }
        ],
        [],
    )
    if row.payload.get("use_index"):
        from paralax.adapters.impl.company_search_index import IndexCompanySearch

        hits = IndexCompanySearch(ctx.session, ctx.clock).search(
            row.payload["category"], country=row.payload["countries"][0], limit=10
        )
        candidates += [{"url": hit.domain, "basis": "Local index candidate"} for hit in hits.items]
    seen = set()
    for candidate in candidates:
        if len(competitors) >= 3:
            break
        try:
            url = canonical_url(candidate["url"])
            domain = urlsplit(url).hostname
            if domain in seen:
                continue
            seen.add(domain)
            company = _source_company(ctx.session, url)
            pages = snapshot_site(
                ctx.session, url, company_id=company.id, max_pages=1, clock=ctx.clock, fetcher=fetcher
            )
            page = next((p for p in pages if p.status == "ok" and p.text), None)
            item = {
                "domain": domain,
                "url": url,
                "basis": candidate["basis"],
                "status": pages[0].status if pages else "unavailable",
                "confirmed": False,
            }
            if page:
                finding = Finding(
                    company_id=company.id,
                    kind="public_fact",
                    method="strategy_source",
                    text=page.text[:1500],
                    source_url=page.fetched_url,
                    observed_at=page.fetched_at,
                    captured_by="strategy.prepare",
                    stale_after=page.expires_at,
                    extra={"snapshot_id": page.id, "basis": "Source excerpt; competitor fit is unconfirmed"},
                )
                ctx.session.add(finding)
                ctx.session.flush()
                item.update(
                    finding_id=finding.id,
                    snapshot_id=page.id,
                    excerpt=finding.text,
                    observed_at=page.fetched_at.isoformat(),
                )
                sources.append({"id": finding.id, "url": finding.source_url, "text": page.text[:12000]})
            competitors.append(item)
        except Exception as exc:  # noqa: BLE001 - record unreadable sources, never change reader or bypass
            from sqlalchemy.exc import SQLAlchemyError

            if isinstance(exc, SQLAlchemyError):
                raise
            competitors.append(
                {
                    "url": candidate["url"],
                    "basis": candidate["basis"],
                    "status": "unavailable",
                    "confirmed": False,
                }
            )
            warnings.append("A candidate source was unreadable; no alternate reader was tried.")
    if llm is None:
        from paralax.agents.brief_drafter.agent import BriefDrafter
        from paralax.agents.knowledge import KnowledgeBase, register_version
        from paralax.llm import LLMClient
        from paralax.training.harness import is_qualified

        register_version(ctx.session, KnowledgeBase.load(BriefDrafter.name), ctx.clock)
        candidate_llm = LLMClient(session=ctx.session, clock=ctx.clock, settings=ctx.settings)
        if is_qualified(ctx.session, BriefDrafter.name, candidate_llm.model_config_hash()):
            llm = candidate_llm
    cards = []
    if llm is not None:
        try:
            value = draft_business(
                llm,
                {
                    "business": profile.content.get("description", ""),
                    "offer": profile.content["offer"],
                    "geography": row.payload["geography"],
                    "research_category": row.payload["category"],
                },
                sources,
            )
            cards = value["segments"]
            for card in cards:
                _validate_card(card)
        except Exception:  # noqa: BLE001 - retain source research and manual drafting on model failure
            cards = []
            warnings.append("Opportunity generation was unavailable or invalid; add your own audience card.")
    else:
        warnings.append("AI opportunities await a qualifying model. Manual audience cards are available.")
    row.result = {
        "profile_id": profile.id,
        "positioning": row.payload["positioning"] or profile.content["offer"],
        "search_terms": row.payload["search_terms"],
        "competitors": competitors,
        "cards": cards,
        "sources": [{"id": s["id"], "url": s["url"]} for s in sources],
        "warnings": warnings,
    }
    row.status, row.revision = "ready", row.revision + 1
    return {"operation_id": row.id, "status": row.status}


def _validate_card(card):
    value = SegmentDraft.model_validate(card).model_dump()
    for key in ("inclusion", "exclusion"):
        if len(value[key]) > 20 or len("\n".join(value[key])) > 2000 or any(len(v) > 300 for v in value[key]):
            raise ValueError("Keep criteria within the campaign intake limits.")
    return value


def save_manual_card(session, row, *, user, values, revision):
    owned_project(session, row.project_id, user)
    if row.kind != "strategy" or row.status != "ready" or revision != row.revision:
        raise ValueError("Reload this strategy before adding a hypothesis.")
    cards = list(row.result.get("cards", []))
    if len(cards) >= 10:
        raise ValueError("Keep at most ten opportunity cards per strategy.")
    card = _validate_card(
        {
            "name": values.get("name"),
            "buyer_role": values.get("buyer_role"),
            "problem": values.get("problem"),
            "rationale": values.get("rationale"),
            "source_ids": ["owner_input"],
            "inclusion": [v.strip() for v in str(values.get("inclusion") or "").splitlines() if v.strip()],
            "exclusion": [v.strip() for v in str(values.get("exclusion") or "").splitlines() if v.strip()],
        }
    )
    row.result, row.revision = {**row.result, "cards": [*cards, card]}, row.revision + 1


def choose_opportunity(session, row, *, user, index, revision, request_key, clock, buyer_role=None):
    owned_operation(session, row.id, user, lock=True)
    if row.kind != "strategy" or row.status != "ready" or row.revision != revision:
        raise ValueError("Reload the current strategy before choosing an audience.")
    profile = latest_profile(session, row.project_id)
    if profile is None or profile.id != row.payload["profile_id"]:
        raise ValueError("The agency profile changed. Prepare a strategy using its current version.")
    cards = row.result.get("cards", [])
    if not 0 <= index < len(cards):
        raise ValueError("Choose a current opportunity card.")
    card = _validate_card(cards[index])
    if buyer_role is not None:
        card = _validate_card({**card, "buyer_role": buyer_role})
    from paralax.services.campaign_creator import start_creation

    return start_creation(
        session,
        user=user,
        inputs={
            "mode": "agency",
            "project_id": row.project_id,
            "request_key": request_key,
            "agency_name": profile.content["name"],
            "offer": profile.content["offer"],
            "agency_description": profile.content.get("description", ""),
            "audience": card["name"],
            "buyer_role": card["buyer_role"],
            "problem": card["problem"],
            "inclusion": "\n".join(card["inclusion"]),
            "exclusion": "\n".join(card["exclusion"]),
            "geography": row.payload["geography"],
            "countries": row.payload["countries"],
        },
        clock=clock,
    )
