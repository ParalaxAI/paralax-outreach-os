"""Treg (treg.to) as the Contact Finder's paid vendor (``contact_vendor``; owner, 2 Dec 2026: a capped trial).

Treg routes one lookup across many contact-data providers, cheapest per hit first, and bills per call (most
misses are free). Docs read 2 Dec 2026 (github.com/superdesigndev/treg, USAGE.md "Routed endpoints",
treg.to/llms.txt):
- ``POST {base}/call/treg.people.email.find`` and ``.../treg.people.phone.find``, header ``X-Treg-Token``,
  JSON body ``{"linkedin_url"}`` or ``{"full_name", "domain"}``.
- ``X-Treg-Route-Verify: true`` checks a hit in the same call (email: mailbox verdict valid / invalid /
  catch_all / risky / unknown; phone: HLR live / dead / unknown), each check its own small charge.
- ``X-Treg-Route-Max-Cost`` caps one call in USD (find + check together).
- Answer ``{output, raw, _treg: {served_by, tried, charged_micro, verification, domain_match}}``; the price
  is ``_treg.charged_micro`` (micro-USD) or the ``X-Treg-Cost-Micro`` header. 402 = balance empty.
UNVERIFIED until the first live call: the field names inside ``output`` (read defensively below).

Our rules on top (CF-002, CF-036, CF-038): a Treg hit is only a CANDIDATE; the Contact Finder still runs our
own email verifier and WhatsApp live-check. Dropped here: an email Treg's check called ``invalid``, an email
at another company's domain (``domain_match: false``: usually a former employer), a line HLR called ``dead``.
Only the email / number leave this adapter (nothing else the provider returns). Never ``treg upload``:
our keys stay in our ``.env``.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from paralax.adapters.capabilities.contact_vendor import Tier, VendorDetail, VendorQuery, VendorReveal
from paralax.adapters.impl._common import NULL_METER, AdapterNotConfigured, Meter, adapter_settings, meter_for
from paralax.core.clock import Clock, SystemClock
from paralax.domain.normalize import normalize_phone
from paralax.orchestrator.errors import Permanent, Retryable

EMAIL_TOOL = "treg.people.email.find"
PHONE_TOOL = "treg.people.phone.find"
# per-call ceilings (USD, find + verification): Priority 1 companies may spend more (CF-034)
MAX_COST_USD: dict[str, float] = {"basic": 0.15, "premium": 0.40}
FREE_MAIL = (
    "gmail.com",
    "googlemail.com",
    "outlook.com",
    "hotmail.com",
    "yahoo.com",
    "icloud.com",
    "live.com",
)
_EMAIL_KEYS = ("email", "work_email", "email_address", "personal_email", "emails")
_PHONE_KEYS = ("phone", "mobile", "mobile_phone", "phone_number", "phones", "phone_numbers", "mobile_phones")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _first(v: Any, keys: tuple[str, ...]) -> str:
    """The first usable value under ``keys`` (a string, a list of strings or of {value|email|number})."""
    if isinstance(v, list):
        for item in v:
            got = _first(item, keys)
            if got:
                return got
        return ""
    if not isinstance(v, dict):
        return ""
    for k in keys:
        x = v.get(k)
        if isinstance(x, str) and x.strip():
            return x.strip()
        if isinstance(x, list):
            for item in x:
                if isinstance(item, str) and item.strip():
                    return item.strip()
                if isinstance(item, dict):
                    for kk in ("value", "email", "number", "phone", "address"):
                        if isinstance(item.get(kk), str) and item[kk].strip():
                            return item[kk].strip()
    return ""


class TregContactVendor:
    name = "treg"

    def __init__(
        self,
        token: str,
        *,
        base_url: str = "https://treg.to",
        transport: httpx.BaseTransport | None = None,
        timeout: float = 90.0,
        meter: Meter = NULL_METER,
        clock: Clock | None = None,
        max_cost_usd: dict[str, float] | None = None,
    ) -> None:
        if not token:
            raise AdapterNotConfigured("TREG_API_TOKEN must be set")
        self.meter = meter
        self.clock = clock or SystemClock()
        self.max_cost = {**MAX_COST_USD, **(max_cost_usd or {})}
        # what the last reveal asked and got, per lookup (for the trial report; never stored on a lead)
        self.last_trace: list[dict[str, Any]] = []
        self._c = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            transport=transport,
            headers={"X-Treg-Token": token, "accept": "application/json"},
        )

    # ------------------------------------------------------------ the capability

    @staticmethod
    def _tools(query: VendorQuery) -> list[str]:
        wanted = set(query.channels or ["email", "whatsapp", "phone"])
        tools = []
        if "email" in wanted:
            tools.append(EMAIL_TOOL)
        if wanted & {"whatsapp", "phone"}:
            tools.append(PHONE_TOOL)
        return tools

    def estimate_cost_usd(self, query: VendorQuery, *, tier: Tier) -> float:
        """The most this reveal can cost: every lookup at its per-call ceiling (the real price is lower)."""
        if not self._body(query):
            return 0.0
        return round(len(self._tools(query)) * self.max_cost[tier], 4)

    @staticmethod
    def _body(query: VendorQuery) -> dict[str, str] | None:
        if query.linkedin_url.strip():
            return {"linkedin_url": query.linkedin_url.strip()}
        if query.person_name.strip() and query.company_domain.strip():
            return {"full_name": query.person_name.strip(), "domain": query.company_domain.strip().lower()}
        return None  # Treg finds people, not a company's general inbox

    def reveal(self, query: VendorQuery, *, tier: Tier) -> VendorReveal:
        now = self.clock.now()
        body = self._body(query)
        details: list[VendorDetail] = []
        cost = 0.0
        served: list[str] = []
        self.last_trace = []
        if body is not None:
            wanted = set(query.channels or ["email", "whatsapp", "phone"])
            for tool in self._tools(query):
                data = self._call(tool, body, tier=tier)
                meta = data.get("_treg") if isinstance(data.get("_treg"), dict) else {}
                cost += float(meta.get("charged_micro") or 0) / 1_000_000
                if meta.get("served_by"):
                    served.append(str(meta["served_by"]))
                verdict = str((meta.get("verification") or {}).get("verdict") or "").lower()
                output = data.get("output")
                trace: dict[str, Any] = {
                    "tool": tool,
                    "served_by": meta.get("served_by") or "",
                    "tried": meta.get("tried") or [],
                    "cost_usd": float(meta.get("charged_micro") or 0) / 1_000_000,
                    "verdict": verdict,
                    "found": "",
                    "kept": False,
                    "why": "",
                }
                self.last_trace.append(trace)
                if tool == EMAIL_TOOL:
                    email = _first(output, _EMAIL_KEYS).lower()
                    trace["found"] = email
                    if not _EMAIL_RE.match(email):
                        trace["why"] = (
                            "no email found" if meta.get("outcome") != "pending" else "still pending"
                        )
                        continue
                    if verdict == "invalid":
                        trace["why"] = "Treg's check: mailbox invalid"
                        continue
                    if meta.get("domain_match") is False:
                        trace["why"] = "address at another company's domain (likely a former employer)"
                        continue
                    domain = email.rsplit("@", 1)[-1]
                    details.append(
                        VendorDetail(channel="email", value=email, is_personal=domain in FREE_MAIL)
                    )
                    trace["kept"] = True
                else:
                    raw_phone = _first(output, _PHONE_KEYS)
                    phone = normalize_phone(raw_phone)
                    trace["found"] = phone or raw_phone
                    if not phone:
                        trace["why"] = "no number found" if not raw_phone else "not a valid number"
                        continue
                    if verdict == "dead":
                        trace["why"] = "line check: not live"
                        continue
                    for ch in ("whatsapp", "phone"):
                        if ch in wanted:
                            details.append(VendorDetail(channel=ch, value=phone, is_personal=True))
                    trace["kept"] = True
        rid = "treg:" + ("+".join(served) if served else "none") + f":{int(now.timestamp())}"
        return VendorReveal(
            vendor=self.name,
            request_id=rid,
            tier=tier,
            details=details,
            credits_used=float(len(details)),
            cost_usd=round(cost, 6),
            revealed_at=now,
        )

    # ------------------------------------------------------------ HTTP

    def _call(self, tool: str, body: dict[str, str], *, tier: Tier) -> dict[str, Any]:
        headers = {"X-Treg-Route-Verify": "true", "X-Treg-Route-Max-Cost": f"{self.max_cost[tier]:.2f}"}

        def go() -> dict[str, Any]:
            try:
                r = self._c.post(f"/call/{tool}", json=body, headers=headers)
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
                raise Retryable(f"treg: cannot reach the API ({type(exc).__name__})") from exc
            except httpx.TransportError as exc:
                raise Retryable(f"treg: {type(exc).__name__}") from exc
            if r.status_code == 402:
                raise Permanent("treg: the Treg balance is empty (top up at treg.to)")
            if r.status_code in (401, 403):
                raise Permanent("treg: the token was refused (check TREG_API_TOKEN)")
            if r.status_code == 429 or r.status_code >= 500:
                raise Retryable(f"treg: {tool} -> {r.status_code}")
            if r.status_code == 202:  # an async provider still working: nothing usable yet
                return {"output": None, "_treg": {"charged_micro": 0, "outcome": "pending"}}
            if r.status_code >= 400:
                raise Permanent(f"treg: {tool} -> {r.status_code}")
            try:
                data = r.json()
            except ValueError:
                data = {}
            if not isinstance(data, dict):
                data = {"output": data}
            meta = data.setdefault("_treg", {}) if isinstance(data.get("_treg", {}), dict) else {}
            if not meta.get("charged_micro") and r.headers.get("X-Treg-Cost-Micro", "").isdigit():
                meta["charged_micro"] = int(r.headers["X-Treg-Cost-Micro"])
            return data

        def price(data: dict[str, Any]) -> float:
            return float((data.get("_treg") or {}).get("charged_micro") or 0) / 1_000_000

        return self.meter.call(
            "contact_vendor", self.name, go, cost_usd=self.max_cost[tier], units=1, cost_of=price
        )

    def close(self) -> None:
        self._c.close()


def _factory(ctx: Any) -> TregContactVendor:
    s = adapter_settings()
    cfg = dict(getattr(ctx, "config", None) or {})
    caps = {k: float(cfg[f"max_cost_{k}_usd"]) for k in MAX_COST_USD if cfg.get(f"max_cost_{k}_usd")}
    return TregContactVendor(
        s.treg_api_token.get_secret_value(),
        base_url=s.treg_base_url,
        meter=meter_for(ctx),
        clock=ctx.clock,
        max_cost_usd=caps,
    )


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("contact_vendor", "treg", _factory)
