"""Read-only company source composition for the Market Mapper; results remain candidates."""

from paralax.adapters.impl._common import AdapterNotConfigured
from paralax.adapters.impl.company_search_index import IndexCompanySearch
from paralax.adapters.registry import get_adapter
from paralax.agents.market_mapper.dedupe import listing_from_fixture
from paralax.orchestrator.errors import Permanent, Retryable


def discover_company_candidates(ctx, campaign, *, query: str, industry: str, cfg, limit: int = 50):
    hits, warnings = [], []
    local = IndexCompanySearch(ctx.session, ctx.clock).search(query, country="AE", limit=limit)
    hits.extend(local.items)
    if len(hits) < limit:
        source = None
        try:
            source = get_adapter(
                "company_search", session=ctx.session, campaign_id=campaign.id, clock=ctx.clock
            )
            if getattr(source, "name", "") != "index":
                result = source.search(query, country="AE", limit=limit - len(hits))
                hits.extend(result.items)
        except AdapterNotConfigured:
            pass
        except (Permanent, Retryable) as exc:
            # Unavailable paid source never prevents the campaign using eligible free sources.
            warnings.append(type(exc).__name__ + ": company data source unavailable")
        finally:
            close = getattr(source, "close", None)
            if close:
                close()
    unique = {hit.domain: hit for hit in hits}
    listings = []
    for hit in unique.values():
        row = listing_from_fixture(
            cfg,
            {
                "fixture_id": f"{hit.source}:{hit.domain}",
                "id": "",
                "displayName": {"text": hit.name},
                "websiteUri": f"https://{hit.domain}",
                "formattedAddress": "United Arab Emirates",
            },
        )
        row.industry_hint = industry
        listings.append(row)
    provenance = {
        hit.domain: {"kind": hit.source, "url": hit.source_url, "retrieved_at": hit.fetched_at.isoformat()}
        for hit in unique.values()
    }
    return listings, provenance, warnings
