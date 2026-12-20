from decimal import Decimal

from paralax.adapters.capabilities.contact_vendor import VendorDetail, VendorReveal
from paralax.adapters.impl._common import adapter_settings, meter_for
from paralax.adapters.impl.explee_data import ExpleeData, credits
from paralax.adapters.registry import register_impl
from paralax.core.clock import SystemClock
from paralax.domain.normalize import normalize_domain, normalize_email, normalize_phone


class ExpleeContactVendor(ExpleeData):
    name = "explee"

    def __init__(self, key, *, clock=None, **kwargs):
        super().__init__(key, **kwargs)
        self.clock = clock or SystemClock()

    @staticmethod
    def _operations(query, tier):
        names = query.person_name.strip().split(None, 1)
        channels = set(query.channels or ["email", "phone"])
        calls = []
        if "email" in channels and len(names) == 2 and query.company_domain:
            calls.append(
                (
                    "/enrich/email",
                    {
                        "first_name": names[0],
                        "last_name": names[1],
                        "company_domain": query.company_domain,
                        "preset": tier,
                    },
                    0.05 if tier == "premium" else 0.015,
                )
            )
        if channels & {"phone", "whatsapp"} and query.linkedin_url:
            calls.append(
                (
                    "/enrich/phone",
                    {
                        "linkedin_url": query.linkedin_url,
                        "preset": "premium" if tier == "premium" else "basic_new",
                    },
                    0.30 if tier == "premium" else 0.15,
                )
            )
        return calls

    def estimate_cost_usd(self, query, *, tier):
        return sum(c[2] for c in self._operations(query, tier))

    def reveal(self, query, *, tier):
        details, used = [], Decimal(0)
        for path, payload, ceiling in self._operations(query, tier):
            data = self.call(path, payload, capability="contact_vendor", ceiling=ceiling)
            used += credits(data)
            if path.endswith("email") and data.get("email"):
                value = normalize_email(data["email"])
                # Candidate must belong to the requested employer; provider verification is not ours.
                if normalize_domain(value.rsplit("@", 1)[-1]) == normalize_domain(query.company_domain):
                    details.append(VendorDetail(channel="email", value=value))
            elif path.endswith("phone") and data.get("phone"):
                value = normalize_phone(data["phone"], query.country)
                if value:
                    details.append(VendorDetail(channel="phone", value=value, is_personal=True))
        return VendorReveal(
            vendor="explee",
            request_id="",
            tier=tier,
            details=details,
            credits_used=float(used),
            cost_usd=float(used * Decimal("0.01")),
            revealed_at=self.clock.now(),
        )


def _factory(ctx):
    from paralax.adapters.impl._common import AdapterNotConfigured

    if ctx.session is None or ctx.session.get_bind().dialect.name != "postgresql":
        raise AdapterNotConfigured("Paid Explee data requires a Postgres context.")
    clock = ctx.clock or SystemClock()
    required = {f"campaign:{ctx.campaign_id}", f"explee:{clock.now():%Y-%m}"}
    if not ctx.campaign_id or not required <= set(ctx.config.get("budget_scopes") or []):
        raise AdapterNotConfigured("Explee needs approved campaign and current provider-month budget scopes.")
    return ExpleeContactVendor(
        adapter_settings().explee_api_key.get_secret_value(),
        meter=meter_for(ctx),
        clock=clock,
        budget_scopes=ctx.config["budget_scopes"],
    )


register_impl("contact_vendor", "explee", _factory)
