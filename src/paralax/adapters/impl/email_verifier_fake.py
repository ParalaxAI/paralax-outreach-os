"""Deterministic verifier for tests and the demo.

Explicit ``results`` win; otherwise: ``*@invalid.test`` / ``bounce*`` -> invalid, ``*@catchall.test`` ->
catch_all, ``*@mailinator.com`` -> disposable, anything else -> valid. Role local parts set ``role_account``.
"""

from __future__ import annotations

from typing import Any

from paralax.adapters.capabilities.email_verifier import Verification
from paralax.core.clock import Clock, SystemClock
from paralax.domain.normalize import normalize_email
from paralax.orchestrator.errors import Permanent

ROLE_LOCAL_PARTS = {"info", "sales", "contact", "hello", "admin", "support", "enquiries", "office"}


class FakeEmailVerifier:
    name = "fake"

    def __init__(self, results: dict[str, str] | None = None, *, clock: Clock | None = None) -> None:
        self.results = {normalize_email(k): v for k, v in (results or {}).items()}
        self.clock = clock or SystemClock()
        self.checked: list[str] = []

    def verify(self, email: str) -> Verification:
        addr = normalize_email(email)
        if "@" not in addr:
            raise Permanent("email_verifier: not an email address")
        self.checked.append(addr)
        local, domain = addr.split("@", 1)
        status = self.results.get(addr)
        if status is None:
            if domain == "invalid.test" or local.startswith("bounce"):
                status = "invalid"
            elif domain == "catchall.test":
                status = "catch_all"
            elif domain == "mailinator.com":
                status = "disposable"
            else:
                status = "valid"
        return Verification(
            email=addr,
            status=status,  # type: ignore[arg-type]
            provider=self.name,
            role_account=local in ROLE_LOCAL_PARTS,
            provider_raw={"fake": status},
            checked_at=self.clock.now(),
        )


def _factory(ctx: Any) -> FakeEmailVerifier:
    return FakeEmailVerifier(ctx.config.get("results"), clock=ctx.clock)


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("email_verifier", "fake", _factory)
