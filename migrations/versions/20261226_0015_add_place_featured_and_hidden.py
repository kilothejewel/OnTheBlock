"""add place featured and hidden

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-26 10:00:00

The Discover feed (#190): places.featured puts a place near the top of its
city's feed on a tall tile; places.hidden keeps it out of the feed. Both
default to false; the admin places editor (#179) sets them.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0015'
down_revision: Union[str, Sequence[str], None] = '0014'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('places') as batch:
        batch.add_column(sa.Column('featured', sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column('hidden', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('places') as batch:
        batch.drop_column('hidden')
        batch.drop_column('featured')
