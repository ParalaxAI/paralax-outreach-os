"""Atomic conservative reservations; callers own the transaction and ambiguous calls remain charged."""

from decimal import Decimal

from sqlalchemy import select, update

from paralax.db.models import BudgetReservation, WorkflowBudget
from paralax.orchestrator.errors import Permanent


def money(value) -> Decimal:
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < 0:
        raise ValueError("Cost must be a finite nonnegative amount.")
    return amount.quantize(Decimal("0.000001"))


def reserve(session, *, request_key: str, scopes: list[str], ceiling, payload_hash="") -> BudgetReservation:
    prior = session.scalar(
        select(BudgetReservation)
        .where(
            BudgetReservation.request_key == request_key,
        )
        .with_for_update()
    )
    if prior:
        if payload_hash and prior.payload_hash != payload_hash:
            raise Permanent("Paid intent was already used with a different payload.")
        return prior
    amount = money(ceiling)
    if not scopes:
        raise Permanent("Paid calls require explicitly configured budget scopes.")
    # Nested transaction undoes earlier scope updates when a later cap rejects the reservation.
    with session.begin_nested():
        for scope in sorted(set(scopes)):
            changed = session.execute(
                update(WorkflowBudget)
                .where(
                    WorkflowBudget.scope == scope,
                    WorkflowBudget.committed_usd + amount <= WorkflowBudget.limit_usd,
                )
                .values(committed_usd=WorkflowBudget.committed_usd + amount)
            )
            if changed.rowcount != 1:
                raise Permanent("Paid-source budget unavailable or exhausted.")
        row = BudgetReservation(
            request_key=request_key,
            scopes=sorted(set(scopes)),
            reserved_usd=amount,
            payload_hash=payload_hash,
        )
        session.add(row)
        session.flush()
    return row


def settle(session, row: BudgetReservation, actual, *, provider_ref: str = "") -> None:
    amount = money(actual)
    if row.status == "settled":
        if row.actual_usd != amount:
            raise ValueError("A settled cost cannot be changed silently.")
        return
    if amount > row.reserved_usd:
        row.status = "needs_reconciliation"
        raise Permanent("Provider charge exceeds the approved reservation; review required.")
    refund = row.reserved_usd - amount
    for scope in row.scopes:
        session.execute(
            update(WorkflowBudget)
            .where(WorkflowBudget.scope == scope)
            .values(
                committed_usd=WorkflowBudget.committed_usd - refund,
            )
        )
    row.actual_usd, row.status, row.provider_ref = amount, "settled", provider_ref
