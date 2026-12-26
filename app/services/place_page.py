"""
A place's own page (#186): GET /places/{key}, with an optional live check on tap.

The page itself is our own data only: the catalogue's name, Area and
categories, the Discover category, and our per-person estimate from the cost
model (#175). No Google call, so anyone can open a place's link.

Hours and rating come from the live check (#93), and only when the person taps
for them: one Google call, through the quota guard, never stored (ADR 0002).

`key` is the catalogue id, or a Demo place's `mock_<city>_<n>` id when the app
runs without a Google key (ADR 0003). Hidden places are not found.
"""

import re
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.core.cities import CITIES, City
from app.models.place import Place
from app.services.areas import areas_for
from app.services.costs import estimate_stop
from app.services.demo_places import demo_places
from app.services.discover import maps_url
from app.services.favourites import _slot_for
from app.services.feed import category_for
from app.services.retrieval import LiveChecks, LiveDetails, PlaceCandidate

DEMO_KEY = re.compile(r"mock_([a-z0-9-]+)_(\d+)")


class PlaceNotFound(LookupError):
    pass


def area_name(city_slug: str, slug: str) -> Optional[str]:
    return next((a.name for a in areas_for(city_slug) if a.slug == slug), None)


def _price(city: City, google_place_id: Optional[str], name: str, area: Optional[str], categories, interests) -> Dict[str, Any]:
    cost = estimate_stop({"google_place_id": google_place_id, "name": name, "area": area, "categories": list(categories or [])},
                         _slot_for(list(interests or [])), city)
    if not cost.known:
        return {"price_min": None, "price_max": None, "price_basis": None}
    return {"price_min": cost.min, "price_max": cost.max, "price_basis": cost.basis}


def _catalogue(db: Session, place_id: int) -> Place:
    place = db.get(Place, place_id)
    if place is None or place.hidden or place.city not in CITIES:
        raise PlaceNotFound()
    return place


def _demo(key: str) -> tuple:
    match = DEMO_KEY.fullmatch(key)
    city = CITIES.get(match.group(1)) if match else None
    place = next((p for p in demo_places(city) if p["google_place_id"] == key), None) if city else None
    if place is None:
        raise PlaceNotFound()
    return city, place


def page(db: Session, key: str) -> Dict[str, Any]:
    if key.isdigit():
        return _catalogue_page(_catalogue(db, int(key)))
    if key.startswith("mock_"):
        return _demo_page(*_demo(key))
    raise PlaceNotFound()


def _catalogue_page(place: Place) -> Dict[str, Any]:
    city = CITIES[place.city]
    area = area_name(city.slug, place.area_id) if place.area_id else None
    interests = list(place.interests or [])
    return {
        "key": str(place.id), "place_id": place.id, "google_place_id": place.google_place_id, "name": place.name,
        "city": city.slug, "city_name": city.name, "area": place.area_id, "area_name": area,
        "address": f"{area}, {city.name}" if area else city.name, "category": category_for(interests),
        "types": [str(c) for c in (place.categories or [])][:4], "interests": interests,
        **_price(city, place.google_place_id, place.name, place.area_id, place.categories, interests),
        "currency": city.currency, "why_go": None, "why_go_credit": None, "cover_url": None, "website": place.website,
        "maps_url": maps_url(place.name, city, place.google_place_id), "featured": bool(place.featured), "demo": False,
    }


def _demo_page(city: City, place: Dict[str, Any]) -> Dict[str, Any]:
    from app.services.planner import _demo_interests  # the planner's own mapping, so the page and Plans agree

    types = [t.strip() for t in place["types"].split(",")]
    interests = _demo_interests(place["category"], types)
    area = place["address"].split(",")[0]
    return {
        "key": place["google_place_id"], "place_id": None, "google_place_id": place["google_place_id"], "name": place["name"],
        "city": city.slug, "city_name": city.name, "area": None, "area_name": area, "address": place["address"],
        "category": category_for(interests), "types": types, "interests": interests,
        **_price(city, None, place["name"], None, types, interests),
        "currency": city.currency, "why_go": None, "why_go_credit": None, "cover_url": None, "website": None,
        "maps_url": maps_url(place["name"], city, None), "featured": False, "demo": True,
    }


async def live(db: Session, key: str, pool: str) -> Dict[str, Any]:
    """One live check for a catalogue place with a Google match; Demo places are never checked."""
    if not key.isdigit():
        _demo(key)  # 404 for a key that isn't a place at all
        return {"confirmed": False, "reason": "no_key"}
    place = _catalogue(db, int(key))
    if not place.google_place_id:
        return {"confirmed": False, "reason": "not_matched"}
    found: LiveDetails = await LiveChecks(db, pool=pool, limit=1).check(PlaceCandidate.of(place))
    if not found.confirmed:
        return {"confirmed": False, "reason": found.reason}
    hours = found.opening_hours or {}
    return {
        "confirmed": True, "open_now": hours.get("openNow"), "hours": list(hours.get("weekdayDescriptions") or []),
        "rating": found.rating, "user_rating_count": found.user_rating_count, "phone": found.phone,
        "website": found.website, "maps_url": found.maps_url,
    }
