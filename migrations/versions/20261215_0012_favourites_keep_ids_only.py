"""favourites keep ids only

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-15 15:00:00

Saved places become Favorites (#30): one row per user and place, keyed on
the catalogue place with the matched Google place ID beside it, plus a
private note and a Been here flag. No Google field is stored (ADR 0002).

Every saved place is kept: its Google ID is matched to the catalogue, a Demo
place (mock_<city>_<n>) keeps its id, and a Google ID with no catalogue match
is kept flagged `unmatched`. A downgrade copies them back, named from the
catalogue where it can (else by their ID); a favourite with no Google ID has
nothing to go back to and is dropped.
"""
import re
from datetime import datetime
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0012'
down_revision: Union[str, Sequence[str], None] = '0011'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEMO_ID = re.compile(r"mock_(.+)_(\d+)")

hotspots = sa.table(
    'hotspots',
    sa.column('id', sa.Integer), sa.column('google_place_id', sa.String), sa.column('name', sa.String),
    sa.column('created_at', sa.DateTime),
)
user_hotspots = sa.table(
    'user_hotspots',
    sa.column('user_id', sa.Integer), sa.column('hotspot_id', sa.Integer), sa.column('created_at', sa.DateTime),
)
places = sa.table('places', sa.column('id', sa.Integer), sa.column('city', sa.String),
                  sa.column('name', sa.String), sa.column('google_place_id', sa.String))
favourites = sa.table(
    'favourites',
    sa.column('user_id', sa.Integer), sa.column('place_id', sa.Integer), sa.column('google_place_id', sa.String),
    sa.column('city', sa.String), sa.column('note', sa.String), sa.column('visited', sa.Boolean),
    sa.column('unmatched', sa.Boolean), sa.column('created_at', sa.DateTime),
)


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'favourites',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('place_id', sa.Integer(), sa.ForeignKey('places.id', ondelete='SET NULL'), nullable=True),
        sa.Column('google_place_id', sa.String(length=300), nullable=True),
        sa.Column('city', sa.String(length=40), nullable=True),
        sa.Column('note', sa.String(length=500), nullable=True),
        sa.Column('visited', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('unmatched', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('user_id', 'place_id', name='uq_favourites_user_place'),
        sa.UniqueConstraint('user_id', 'google_place_id', name='uq_favourites_user_google_place'),
    )
    op.create_index('ix_favourites_user_id', 'favourites', ['user_id'])

    conn = op.get_bind()
    saved = conn.execute(
        sa.select(user_hotspots.c.user_id, hotspots.c.google_place_id,
                  sa.func.coalesce(user_hotspots.c.created_at, hotspots.c.created_at))
        .select_from(user_hotspots.join(hotspots, hotspots.c.id == user_hotspots.c.hotspot_id))
        .order_by(user_hotspots.c.user_id, hotspots.c.id)
    ).all()
    google_ids = {google_id for _, google_id, _ in saved}
    catalogue = {}
    if google_ids:
        rows = conn.execute(
            sa.select(places.c.google_place_id, places.c.id, places.c.city)
            .where(places.c.google_place_id.in_(google_ids)).order_by(places.c.id.desc())
        ).all()
        catalogue = {google_id: (place_id, city) for google_id, place_id, city in rows}  # lowest id wins
    now = datetime.utcnow()
    moved = []
    for user_id, google_id, created_at in saved:
        place_id, city = catalogue.get(google_id, (None, None))
        demo = DEMO_ID.fullmatch(google_id or "")
        moved.append({
            'user_id': user_id, 'place_id': place_id, 'google_place_id': google_id,
            'city': city or (demo.group(1) if demo else None), 'note': None, 'visited': False,
            'unmatched': place_id is None and not demo, 'created_at': created_at or now,
        })
    if moved:
        op.bulk_insert(favourites, moved)

    op.drop_table('user_hotspots')
    with op.batch_alter_table('hotspots', schema=None) as batch_op:
        batch_op.drop_index('ix_hotspots_id')
        batch_op.drop_index('ix_hotspots_google_place_id')
    op.drop_table('hotspots')


def downgrade() -> None:
    """Downgrade schema."""
    op.create_table(
        'hotspots',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('google_place_id', sa.String(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('rating', sa.Float(), nullable=True),
        sa.Column('user_rating_count', sa.Integer(), nullable=True),
        sa.Column('address', sa.String(), nullable=True),
        sa.Column('latitude', sa.Float(), nullable=True),
        sa.Column('longitude', sa.Float(), nullable=True),
        sa.Column('price_level', sa.Integer(), nullable=True),
        sa.Column('types', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('hotspots', schema=None) as batch_op:
        batch_op.create_index('ix_hotspots_google_place_id', ['google_place_id'], unique=True)
        batch_op.create_index('ix_hotspots_id', ['id'], unique=False)
    op.create_table(
        'user_hotspots',
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('hotspot_id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['hotspot_id'], ['hotspots.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id', 'hotspot_id'),
    )

    conn = op.get_bind()
    rows = conn.execute(
        sa.select(favourites.c.user_id, favourites.c.google_place_id, favourites.c.created_at, places.c.name)
        .select_from(favourites.outerjoin(places, places.c.id == favourites.c.place_id))
        .where(favourites.c.google_place_id.is_not(None))
        .order_by(favourites.c.created_at)
    ).all()
    ids = {}
    for _, google_id, created_at, name in rows:
        if google_id not in ids:
            ids[google_id] = len(ids) + 1
            op.bulk_insert(hotspots, [{'id': ids[google_id], 'google_place_id': google_id,
                                       'name': name or google_id, 'created_at': created_at}])
    if ids and conn.dialect.name == 'postgresql':  # explicit ids don't move the sequence on
        conn.execute(sa.text("SELECT setval(pg_get_serial_sequence('hotspots', 'id'), :last)"), {'last': len(ids)})
    links = {(user_id, ids[google_id]): created_at for user_id, google_id, created_at, _ in rows}
    if links:
        op.bulk_insert(user_hotspots, [{'user_id': u, 'hotspot_id': h, 'created_at': c} for (u, h), c in links.items()])

    op.drop_index('ix_favourites_user_id', table_name='favourites')
    op.drop_table('favourites')
