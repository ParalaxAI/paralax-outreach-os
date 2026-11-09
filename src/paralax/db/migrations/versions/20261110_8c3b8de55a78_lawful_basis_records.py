"""PDPL lawful-basis record per lead (UAE compliance pack, Day 5)

Creates ``lawful_basis_records`` and backfills one record for every existing lead (legitimate interest B2B,
the standard purpose, data categories and the source + collection date of each of the person's contact
points), so leads created before this migration are not blocked by the new Gate 8 check. Erased people get a
record marked erased, without sources.

Revision ID: 8c3b8de55a78
Revises: 5c0e7d2b9a41
Create Date: 2026-11-10 18:00:00.000000

"""
import uuid
from datetime import UTC, datetime
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import paralax.db.base  # noqa: F401  (UTCDateTime)


# revision identifiers, used by Alembic.
revision: str = '8c3b8de55a78'
down_revision: Union[str, Sequence[str], None] = '5c0e7d2b9a41'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PURPOSE = (
    "Business-to-business outreach: one-to-one messages to the company's people or published business "
    "contact points about a short, evidence-based report on the company, and follow-up of their replies."
)


def upgrade() -> None:
    """Upgrade schema."""
    table = op.create_table(
        'lawful_basis_records',
        sa.Column('lead_id', sa.String(length=36), nullable=False),
        sa.Column('person_id', sa.String(length=36), nullable=False),
        sa.Column('campaign_id', sa.String(length=36), nullable=True),
        sa.Column('lawful_basis', sa.String(length=48), nullable=False),
        sa.Column('purpose', sa.Text(), nullable=False),
        sa.Column('data_categories', sa.JSON(), nullable=False),
        sa.Column('contact_sources', sa.JSON(), nullable=False),
        sa.Column('last_contact_at', paralax.db.base.UTCDateTime(timezone=True), nullable=True),
        sa.Column('retention_until', paralax.db.base.UTCDateTime(timezone=True), nullable=True),
        sa.Column('erased_at', paralax.db.base.UTCDateTime(timezone=True), nullable=True),
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('created_at', paralax.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.Column('updated_at', paralax.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['lead_id'], ['leads.id'], name=op.f('fk_lawful_basis_records_lead_id_leads')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_lawful_basis_records')),
        sa.UniqueConstraint('lead_id', name=op.f('uq_lawful_basis_records_lead_id')),
    )
    with op.batch_alter_table('lawful_basis_records', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_lawful_basis_records_person_id'), ['person_id'], unique=False)

    # backfill: one record per existing lead
    bind = op.get_bind()
    now = datetime.now(UTC)
    leads = bind.execute(
        sa.text(
            "SELECT l.id, l.person_id, l.campaign_id, p.erased_at, p.full_name, p.title, p.profile_url, "
            "p.is_company_contact FROM leads l LEFT JOIN people p ON p.id = l.person_id"
        )
    ).fetchall()
    rows = []
    for lead_id, person_id, campaign_id, erased_at, full_name, title, profile_url, is_company in leads:
        cps = bind.execute(
            sa.text(
                "SELECT id, channel, source, collected_at, erased_at FROM contact_points "
                "WHERE person_id = :pid"
            ),
            {"pid": person_id},
        ).fetchall()
        channels = sorted({c[1] for c in cps})
        cats = []
        if not is_company and (full_name or title):
            cats.append("name and job title")
        cats.append("business contact details" + (f" ({', '.join(channels)})" if channels else ""))
        if profile_url:
            cats.append("professional profile link")
        cats += ["public information about the company", "messages exchanged with us"]
        sources = [
            {
                "contact_point_id": c[0],
                "channel": c[1],
                "source": "[erased]" if (erased_at or c[4]) else ((c[2] or "")[:500] or "(not recorded)"),
                "collected_at": str(c[3]) if c[3] is not None else None,
            }
            for c in cps
        ]
        rows.append(
            {
                "id": str(uuid.uuid4()),
                "lead_id": lead_id,
                "person_id": person_id or "",
                "campaign_id": campaign_id,
                "lawful_basis": "legitimate_interest_b2b",
                "purpose": PURPOSE,
                "data_categories": cats,
                "contact_sources": sources,
                "last_contact_at": None,
                "retention_until": None,
                "erased_at": now if erased_at else None,
                "created_at": now,
                "updated_at": now,
            }
        )
    if rows:
        op.bulk_insert(table, rows)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('lawful_basis_records', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_lawful_basis_records_person_id'))
    op.drop_table('lawful_basis_records')
