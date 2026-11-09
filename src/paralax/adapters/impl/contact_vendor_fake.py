"""Fake paid contact-data vendor for tests and the demo (never picked implicitly; bind it explicitly).

``records`` maps a lookup key (company domain, or ``domain|person name`` lower-cased) to a list of
``{"channel", "value", "is_personal"?}``. Each reveal costs ``cost_usd`` (``premium_cost_usd`` at the
premium tier) and is recorded in ``calls``.
"""

from __future__ import annotations

from typing import Any

from paralax.adapters.capabilities.contact_vendor import Tier, VendorDetail, VendorQuery, VendorReveal
from paralax.core.clock import Clock, SystemClock


def vendor_key(q: VendorQuery) -> str:
    base = (q.company_domain or q.company_name).strip().lower()
    return f"{base}|{q.person_name.strip().lower()}" if q.person_name else base


class FakeContactVendor:
    name = "fake_vendor"

    def __init__(
        self,
        records: dict[str, list[dict[str, Any]]] | None = None,
        *,
        cost_usd: float = 0.2,
        premium_cost_usd: float = 1.0,
        clock: Clock | None = None,
    ) -> None:
        self.records = {k.lower(): list(v) for k, v in (records or {}).items()}
        self.cost_usd = cost_usd
        self.premium_cost_usd = premium_cost_usd
        self.clock = clock or SystemClock()
        self.calls: list[tuple[str, str]] = []

    def estimate_cost_usd(self, query: VendorQuery, *, tier: Tier) -> float:
        return self.premium_cost_usd if tier == "premium" else self.cost_usd

    def reveal(self, query: VendorQuery, *, tier: Tier) -> VendorReveal:
        key = vendor_key(query)
        self.calls.append((key, tier))
        wanted = set(query.channels or ["email", "whatsapp", "phone"])
        details = [
            VendorDetail(channel=d["channel"], value=str(d["value"]), is_personal=bool(d.get("is_personal")))
            for d in self.records.get(key, [])
            if d.get("channel") in wanted
        ]
        return VendorReveal(
            vendor=self.name,
            request_id=f"fake-{len(self.calls)}",
            tier=tier,
            details=details,
            credits_used=1.0 if details else 0.0,
            cost_usd=self.estimate_cost_usd(query, tier=tier),
            revealed_at=self.clock.now(),
        )


def _factory(ctx: Any) -> FakeContactVendor:
    return FakeContactVendor(ctx.config.get("records"), clock=ctx.clock)


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("contact_vendor", "fake", _factory)
