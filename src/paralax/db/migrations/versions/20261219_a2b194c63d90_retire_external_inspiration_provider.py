"""Retire the external inspiration provider without losing receipts or accounting.

Revision ID: a2b194c63d90
Revises: 866499888e70
"""

from alembic import op
import sqlalchemy as sa

revision = "a2b194c63d90"
down_revision = "866499888e70"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    bindings = sa.table("adapter_bindings", sa.column("implementation", sa.String()),
                        sa.column("active", sa.Boolean()))
    connection.execute(bindings.update().where(bindings.c.implementation == "explee").values(active=False))
    operations = sa.table(
        "workflow_operations", sa.column("id", sa.String()), sa.column("kind", sa.String()),
        sa.column("status", sa.String()), sa.column("result", sa.JSON()),
        sa.column("revision", sa.Integer()), sa.column("error", sa.String()),
    )
    rows = connection.execute(sa.select(operations).where(
        operations.c.kind == "enrich",
        operations.c.status.not_in(["completed", "approved", "cancelled"]),
    )).mappings().all()
    for row in rows:
        result = row["result"] or {}
        # Never convert an old external receipt into a new local task or assume its charge is zero.
        status = "reconciliation" if result.get("pending") else "cancelled"
        connection.execute(operations.update().where(operations.c.id == row["id"]).values(
            status=status, revision=row["revision"] + 1,
            error="External lookup retired. Saved receipts and unresolved charges require manual review.",
        ))


def downgrade():
    # Disabling a retired provider is a user decision, not something rollback may silently reverse.
    pass
