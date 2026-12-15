"""
Favorites (#30): places a user hearted, keyed on our catalogue place with the
matched Google place ID beside it. Only IDs and our own fields are stored
(ADR 0002); what a Favorite shows comes from the catalogue, or the Demo data.
"""

import re
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.cities import CITIES
from app.models.favourite import Favourite
from app.models.place import Place
from app.models.user import User
from app.services.areas import areas_for
from app.services.costs import BAND_SLOTS, estimate_stop
from app.services.demo_places import demo_places
from app.services.discover import maps_url
from app.services.interests import INTERESTS

DEMO_ID = re.compile(r"mock_(.+)_(\d+)")


class FavouriteError(LookupError):
    pass


def find(db: Session, user: User, key: str) -> Optional[Favourite]:
    """A user's Favorite by catalogue place id (digits) or Google/Demo place ID."""
    rows = db.query(Favourite).filter(Favourite.user_id == user.id)
    if key.isdigit():
        return rows.filter(Favourite.place_id == int(key)).first()
    return rows.filter(Favourite.google_place_id == key).first()


def add(db: Session, user: User, place_id: Optional[int], google_place_id: Optional[str]) -> Favourite:
    """Heart a place; hearting it again returns the same Favorite."""
    place = None
    if place_id is not None:
        place = db.get(Place, place_id)
        if place is None:
            raise FavouriteError("That place isn't in our catalogue.")
    elif google_place_id:
        place = db.query(Place).filter(Place.google_place_id == google_place_id).order_by(Place.id).first()
    google_id = place.google_place_id if place is not None else google_place_id
    demo = DEMO_ID.fullmatch(google_id or "")
    if place is None and demo and _demo_place(google_id) is None:
        raise FavouriteError("That Demo place doesn't exist.")

    existing = (find(db, user, str(place.id)) if place is not None else None) or (
        find(db, user, google_id) if google_id else None
    )
    if existing:
        return existing
    favourite = Favourite(
        user_id=user.id,
        place_id=place.id if place is not None else None,
        google_place_id=google_id,
        city=place.city if place is not None else (demo.group(1) if demo else None),
        unmatched=place is None and not demo,
    )
    db.add(favourite)
    db.commit()
    db.refresh(favourite)
    return favourite


def update(db: Session, favourite: Favourite, note: Optional[str] = None, visited: Optional[bool] = None, *, fields: set) -> Favourite:
    if "note" in fields:
        favourite.note = (note or "").strip() or None
    if "visited" in fields and visited is not None:
        favourite.visited = visited
    db.commit()
    db.refresh(favourite)
    return favourite


def remove(db: Session, favourite: Favourite) -> None:
    db.delete(favourite)
    db.commit()


def views(db: Session, favourites: List[Favourite]) -> List[Dict[str, Any]]:
    """Favorites with their catalogue (or Demo) details, newest first."""
    ids = [f.place_id for f in favourites if f.place_id is not None]
    places = {p.id: p for p in db.query(Place).filter(Place.id.in_(ids)).all()} if ids else {}
    area_names: Dict[str, Dict[str, str]] = {}

    def area_name(city: str, slug: Optional[str]) -> Optional[str]:
        if city not in area_names:
            area_names[city] = {a.slug: a.name for a in areas_for(city)} if city in CITIES else {}
        return area_names[city].get(slug or "")

    out = []
    for fav in sorted(favourites, key=lambda f: f.created_at, reverse=True):
        view: Dict[str, Any] = {
            "id": fav.id, "place_id": fav.place_id, "google_place_id": fav.google_place_id, "city": fav.city,
            "note": fav.note, "visited": fav.visited, "unmatched": fav.unmatched, "created_at": fav.created_at,
        }
        place = places.get(fav.place_id)
        demo = _demo_place(fav.google_place_id) if place is None else None
        city = CITIES.get(fav.city or "")
        if place is not None and city is not None:
            name = area_name(city.slug, place.area_id)
            view.update(
                name=place.name, area=place.area_id, address=f"{name}, {city.name}" if name else city.name,
                types=", ".join(str(c) for c in (place.categories or [])[:3]), interests=list(place.interests or []),
                maps_url=maps_url(place.name, city, place.google_place_id),
            )
            cost = estimate_stop({"google_place_id": place.google_place_id, "name": place.name, "area": place.area_id,
                                  "categories": place.categories or []},
                                 _slot_for(place.interests or []), city)
            if cost.known:
                view.update(price_min=cost.min, price_max=cost.max, currency=city.currency)
        elif demo is not None and city is not None:
            view.update(
                name=demo["name"], address=demo["address"], types=demo["types"], price_level=demo["price_level"],
                maps_url=maps_url(demo["name"], city, None), demo=True,
            )
        out.append(view)
    return out


def _slot_for(interests: List[str]) -> str:
    """The Slot kind a place would most likely fill, for its cost band: coffee, a meal, or an activity."""
    if "coffee" in interests:
        return "coffee"
    for key in interests:
        for kind in getattr(INTERESTS.get(key), "slot_kinds", []):
            if kind in BAND_SLOTS:
                return kind
    return "activity"


def _demo_place(place_id: Optional[str]) -> Optional[Dict[str, Any]]:
    match = DEMO_ID.fullmatch(place_id or "")
    city = CITIES.get(match.group(1)) if match else None
    if city is None:
        return None
    return next((p for p in demo_places(city) if p["google_place_id"] == place_id), None)
