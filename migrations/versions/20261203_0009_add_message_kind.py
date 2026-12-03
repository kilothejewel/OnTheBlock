"""add message kind and meta

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-03 22:00:00

Answers about places (#169) are stored as chat messages with kind "answer"
and, in meta, the evidence ids and source labels they rest on. Never any
live Google field (ADR 0002).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0009'
down_revision: Union[str, Sequence[str], None] = '0008'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('chat_messages') as batch:
        batch.add_column(sa.Column('kind', sa.String(length=12), nullable=False, server_default='text'))
        batch.add_column(sa.Column('meta', sa.JSON(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('chat_messages') as batch:
        batch.drop_column('meta')
        batch.drop_column('kind')
