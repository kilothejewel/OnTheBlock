"""
The Discover feed (#190): a city's places as picture tiles, ranked and mixed so
one category doesn't fill the screen. No Google call (#127, #128).

Ranking, from the signals we have today:

- featured places (set by an admin, #179) first;
- how many people hearted the place in the last 14 days (#30);
- the catalogue's confidence that the place exists (#119).

The trending list (#124) and public experiences (#185) join the score when
they land. Hidden places never appear.

Paging is by an opaque cursor. A city's ranked list is kept for a few minutes,
so the pages of one scroll come from the same list: no place twice, none
skipped. A cursor from an older list carries on at the same position in the
new one.

Without a Google key the app runs on Demo data (ADR 0003), and the feed shows
the city's Demo places, labelled as Demo.
"""

import base64
import binascii
import json
import math
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.cities import City
from app.models.favourite import Favourite
from app.models.place import Place
from app.services.areas import areas_for, find_area
from app.services.demo_places import demo_places
from app.services.discover import maps_url

# Chips, in the order they're shown. A place takes the first one its Interests fit.
CATEGORIES: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    ("food", "Food", ("food",)),
    ("coffee", "Coffee", ("coffee",)),
    ("drinks", "Drinks", ("bars", "rooftop")),
    ("nightlife", "Nightlife", ("clubbing", "live_music")),
    ("outdoors", "Outdoors", ("nature", "hiking", "beach", "adventure")),
    ("culture", "Culture", ("art", "history", "museums")),
    ("markets", "Markets", ("markets", "shopping")),
    ("wine", "Wine", ("wine",)),
)
CATEGORY_KEYS = tuple(key for key, _, _ in CATEGORIES)
# Which chip wins when a place fits several: the narrower one ("a wine farm with a restaurant" is Wine).
PICK_ORDER = ("nightlife", "drinks", "wine", "markets", "coffee", "culture", "outdoors", "food")
INTERESTS_OF = {key: interests for key, _, interests in CATEGORIES}

PAGE = 24
MAX_PAGE = 60
POOL = 600  # most places ranked per city and category
FAVOURITE_DAYS = 14
LIST_TTL_SECONDS = 600
# A tile's category may repeat at most this many times in a row while another category is left.
MAX_RUN = 2


class BadCursor(ValueError):
    """A cursor this API didn't hand out."""


def category_for(interests: Sequence[str]) -> Optional[str]:
    have = set(interests or ())
    return next((key for key in PICK_ORDER if have & set(INTERESTS_OF[key])), None)


@dataclass(frozen=True)
class Ranked:
    key: Any  # a catalogue place id, or a Demo place's index
    category: str
    score: float


def mix(ranked: Sequence[Ranked]) -> List[Ranked]:
    """Best first, but no more than MAX_RUN of one category in a row while others are waiting."""
    left = list(ranked)
    out: List[Ranked] = []
    while left:
        run = out[-MAX_RUN:]
        blocked = run[0].category if len(run) == MAX_RUN and len({r.category for r in run}) == 1 else None
        pick = next((r for r in left if r.category != blocked), left[0])
        left.remove(pick)
        out.append(pick)
    return out


def _sort(rows: List[Ranked]) -> List[Ranked]:
    return sorted(rows, key=lambda r: (-r.score, str(r.key)))


def rank_catalogue(db: Session, city: City, category: Optional[str], now: Optional[datetime] = None) -> List[Ranked]:
    now = now or datetime.utcnow()
    query = db.query(Place).filter(Place.city == city.slug, Place.hidden.is_(False))
    places = query.order_by(Place.featured.desc(), Place.confidence.desc().nullslast(), Place.id).limit(POOL * 4).all()
    hearts = dict(
        db.query(Favourite.place_id, func.count(Favourite.id))
        .filter(Favourite.place_id.isnot(None), Favourite.created_at >= now - timedelta(days=FAVOURITE_DAYS))
        .group_by(Favourite.place_id)
        .all()
    )
    rows = []
    for place in places:
        found = category_for(place.interests or [])
        if found is None or (category and found != category):
            continue
        score = (2.0 if place.featured else 0.0) + math.log1p(hearts.get(place.id, 0)) + (place.confidence or 0.0)
        rows.append(Ranked(place.id, found, score))
    return mix(_sort(rows)[:POOL])


def _demo_rows(city: City) -> List[Dict[str, Any]]:
    from app.services.planner import _demo_interests  # the planner's own mapping, so Discover and Plans agree

    rows = []
    for i, place in enumerate(demo_places(city)):
        types = [t.strip() for t in place["types"].split(",")]
        area = find_area(city.slug, place["address"].split(",")[0])
        rows.append({**place, "index": i, "interests": _demo_interests(place["category"], types), "area_slug": area.slug if area else None})
    return rows


