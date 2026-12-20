"""Optional public-company semantic retrieval. Retrieval never qualifies a target."""

from __future__ import annotations

import hashlib
import json
import math

from sqlalchemy import select, text

from paralax.db.models import Company, CompanyEmbedding, SiteResource
from paralax.services.site_snapshots import cached_snapshot

MODEL = "text-embedding-3-small"


def index_company(session, company, *, llm, clock) -> CompanyEmbedding | None:
    resources = list(session.scalars(select(SiteResource).where(SiteResource.company_id == company.id)))
    if any(r.erased_at for r in resources):
        return None
    snippets = [company.name]
    for resource in resources:
        snapshot = cached_snapshot(session, resource.url, clock)
        if snapshot and snapshot.status == "ok":
            snippets.append(snapshot.text[:8000])
    body = "\n".join(snippets)[:16000]
    digest = hashlib.sha256(body.encode()).hexdigest()
    old = session.scalar(
        select(CompanyEmbedding).where(
            CompanyEmbedding.company_id == company.id,
            CompanyEmbedding.model == MODEL,
            CompanyEmbedding.content_hash == digest,
        )
    )
    if old:
        return old
    vector = llm.embed_texts([body], model=MODEL)[0]
    row = CompanyEmbedding(
        company_id=company.id, model=MODEL, content_hash=digest, embedding=vector, fetched_at=clock.now()
    )
    session.add(row)
    session.flush()
    return row


def _cosine(left, right) -> float:
    if len(left) != len(right):
        return -1.0
    denom = math.sqrt(sum(x * x for x in left) * sum(y * y for y in right))
    return sum(x * y for x, y in zip(left, right, strict=True)) / denom if denom else -1.0


def similar_companies(session, text_or_domain: str, *, llm, clock, country="AE", limit=20) -> list[Company]:
    if not 1 <= limit <= 100:
        raise ValueError("Choose between 1 and 100 results.")
    # Explicit opt-in call. Local structured search remains the caller's fallback on provider failure.
    from paralax.domain.normalize import normalize_domain

    seed = session.scalar(
        select(Company).where(Company.normalized_domain == normalize_domain(text_or_domain))
    )
    query_text = text_or_domain
    if seed:
        resources = list(session.scalars(select(SiteResource).where(SiteResource.company_id == seed.id)))
        if any(resource.erased_at for resource in resources):
            return []
        query_text = seed.name
        for resource in resources:
            snapshot = cached_snapshot(session, resource.url, clock)
            if snapshot and snapshot.status == "ok":
                query_text += "\n" + snapshot.text[:8000]
    query_vector = llm.embed_texts([query_text[:16000]], model=MODEL)[0]
    conditions = [Company.country == country, CompanyEmbedding.model == MODEL]
    candidates = list(
        session.execute(
            select(Company, CompanyEmbedding)
            .join(
                CompanyEmbedding,
                CompanyEmbedding.company_id == Company.id,
            )
            .where(*conditions)
            .order_by(CompanyEmbedding.fetched_at.desc())
            .limit(1000)
        )
    )
    erased = set(session.scalars(select(SiteResource.company_id).where(SiteResource.erased_at.is_not(None))))
    unique = {}
    for company, embedding in candidates:
        if embedding.embedding and company.id not in erased and company.id not in unique:
            unique[company.id] = (company, embedding)
    if session.get_bind().dialect.name == "postgresql" and session.scalar(
        text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
    ):
        # Optional extension, no schema dependency or automatic installation. JSON storage preserves
        # SQLite compatibility; a native vector index can be added after measuring this bounded pool.
        ids = list(unique)
        if ids:
            rows = session.execute(
                text(
                    "SELECT company_id FROM (SELECT DISTINCT ON (company_id) * "
                    "FROM company_embeddings WHERE model=:model "
                    "AND company_id = ANY(:ids) ORDER BY company_id, fetched_at DESC) latest "
                    "ORDER BY CAST(CAST(embedding AS text) AS vector) <=> CAST(:query AS vector) LIMIT :limit"
                ),
                {"model": MODEL, "ids": ids, "query": json.dumps(query_vector), "limit": limit},
            )
            ordered = list(dict.fromkeys(row[0] for row in rows))
            return [unique[key][0] for key in ordered]
    ranked = sorted(unique.values(), key=lambda row: _cosine(row[1].embedding, query_vector), reverse=True)
    return [row[0] for row in ranked[:limit]]
