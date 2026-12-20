"""Explee data API only. Endpoint allowlist deliberately excludes all outreach APIs."""

import hashlib
import json
from decimal import Decimal

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.adapters.impl._common import NULL_METER, AdapterNotConfigured
from paralax.orchestrator.errors import Permanent, Retryable

PATHS = frozenset({"/search/companies", "/enrich/email", "/enrich/phone", "/search/people"})


class ExpleeData:
    def __init__(self, key, *, transport=None, meter=NULL_METER, budget_scopes=None):
        if not key:
            raise AdapterNotConfigured("EXPLEE_API_KEY must be configured.")
        if meter.session is None and transport is None:
            raise AdapterNotConfigured("Live Explee data calls require a metered database context.")
        self.meter = meter
        self.budget_scopes = budget_scopes
        self.client = httpx.Client(
            base_url="https://api.explee.com/public/api/v1",
            timeout=90,
            transport=transport,
            headers={"X-API-Key": key},
        )

    def call(self, path, payload, *, capability, ceiling, intent_key=None):
        if path not in PATHS:
            raise Permanent("Unsupported Explee data operation.")
        reservation_id = None
        if self.meter.session is not None:
            from paralax.services.workflow_budget import reserve

            engine = self.meter.session.get_bind()
            if engine.dialect.name != "postgresql":
                raise AdapterNotConfigured("Paid Explee calls require Postgres durable reservations.")
            fingerprint = hashlib.sha256(json.dumps([path, payload], sort_keys=True).encode()).hexdigest()
            key = intent_key or f"explee:{self.meter.campaign_id}:{fingerprint}"
            # Commit intent BEFORE the external side effect. A job rollback must not erase paid intent.
            with Session(engine) as ledger:
                from paralax.alerts.service import find_open_alert

                if find_open_alert(ledger, "explee:credits_exhausted"):
                    raise AdapterNotConfigured("Explee is paused pending credit reconciliation.")
                reservation = reserve(
                    ledger, request_key=key, scopes=list(self.budget_scopes or []), ceiling=ceiling
                )
                if reservation.status != "reserved":
                    raise Permanent("Explee lookup already attempted; reconcile before repeating.")
                reservation.status = "in_flight"
                reservation_id = reservation.id
                ledger.commit()

        def request():
            try:
                response = self.client.post(path, json=payload)
            except httpx.TransportError as exc:
                # A paid POST may have completed: never transparently retry an ambiguous submission.
                raise Permanent("Explee result unknown; reconcile the call before another lookup.") from exc
            if response.status_code == 402:
                if self.meter.session is not None:
                    from paralax.alerts.service import raise_alert
                    from paralax.core.clock import SystemClock

                    with Session(self.meter.session.get_bind()) as ledger:
                        raise_alert(
                            ledger,
                            severity="warning",
                            kind="explee_credits_exhausted",
                            dedupe_key="explee:credits_exhausted",
                            subject="Explee data source paused: no credits",
                            message="Reconcile intent and restore credits before resolving this alert.",
                            clock=self.meter.clock or SystemClock(),
                        )
                        ledger.commit()
                raise Permanent("Explee out of credits; this source is paused.")
            if response.status_code in (401, 403):
                raise Permanent("Explee credentials or access refused.")
            if response.status_code == 429:
                raise Retryable("Explee rate/quota limit; defer and review quota before retrying.")
            if response.status_code >= 500:
                raise Permanent("Explee server result uncertain; reconcile before retrying paid work.")
            if response.status_code >= 400:
                raise Permanent("Explee rejected the data request.")
            try:
                data = response.json()
            except ValueError as exc:
                raise Permanent("Invalid Explee response; reconcile charge before retrying.") from exc
            if not isinstance(data, dict):
                raise Permanent("Unexpected Explee response shape.")
            return data

        data = self.meter.call(
            capability,
            "explee",
            request,
            cost_usd=float(ceiling),
            units=1,
            cost_of=lambda data: float(credits(data) * Decimal("0.01")),
        )
        if reservation_id is not None:
            from paralax.db.models import BudgetReservation
            from paralax.services.workflow_budget import settle

            with Session(self.meter.session.get_bind()) as ledger:
                reservation = ledger.scalar(
                    select(BudgetReservation).where(BudgetReservation.id == reservation_id).with_for_update()
                )
                try:
                    settle(ledger, reservation, credits(data) * Decimal("0.01"))
                finally:
                    # Preserve reconciliation status even when a provider exceeds its estimate.
                    ledger.commit()
        return data

    def close(self):
        self.client.close()


def credits(data) -> Decimal:
    meta = data.get("meta") or {}
    if "credits_charged" not in meta:
        raise Permanent("Explee charge metadata missing; reconciliation required.")
    value = Decimal(str(meta["credits_charged"]))
    if not value.is_finite() or value < 0:
        raise Permanent("Invalid Explee charge metadata.")
    return value
