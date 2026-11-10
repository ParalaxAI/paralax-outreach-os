"""research planner (owner decision M1): the brief's "How should we research?" field and research plans

Adds ``briefs.research_guidance`` (optional owner instructions for the Research Planner; empty for every
existing brief, so existing brief hashes do not change) and the ``research_plans`` table (one row per plan
version; the ``research_plan`` approval hashes its JSON).

Revision ID: d3a7c91e5b20
Revises: b6d41f0e2c77
Create Date: 2026-11-10 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import paralax.db.base  # noqa: F401  (UTCDateTime)


# revision identifiers, used by Alembic.
revision: str = 'd3a7c91e5b20'
down_revision: Union[str, Sequence[str], None] = 'b6d41f0e2c77'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('briefs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('research_guidance', sa.Text(), nullable=False, server_default=''))

    op.create_table(
        'research_plans',
        sa.Column('campaign_id', sa.String(length=36), nullable=False),
        sa.Column('brief_id', sa.String(length=36), nullable=True),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=24), nullable=False),
        sa.Column('planned_by', sa.String(length=24), nullable=False),
        sa.Column('plan', sa.JSON(), nullable=False),
        sa.Column('methods', sa.JSON(), nullable=False),
        sa.Column('content_hash', sa.String(length=64), nullable=False),
        sa.Column('instructions', sa.Text(), nullable=False),
        sa.Column('approval_id', sa.String(length=36), nullable=True),
        sa.Column('basis', sa.String(length=200), nullable=False),
        sa.Column('job_id', sa.String(length=36), nullable=True),
        sa.Column('decided_at', paralax.db.base.UTCDateTime(timezone=True), nullable=True),
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('created_at', paralax.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.Column('updated_at', paralax.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ['campaign_id'], ['campaigns.id'], name=op.f('fk_research_plans_campaign_id_campaigns')
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_research_plans')),
        sa.UniqueConstraint('campaign_id', 'version', name='uq_research_plans_campaign_version'),
    )
    with op.batch_alter_table('research_plans', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_research_plans_campaign_id'), ['campaign_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('research_plans', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_research_plans_campaign_id'))
    op.drop_table('research_plans')
    with op.batch_alter_table('briefs', schema=None) as batch_op:
        batch_op.drop_column('research_guidance')
