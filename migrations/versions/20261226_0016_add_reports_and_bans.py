"""add reports and bans

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-26 02:00:00

Reports and the moderation queue (#181): a reports table (one per person
per item) and users.banned_at, ban_reason and warnings.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0016'
down_revision: Union[str, Sequence[str], None] = '0015'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('users') as batch:
        batch.add_column(sa.Column('banned_at', sa.DateTime(), nullable=True))
        batch.add_column(sa.Column('ban_reason', sa.String(length=300), nullable=True))
        batch.add_column(sa.Column('warnings', sa.Integer(), nullable=False, server_default='0'))
    op.create_table(
        'reports',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('target_type', sa.String(length=20), nullable=False),
        sa.Column('target_id', sa.String(length=64), nullable=False),
        sa.Column('reporter_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('reason', sa.String(length=20), nullable=False),
        sa.Column('details', sa.String(length=500), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='open'),
        sa.Column('moderator_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('resolution', sa.String(length=20), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('resolved_at', sa.DateTime(), nullable=True),
        sa.UniqueConstraint('reporter_id', 'target_type', 'target_id', name='uq_reports_reporter_target'),
    )
    op.create_index('ix_reports_reporter_id', 'reports', ['reporter_id'])
    op.create_index('ix_reports_target_status', 'reports', ['target_type', 'target_id', 'status'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_reports_target_status', table_name='reports')
    op.drop_index('ix_reports_reporter_id', table_name='reports')
    op.drop_table('reports')
    with op.batch_alter_table('users') as batch:
        batch.drop_column('warnings')
        batch.drop_column('ban_reason')
        batch.drop_column('banned_at')
