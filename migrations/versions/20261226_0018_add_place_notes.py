"""add place notes and question status

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-26 09:00:00

Admin: unanswered questions and feedback (#182).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0018'
down_revision: Union[str, Sequence[str], None] = '0017'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('unanswered_questions') as batch:
        batch.add_column(sa.Column('status', sa.String(length=10), nullable=False, server_default='open'))
        batch.add_column(sa.Column('resolved_at', sa.DateTime(), nullable=True))
    op.create_index('ix_unanswered_questions_status', 'unanswered_questions', ['status'])
    op.create_table(
        'place_notes',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('place_id', sa.Integer(), sa.ForeignKey('places.id', ondelete='CASCADE'), nullable=False),
        sa.Column('text', sa.String(length=500), nullable=False),
        sa.Column('author_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('question_id', sa.Integer(), sa.ForeignKey('unanswered_questions.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
    )
    op.create_index('ix_place_notes_place_id', 'place_notes', ['place_id'])


def downgrade() -> None:
    op.drop_index('ix_place_notes_place_id', table_name='place_notes')
    op.drop_table('place_notes')
    op.drop_index('ix_unanswered_questions_status', table_name='unanswered_questions')
    with op.batch_alter_table('unanswered_questions') as batch:
        batch.drop_column('resolved_at')
        batch.drop_column('status')
