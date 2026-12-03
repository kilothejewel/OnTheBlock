"""add unanswered questions

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-03 23:00:00

Questions the chat couldn't fully answer (#170), for the admin portal.
The question is stored after redaction (no emails or phone numbers).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0010'
down_revision: Union[str, Sequence[str], None] = '0009'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'unanswered_questions',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('chat_id', sa.String(length=36), sa.ForeignKey('chats.id', ondelete='CASCADE'), nullable=False),
        sa.Column('place_id', sa.Integer(), nullable=True),
        sa.Column('place_name', sa.String(length=300), nullable=True),
        sa.Column('question', sa.String(length=300), nullable=False),
        sa.Column('reason', sa.String(length=40), nullable=False),
        sa.Column('level', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
    )
    op.create_index('ix_unanswered_questions_chat_id', 'unanswered_questions', ['chat_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_unanswered_questions_chat_id', table_name='unanswered_questions')
    op.drop_table('unanswered_questions')
