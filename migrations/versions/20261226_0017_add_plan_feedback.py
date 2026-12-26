"""add plan feedback

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-26 06:00:00

In-app feedback on Stops and Plans (#109).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0017'
down_revision: Union[str, Sequence[str], None] = '0016'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'plan_feedback',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('plan_version_id', sa.String(length=36), sa.ForeignKey('plan_versions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('stop_index', sa.Integer(), nullable=False),
        sa.Column('slot_id', sa.String(length=40), nullable=True),
        sa.Column('catalogue_place_id', sa.Integer(), nullable=True),
        sa.Column('google_place_id', sa.String(length=255), nullable=True),
        sa.Column('city', sa.String(length=40), nullable=False),
        sa.Column('rating', sa.String(length=4), nullable=False),
        sa.Column('reasons', sa.JSON(), nullable=False),
        sa.Column('note', sa.String(length=200), nullable=True),
        sa.Column('trace_id', sa.String(length=64), nullable=True),
        sa.Column('notified_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('user_id', 'plan_version_id', 'stop_index', name='uq_plan_feedback_one_each'),
    )
    op.create_index('ix_plan_feedback_plan_version_id', 'plan_feedback', ['plan_version_id'])
    op.create_index('ix_plan_feedback_user_id', 'plan_feedback', ['user_id'])
    op.create_index('ix_plan_feedback_catalogue_place_id', 'plan_feedback', ['catalogue_place_id'])


def downgrade() -> None:
    op.drop_index('ix_plan_feedback_catalogue_place_id', table_name='plan_feedback')
    op.drop_index('ix_plan_feedback_user_id', table_name='plan_feedback')
    op.drop_index('ix_plan_feedback_plan_version_id', table_name='plan_feedback')
    op.drop_table('plan_feedback')
