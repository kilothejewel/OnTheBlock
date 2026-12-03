"""add chat state

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-03 13:30:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0008'
down_revision: Union[str, Sequence[str], None] = '0007'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('chats') as batch:
        batch.add_column(sa.Column('state', sa.String(length=12), nullable=False, server_default='collecting'))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('chats') as batch:
        batch.drop_column('state')
