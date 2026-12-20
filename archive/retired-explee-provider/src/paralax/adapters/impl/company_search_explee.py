from decimal import Decimal

from paralax.adapters.capabilities.company_search import CompanyHit, CompanySearchResult
from paralax.adapters.impl._common import adapter_settings, meter_for
from paralax.adapters.impl.explee_data import ExpleeData, credits
from paralax.adapters.registry import register_impl
from paralax.core.clock import SystemClock
from paralax.domain.normalize import normalize_domain


class ExpleeCompanySearch(ExpleeData):
    name = "explee"

    def __init__(self, key, *, clock=None, **kwargs):
        super().__init__(key, **kwargs)
        self.clock = clock or SystemClock()

    def search(self, query, *, country="AE", limit=50, page=1):
        if not query.strip() or not 1 <= limit <= 1000 or page < 1:
            raise ValueError("Provide a company query, page >=1 and limit from 1 to 1000.")
        data = self.call(
            "/search/companies",
            {
                "filters": {"definition": query, "geo_include": [country], "geo_include_empty": False},
                "page": page,
                "page_size": limit,
            },
            capability="company_search",
            ceiling=limit * 0.005,
        )
        items = []
        for row in data.get("companies") or []:
            domain = normalize_domain(row.get("domain") or "")
            if domain and row.get("geo") == country:
                items.append(
                    CompanyHit(
                        name=row.get("name") or domain,
                        domain=domain,
                        industry=row.get("industry") or "",
                        size_band=str(row.get("size") or ""),
                        location=row.get("geo") or "",
                        source="explee",
                        source_url=row.get("url") or f"https://{domain}",
                        fetched_at=self.clock.now(),
                    )
                )
        used = credits(data)
        return CompanySearchResult(
            items=items,
            source="explee",
            page=page,
            next_page=page + 1 if len(data.get("companies") or []) == limit else None,
            credits_used=float(used),
            cost_usd=float(used * Decimal("0.01")),
        )


def _factory(ctx):
    from paralax.adapters.impl._common import AdapterNotConfigured

    if ctx.session is None or ctx.session.get_bind().dialect.name != "postgresql":
        raise AdapterNotConfigured("Paid Explee data requires a Postgres context.")
    clock = ctx.clock or SystemClock()
    required = {f"campaign:{ctx.campaign_id}", f"explee:{clock.now():%Y-%m}"}
    if not ctx.campaign_id or not required <= set(ctx.config.get("budget_scopes") or []):
        raise AdapterNotConfigured("Explee needs approved campaign and current provider-month budget scopes.")
    return ExpleeCompanySearch(
        adapter_settings().explee_api_key.get_secret_value(),
        meter=meter_for(ctx),
        clock=clock,
        budget_scopes=ctx.config["budget_scopes"],
    )


register_impl("company_search", "explee", _factory)
