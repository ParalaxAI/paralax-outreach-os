"""In-memory LinkedIn profile reader for tests and the demo (records which account read what)."""

from __future__ import annotations

from typing import Any


class FakeProfileReader:
    name = "fake"

    def __init__(self, profiles: dict[str, dict[str, Any]] | None = None) -> None:
        self.profiles = profiles or {}
        self.calls: list[tuple[str, str]] = []

    def read_profile(self, account_id: str, profile_ref: str) -> dict[str, Any]:
        self.calls.append((account_id, profile_ref))
        return dict(self.profiles.get(profile_ref, {"profile_ref": profile_ref}))


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("linkedin_profile", "fake", lambda ctx: FakeProfileReader(ctx.config.get("profiles")))
