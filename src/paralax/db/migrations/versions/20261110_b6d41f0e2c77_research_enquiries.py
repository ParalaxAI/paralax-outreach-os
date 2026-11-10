"""research enquiries: the mystery-shop number's WhatsApp enquiries (Proxy Researcher method whatsapp_enquiry)

Revision ID: b6d41f0e2c77
Revises: 8c3b8de55a78
Create Date: 2026-11-10 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import paralax.db.base  # noqa: F401  (UTCDateTime)


# revision identifiers, used by Alembic.
revision: str = 'b6d41f0e2c77'
down_revision: Union[str, Sequence[str], None] = '8c3b8de55a78'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    dt = paralax.db.base.UTCDateTime(timezone=True)
    op.create_table(
        'research_enquiries',
        sa.Column('method', sa.String(length=32), nullable=False),
        sa.Column('campaign_id', sa.String(length=36), nullable=False),
        sa.Column('campaign_company_id', sa.String(length=36), nullable=False),
        sa.Column('company_id', sa.String(length=36), nullable=False),
        sa.Column('contact_point_id', sa.String(length=36), nullable=True),
        sa.Column('sending_account_id', sa.String(length=36), nullable=False),
        sa.Column('channel', sa.String(length=16), nullable=False),
        sa.Column('target', sa.String(length=64), nullable=False),
        sa.Column('target_source_url', sa.String(length=1000), nullable=False),
        sa.Column('provider_chat_id', sa.String(length=200), nullable=False),
        sa.Column('archetype_id', sa.String(length=64), nullable=False),
        sa.Column('script_id', sa.String(length=64), nullable=False),
        sa.Column('script_version', sa.String(length=16), nullable=False),
        sa.Column('snapshot', sa.JSON(), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('stop_reason', sa.String(length=48), nullable=False),
        sa.Column('outbound_count', sa.Integer(), nullable=False),
        sa.Column('questions_asked', sa.Integer(), nullable=False),
        sa.Column('transcript', sa.JSON(), nullable=False),
        sa.Column('pending', sa.JSON(), nullable=False),
        sa.Column('sent_at', dt, nullable=True),
        sa.Column('last_inbound_at', dt, nullable=True),
        sa.Column('disclosed_at', dt, nullable=True),
        sa.Column('window_ends_at', dt, nullable=True),
        sa.Column('closed_at', dt, nullable=True),
        sa.Column('finding_ids', sa.JSON(), nullable=False),
        sa.Column('extra', sa.JSON(), nullable=False),
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('created_at', dt, nullable=False),
        sa.Column('updated_at', dt, nullable=False),
        sa.ForeignKeyConstraint(
            ['campaign_id'], ['campaigns.id'], name=op.f('fk_research_enquiries_campaign_id_campaigns')
        ),
        sa.ForeignKeyConstraint(
            ['campaign_company_id'],
            ['campaign_companies.id'],
            name=op.f('fk_research_enquiries_campaign_company_id_campaign_companies'),
        ),
        sa.ForeignKeyConstraint(
            ['company_id'], ['companies.id'], name=op.f('fk_research_enquiries_company_id_companies')
        ),
        sa.ForeignKeyConstraint(
            ['contact_point_id'],
            ['contact_points.id'],
            name=op.f('fk_research_enquiries_contact_point_id_contact_points'),
        ),
        sa.ForeignKeyConstraint(
            ['sending_account_id'],
            ['sending_accounts.id'],
            name=op.f('fk_research_enquiries_sending_account_id_sending_accounts'),
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_research_enquiries')),
    )
    with op.batch_alter_table('research_enquiries', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_research_enquiries_provider_chat_id'), ['provider_chat_id'], unique=False
        )
        batch_op.create_index(
            'ix_research_enquiries_account_sent', ['sending_account_id', 'sent_at'], unique=False
        )
        batch_op.create_index('ix_research_enquiries_company', ['company_id', 'sent_at'], unique=False)
        batch_op.create_index('ix_research_enquiries_target', ['target'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('research_enquiries', schema=None) as batch_op:
        batch_op.drop_index('ix_research_enquiries_target')
        batch_op.drop_index('ix_research_enquiries_company')
        batch_op.drop_index('ix_research_enquiries_account_sent')
        batch_op.drop_index(batch_op.f('ix_research_enquiries_provider_chat_id'))
    op.drop_table('research_enquiries')