def rank_demo(city: City, category: Optional[str]) -> List[Ranked]:
    rows = []
    for place in _demo_rows(city):
        found = category_for(place["interests"])
        if found is None or (category and found != category):
            continue
        rows.append(Ranked(place["index"], found, 0.0))
    return mix(rows)  # the Demo list's own order


class _Lists:
    """Ranked lists per (city, category, demo), kept LIST_TTL_SECONDS so a scroll pages through one list."""

    def __init__(self):
        self._lock = threading.Lock()
        self._lists: Dict[Tuple[str, str, bool], Tuple[int, float, List[Ranked]]] = {}

    def get(self, key, build, version: Optional[int]) -> Tuple[int, List[Ranked]]:
        now = time.monotonic()
        with self._lock:
            held = self._lists.get(key)
            if held:
                age = now - held[1]
                # Fresh, or the list this scroll started on (which it may finish, for a while).
                if age < LIST_TTL_SECONDS or (held[0] == version and age < LIST_TTL_SECONDS * 3):
                    return held[0], held[2]
        ranked = build()
        with self._lock:
            stamp = int(time.time() * 1000)
            self._lists[key] = (stamp, now, ranked)
        return stamp, ranked

    def clear(self):
        with self._lock:
            self._lists.clear()


lists = _Lists()


def encode_cursor(version: int, offset: int) -> str:
    raw = json.dumps({"v": version, "o": offset}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: Optional[str]) -> Tuple[Optional[int], int]:
    if not cursor:
        return None, 0
    try:
        data = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        version, offset = int(data["v"]), int(data["o"])
    except (binascii.Error, ValueError, KeyError, TypeError) as exc:
        raise BadCursor("That cursor isn't one we gave out.") from exc
    if offset < 0:
        raise BadCursor("That cursor isn't one we gave out.")
    return version, offset


def _address(city: City, area_name: Optional[str]) -> str:
    return f"{area_name}, {city.name}" if area_name else city.name


def feed(db: Session, city: City, *, category: Optional[str] = None, cursor: Optional[str] = None,
         limit: int = PAGE, demo: bool = False) -> Dict[str, Any]:
    version, offset = decode_cursor(cursor)
    limit = max(1, min(limit, MAX_PAGE))
    key = (city.slug, category or "", demo)
    build = (lambda: rank_demo(city, category)) if demo else (lambda: rank_catalogue(db, city, category))
    version, ranked = lists.get(key, build, version)
    page = ranked[offset:offset + limit]
    more = offset + limit < len(ranked)
    area_names = {a.slug: a.name for a in areas_for(city.slug)}
    tiles = _demo_tiles(city, page, area_names) if demo else _catalogue_tiles(db, city, page, area_names)
    return {
        "tiles": tiles,
        "next_cursor": encode_cursor(version, offset + limit) if more else None,
        "categories": [{"key": key, "label": label} for key, label, _ in CATEGORIES],
        "demo": demo,
    }


def _catalogue_tiles(db: Session, city: City, page: Sequence[Ranked], area_names: Dict[str, str]) -> List[Dict[str, Any]]:
    ids = [r.key for r in page]
    # Hidden since the list was built: still left out.
    found = {p.id: p for p in db.query(Place).filter(Place.id.in_(ids), Place.hidden.is_(False)).all()} if ids else {}
    tiles = []
    for r in page:
        place = found.get(r.key)
        if place is None:
            continue
        tiles.append({
            "place_id": place.id, "google_place_id": place.google_place_id, "name": place.name,
            "address": _address(city, area_names.get(place.area_id or "")), "area": place.area_id,
            "category": r.category, "types": ", ".join(str(c) for c in (place.categories or [])[:3]),
            "interests": list(place.interests or []), "featured": bool(place.featured), "cover_url": None,
            "maps_url": maps_url(place.name, city, place.google_place_id), "demo": False,
        })
    return tiles


def _demo_tiles(city: City, page: Sequence[Ranked], area_names: Dict[str, str]) -> List[Dict[str, Any]]:
    rows = {row["index"]: row for row in _demo_rows(city)}
    tiles = []
    for r in page:
        place = rows[r.key]
        tiles.append({
            "place_id": None, "google_place_id": place["google_place_id"], "name": place["name"],
            "address": place["address"], "area": place["area_slug"], "category": r.category, "types": place["types"],
            "interests": place["interests"], "featured": False, "cover_url": None, "price_level": place["price_level"],
            "maps_url": maps_url(place["name"], city, None), "demo": True,
        })
    return tiles
