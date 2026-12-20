from paralax.adapters.capabilities.company_search import CompanyHit, CompanySearchResult
from paralax.adapters.impl._common import AdapterNotConfigured
from paralax.adapters.impl.company_search_index import IndexCompanySearch
from paralax.adapters.registry import register_impl
from paralax.core.clock import SystemClock
from paralax.llm import LLMClient
from paralax.llm.errors import LLMBudgetExceeded, LLMUnavailable
from paralax.services.company_search_index import similar_companies


class SemanticCompanySearch:
    name = "semantic"

    def __init__(self, session, *, llm, clock=None):
        self.session, self.llm, self.clock = session, llm, clock or SystemClock()

    def search(self, query, *, country="AE", limit=50, page=1):
        if page != 1:
            return CompanySearchResult(source=self.name, page=page)
        try:
            rows = similar_companies(
                self.session, query, llm=self.llm, clock=self.clock, country=country, limit=min(limit, 100)
            )
        except (LLMUnavailable, LLMBudgetExceeded):
            return IndexCompanySearch(self.session, self.clock).search(query, country=country, limit=limit)
        return CompanySearchResult(
            source=self.name,
            items=[
                CompanyHit(
                    name=c.name,
                    domain=c.normalized_domain or "",
                    source=self.name,
                    source_url=c.website,
                    location=c.country,
                    fetched_at=c.updated_at,
                )
                for c in rows
                if c.normalized_domain
            ],
        )


def _factory(ctx):
    if not ctx.config.get("enable_embeddings") or ctx.session is None:
        raise AdapterNotConfigured("Semantic retrieval requires explicit metered embedding opt-in.")
    return SemanticCompanySearch(
        ctx.session,
        llm=LLMClient(
            session=ctx.session,
            clock=ctx.clock,
            campaign_id=ctx.campaign_id,
            job_id=ctx.job_id,
        ),
        clock=ctx.clock,
    )


register_impl("company_search", "semantic", _factory)
