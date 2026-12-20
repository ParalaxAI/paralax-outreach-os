"""Paralax-owned search-preview contract, independent of any vendor API."""

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class CompanyFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    definition: str = Field(default="", max_length=2000)
    definition_exclude: str = Field(default="", max_length=2000)
    geo_include: list[str] = Field(default_factory=list, max_length=30)


class PeopleFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_titles: list[str] = Field(default_factory=list, max_length=30)
    job_titles_exclude: str = Field(default="", max_length=2000)


class WorkflowFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company_filters: CompanyFilters
    people_filters: PeopleFilters


def validate_filters(value):
    try:
        parsed = WorkflowFilters.model_validate(value)
    except ValidationError as exc:
        raise ValueError("Invalid structured filters; review the supported fields.") from exc
    if not any(value.values()):
        raise ValueError("Provide at least one targeting filter.")
    if any(len(c) != 2 or not c.isalpha() or c != c.upper() for c in parsed.company_filters.geo_include):
        raise ValueError("Use uppercase two-letter country codes.")
    return parsed.model_dump(exclude_unset=True)
