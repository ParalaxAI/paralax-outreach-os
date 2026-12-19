from paralax.adapters.capabilities.company_search import CompanySearchResult
from paralax.adapters.registry import register_impl


class FakeCompanySearch:
    name = "fake"

    def __init__(self, items=None):
        self.items = list(items or [])

    def search(self, query, *, country="AE", limit=50, page=1):
        return CompanySearchResult(source="fake", items=self.items[:limit], page=page)


register_impl("company_search", "fake", lambda ctx: FakeCompanySearch(ctx.config.get("items")))
