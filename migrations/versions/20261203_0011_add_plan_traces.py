"""add plan traces

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-03 23:30:00

One record per Plan generation or change (#105), kept 30 days.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0011'
down_revision: Union[str, Sequence[str], None] = '0010'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'plan_traces',
        sa.Column('id', sa.String(length=32), primary_key=True),
        sa.Column('chat_id', sa.String(length=36), sa.ForeignKey('chats.id', ondelete='CASCADE'), nullable=True),
        sa.Column('city', sa.String(length=40), nullable=False),
        sa.Column('kind', sa.String(length=12), nullable=False),
        sa.Column('outcome', sa.String(length=24), nullable=False),
        sa.Column('total_ms', sa.Integer(), nullable=False),
        sa.Column('data', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
    )
    op.create_index('ix_plan_traces_chat_id', 'plan_traces', ['chat_id'])
    op.create_index('ix_plan_traces_created_at', 'plan_traces', ['created_at'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_plan_traces_created_at', table_name='plan_traces')
    op.drop_index('ix_plan_traces_chat_id', table_name='plan_traces')
    op.drop_table('plan_traces')
