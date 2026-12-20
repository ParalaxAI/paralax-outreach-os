"""Validated owner targeting stored inside the approved brief snapshot."""

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from paralax.domain.countries import to_iso


class Targeting(BaseModel):
    model_config = ConfigDict(extra="forbid")
    audience: str = Field(min_length=1, max_length=160)
    buyer_role: str = Field(min_length=1, max_length=500)
    geography: str = Field(min_length=1, max_length=200)
    countries: list[str] = Field(min_length=1, max_length=10)
    inclusion: list[str] = Field(default_factory=list, max_length=20)
    exclusion: list[str] = Field(default_factory=list, max_length=20)
    basis: str = Field(default="Owner-defined guidance; verify fit from evidence.", max_length=300)

    @field_validator("countries")
    @classmethod
    def known_countries(cls, values):
        if any(to_iso(value) != value for value in values):
            raise ValueError("Choose recognised country codes.")
        return values

    @field_validator("inclusion", "exclusion")
    @classmethod
    def bounded_criteria(cls, values):
        if any(not value.strip() or len(value) > 300 for value in values):
            raise ValueError("Each criterion must contain between one and 300 characters.")
        return values


def normalize_targeting(value):
    try:
        return Targeting.model_validate(value).model_dump()
    except ValidationError as exc:
        raise ValueError("Review the target audience, roles, locations and criteria lengths.") from exc
