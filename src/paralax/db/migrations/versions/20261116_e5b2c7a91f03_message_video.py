"""personalised video on a message (owner, 16 Nov 2026)

Adds ``messages.video_template`` (the kind chosen for the company's category), ``video_enabled`` (the owner's
tick in the approval), ``video_file`` (blob key of the rendered MP4) and ``video_sha256``.

Revision ID: e5b2c7a91f03
Revises: d3a7c91e5b20
Create Date: 2026-11-16 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e5b2c7a91f03'
down_revision: Union[str, Sequence[str], None] = 'd3a7c91e5b20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('messages', schema=None) as batch_op:
        batch_op.add_column(sa.Column('video_template', sa.String(length=32), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('video_enabled', sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column('video_file', sa.String(length=160), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('video_sha256', sa.String(length=64), nullable=False, server_default=''))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('messages', schema=None) as batch_op:
        batch_op.drop_column('video_sha256')
        batch_op.drop_column('video_file')
        batch_op.drop_column('video_enabled')
        batch_op.drop_column('video_template')
