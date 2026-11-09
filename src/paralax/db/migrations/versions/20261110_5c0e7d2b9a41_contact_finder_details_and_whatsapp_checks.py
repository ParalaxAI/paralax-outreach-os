"""contact finder: contact point details and the WhatsApp number-check ledger

Revision ID: 5c0e7d2b9a41
Revises: a3e1ade0d997
Create Date: 2026-11-10 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import paralax.db.base  # noqa: F401  (UTCDateTime)


# revision identifiers, used by Alembic.
revision: str = '5c0e7d2b9a41'
down_revision: Union[str, Sequence[str], None] = 'a3e1ade0d997'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('contact_points', schema=None) as batch_op:
        batch_op.add_column(sa.Column('details', sa.JSON(), nullable=False, server_default='{}'))

    op.create_table(
        'whatsapp_number_checks',
        sa.Column('number_hash', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('profile_name', sa.String(length=200), nullable=False),
        sa.Column('is_business', sa.Boolean(), nullable=False),
        sa.Column('sending_account_id', sa.String(length=36), nullable=True),
        sa.Column('provider', sa.String(length=32), nullable=False),
        sa.Column('error', sa.String(length=64), nullable=False),
        sa.Column('agent', sa.String(length=48), nullable=False),
        sa.Column('campaign_id', sa.String(length=36), nullable=True),
        sa.Column('checked_at', paralax.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.Column('next_allowed_at', paralax.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(['sending_account_id'], ['sending_accounts.id'], name=op.f('fk_whatsapp_number_checks_sending_account_id_sending_accounts')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_whatsapp_number_checks')),
    )
    with op.batch_alter_table('whatsapp_number_checks', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_whatsapp_number_checks_number_hash'), ['number_hash'], unique=False)
        batch_op.create_index('ix_whatsapp_number_checks_account_time', ['sending_account_id', 'checked_at'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('whatsapp_number_checks', schema=None) as batch_op:
        batch_op.drop_index('ix_whatsapp_number_checks_account_time')
        batch_op.drop_index(batch_op.f('ix_whatsapp_number_checks_number_hash'))
    op.drop_table('whatsapp_number_checks')
    with op.batch_alter_table('contact_points', schema=None) as batch_op:
        batch_op.drop_column('details')
