"""Documented filter parsing and async email enrichment; never Explee outreach delegation."""

import hashlib
import json
from decimal import Decimal
from importlib.resources import files

import httpx
from jsonschema import Draft202012Validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.adapters.impl._common import adapter_settings, meter_for
from paralax.adapters.impl.explee_data import ExpleeData, credits
from paralax.adapters.registry import register_impl
from paralax.core.clock import SystemClock
from paralax.db.models import BudgetReservation
from paralax.orchestrator.errors import Permanent, Retryable


def validate_filters(value):
    schema = json.loads(files("paralax.adapters").joinpath("schemas/explee_filters.json").read_text())
    errors = list(Draft202012Validator(schema).iter_errors(value))
    if errors:
        raise ValueError("Invalid structured filters: " + str(errors[0].json_path))
    if not any(value.values()):
        raise ValueError("Provide at least one targeting filter.")
    if value["people_filters"].get("criteria") or value["company_filters"].get("criteria"):
        raise ValueError("Additional paid AI criteria are not enabled in this connector.")
    return value


class ExpleeWorkflow(ExpleeData):
    name = "explee"

    def _request(self, method, path, payload=None):
        allowed = (method == "POST" and path in ("/search/nl-to-filters", "/enrich/email/batch")) or (
            method == "GET" and path.startswith("/enrich/email/batch/")
        )
        if not allowed:
            raise Permanent("Only documented data workflow endpoints are allowed.")
        try:
            response = self.client.request(method, path, json=payload)
        except httpx.TransportError as exc:
            raise Retryable("Explee read unavailable.") from exc
        if response.status_code in (429, 500, 502, 503, 504):
            raise Retryable("Explee read temporarily unavailable.")
        if response.status_code >= 400:
            raise Permanent("Explee operation refused; check configuration, quota and credits.")
        try:
            value = response.json()
        except ValueError as exc:
            raise Permanent("Invalid Explee response.") from exc
        if not isinstance(value, dict):
            raise Permanent("Invalid Explee response shape.")
        return value

    def parse_filters(self, query):
        value = self.meter.call(
            "search_parser",
            "explee",
            lambda: self._request("POST", "/search/nl-to-filters", {"query": query}),
            cost_usd=0,
            units=1,
        )
        if value.get("success") is not True:
            raise Permanent("Explee could not interpret this query.")
        return validate_filters(
            {
                "company_filters": value.get("companies_filters") or {},
                "people_filters": value.get("people_filters") or {},
            }
        )

    def search_people(self, filters, *, page, limit, intent_key):
        validate_filters(filters)
        return self.call(
            "/search/people",
            {**filters, "page": page, "page_size": limit},
            capability="people_enrichment",
            ceiling=limit * 0.01,
            intent_key=intent_key,
        )

    def submit_batch(self, contacts, *, preset, intent_key):
        if preset not in ("basic", "premium") or not 1 <= len(contacts) <= 100:
            raise ValueError("A batch has 1–100 contacts and a basic or premium preset.")
        payload = {"contacts": contacts, "preset": preset}
        ceiling = Decimal(len(contacts)) * (Decimal("0.05") if preset == "premium" else Decimal("0.015"))
        if self.meter.session is None:
            value = self._request("POST", "/enrich/email/batch", payload)
            return str(value["task_id"])
        from paralax.services.workflow_budget import reserve

        engine = self.meter.session.get_bind()
        if engine.dialect.name != "postgresql":
            raise Permanent("Paid async submissions require Postgres.")
        with Session(engine) as ledger:
            row = reserve(
                ledger,
                request_key=intent_key,
                scopes=self.budget_scopes,
                ceiling=ceiling,
                payload_hash=hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest(),
            )
            if row.provider_ref:
                return row.provider_ref
            if row.status != "reserved":
                raise Permanent("Paid submission outcome unknown; reconcile before another submission.")
            row.status = "in_flight"
            ledger.commit()
        try:
            value = self._request("POST", "/enrich/email/batch", payload)
            task_id = str(value["task_id"])
            if not task_id or len(task_id) > 150:
                raise ValueError("Invalid task reference")
        except Exception as exc:
            raise Permanent("Paid submission uncertain; do not resubmit without reconciliation.") from exc
        with Session(engine) as ledger:
            row = ledger.scalar(
                select(BudgetReservation).where(BudgetReservation.request_key == intent_key).with_for_update()
            )
            row.provider_ref = task_id
            ledger.commit()
        return task_id

    def poll_batch(self, task_id, *, intent_key):
        if not task_id or len(task_id) > 150 or not all(c.isalnum() or c in "-_" for c in task_id):
            raise Permanent("Invalid provider task reference.")
        value = self._request("GET", "/enrich/email/batch/" + task_id)
        status = (value.get("meta") or {}).get("status")
        if status not in ("pending", "completed", "failed"):
            raise Permanent("Unknown provider task status.")
        if status == "completed" and self.meter.session is not None:
            from paralax.services.workflow_budget import settle

            with Session(self.meter.session.get_bind()) as ledger:
                row = ledger.scalar(
                    select(BudgetReservation)
                    .where(BudgetReservation.request_key == intent_key)
                    .with_for_update()
                )
                if row is None or row.provider_ref != task_id:
                    raise Permanent("Missing durable intent for this provider task.")
                try:
                    settle(ledger, row, credits(value) * Decimal("0.01"))
                finally:
                    ledger.commit()
        return value


def factory(ctx):
    from paralax.adapters.impl._common import AdapterNotConfigured

    scopes = list(ctx.config.get("budget_scopes") or [])
    if ctx.capability == "people_enrichment":
        clock = ctx.clock or SystemClock()
        required = {f"campaign:{ctx.campaign_id}", f"explee:{clock.now():%Y-%m}"}
        if (
            ctx.session is None
            or ctx.session.get_bind().dialect.name != "postgresql"
            or not required <= set(scopes)
        ):
            raise AdapterNotConfigured("Configure Postgres and campaign/month budgets for people enrichment.")
    return ExpleeWorkflow(
        adapter_settings().explee_api_key.get_secret_value(), meter=meter_for(ctx), budget_scopes=scopes
    )


register_impl("search_parser", "explee", factory)
register_impl("people_enrichment", "explee", factory)
