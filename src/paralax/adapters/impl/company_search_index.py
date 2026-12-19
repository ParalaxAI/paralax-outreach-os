from sqlalchemy import or_, select

from paralax.adapters.capabilities.company_search import CompanyHit, CompanySearchResult
from paralax.adapters.registry import register_impl
from paralax.core.clock import SystemClock
from paralax.db.models import Company


class IndexCompanySearch:
    name = "index"

    def __init__(self, session, clock=None):
        self.session, self.clock = session, clock or SystemClock()

    def search(self, query, *, country="AE", limit=50, page=1):
        limit = max(1, min(int(limit), 1000))
        if page < 1:
            raise ValueError("Page numbers start at 1.")
        conditions = [Company.country == country, Company.normalized_domain.is_not(None)]
        for word in query.split()[:10]:
            conditions.append(
                or_(
                    Company.name.icontains(word, autoescape=True),
                    Company.normalized_domain.icontains(word, autoescape=True),
                )
            )
        rows = list(
            self.session.scalars(
                select(Company)
                .where(*conditions)
                .order_by(Company.id)
                .offset((page - 1) * limit)
                .limit(limit + 1)
            )
        )
        return CompanySearchResult(
            source=self.name,
            page=page,
            next_page=page + 1 if len(rows) > limit else None,
            items=[
                CompanyHit(
                    name=c.name,
                    domain=c.normalized_domain,
                    location=c.country,
                    source=self.name,
                    source_url=c.website,
                    fetched_at=c.updated_at,
                )
                for c in rows[:limit]
            ],
        )


register_impl("company_search", "index", lambda ctx: IndexCompanySearch(ctx.session, ctx.clock))
