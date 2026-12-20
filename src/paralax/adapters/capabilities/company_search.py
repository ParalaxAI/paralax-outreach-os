"""Company discovery returns candidates, not verified contacts or measured buyer intent."""

from datetime import datetime
from typing import Protocol

from pydantic import BaseModel, Field


class CompanyHit(BaseModel):
    name: str
    domain: str
    industry: str = ""
    size_band: str = ""
    location: str = ""
    source: str
    source_url: str = ""
    fetched_at: datetime


class CompanySearchResult(BaseModel):
    items: list[CompanyHit] = Field(default_factory=list)
    source: str
    page: int = 1
    next_page: int | None = None
    credits_used: float = 0
    cost_usd: float = 0
    partial: bool = False


class CompanySearch(Protocol):
    def search(
        self,
        query: str,
        *,
        country: str = "AE",
        limit: int = 50,
        page: int = 1,
    ) -> CompanySearchResult: ...
