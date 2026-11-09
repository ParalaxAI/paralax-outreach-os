"""Deterministic WhatsApp live-check for tests and the demo. Never sends anything.

``results`` maps a number (any format; normalised to E.164) to ``{"result": "found" | "not_found" | "error",
"name": str, "is_business": bool}``. Unlisted numbers: ``default`` (``"found"`` with an empty name unless
configured otherwise). ``calls`` records every number checked, in order.
"""

from __future__ import annotations

from typing import Any

from paralax.adapters.capabilities.whatsapp_check import WhatsAppCheck
from paralax.core.clock import Clock, SystemClock
from paralax.domain.normalize import normalize_phone


class FakeWhatsAppChecker:
    name = "fake"

    def __init__(
        self,
        results: dict[str, dict[str, Any]] | None = None,
        *,
        default: str = "found",
        clock: Clock | None = None,
    ) -> None:
        self.results = {(normalize_phone(k) or k): dict(v) for k, v in (results or {}).items()}
        self.default = default
        self.clock = clock or SystemClock()
        self.calls: list[str] = []

    def check(self, number_e164: str, *, account: Any = None) -> WhatsAppCheck:
        num = normalize_phone(number_e164) or number_e164
        self.calls.append(num)
        spec = self.results.get(num, {"result": self.default})
        result = str(spec.get("result") or "error")
        if result == "found":
            return WhatsAppCheck(
                number=num,
                live=True,
                name=str(spec.get("name") or ""),
                is_business=bool(spec.get("is_business")),
                provider=self.name,
                checked_at=self.clock.now(),
            )
        if result == "not_found":
            return WhatsAppCheck(number=num, live=False, provider=self.name, checked_at=self.clock.now())
        return WhatsAppCheck(
            number=num,
            live=None,
            provider=self.name,
            error=str(spec.get("error_type") or "lookup_error")[:64],
            checked_at=self.clock.now(),
        )


def _factory(ctx: Any) -> FakeWhatsAppChecker:
    return FakeWhatsAppChecker(
        ctx.config.get("results"), default=str(ctx.config.get("default") or "found"), clock=ctx.clock
    )


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("whatsapp_check", "fake", _factory)
