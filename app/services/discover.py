"""
Discover search over our own places catalogue (#128): no Google call.

A search matches a place's name, its source categories, or the Interests the
words map to (#86) ("coffee" finds cafés, "hike" finds trails). Results
carry catalogue fields only; rating, hours and photo load when a place is
opened (#29), through the quota guard. Without a Google key the app runs on
Demo data (ADR 0003), so Discover searches the city's Demo places instead,
labelled as Demo.
"""

from typing import Any, Dict, List, Optional
from urllib.parse import quote

from sqlalchemy import String, cast, or_
from sqlalchemy.orm import Session

from app.core.cities import City
from app.models.place import Place
from app.services.areas import areas_for
from app.services.demo_places import demo_search
from app.services.interests import match_interests

MAX_RESULTS = 30
MIN_WORD = 3


def _words(query: str) -> List[str]:
    return [w for w in query.lower().replace(",", " ").split() if len(w) >= MIN_WORD][:6]


def _area_names(city: City) -> Dict[str, str]:
    return {area.slug: area.name for area in areas_for(city.slug)}


def maps_url(name: str, city: City, google_place_id: Optional[str]) -> str:
    url = f"https://www.google.com/maps/search/?api=1&query={quote(f'{name}, {city.name}')}"
    return f"{url}&query_place_id={quote(google_place_id)}" if google_place_id else url


def search_catalogue(db: Session, city: City, query: str, area: Optional[str] = None, limit: int = MAX_RESULTS) -> List[Dict[str, Any]]:
    words = _words(query)
    interests = [key for key, _ in match_interests(query)]
    if not words and not interests:
        return []
    matches = []
    for word in words:
        like = f"%{word.rstrip('s') if len(word) > MIN_WORD else word}%"
        matches += [Place.name.ilike(like), cast(Place.categories, String).ilike(like)]
    matches += [cast(Place.interests, String).like(f'%"{key}"%') for key in interests]
    rows = db.query(Place).filter(Place.city == city.slug, or_(*matches))
    if area:
        rows = rows.filter(Place.area_id == area)
    rows = rows.order_by(Place.confidence.desc().nullslast(), Place.name).limit(limit * 3).all()

    def score(place: Place) -> float:
        name = place.name.lower()
        hits = sum(1 for w in words if w.rstrip("s") in name) * 2
        hits += sum(1 for key in interests if key in (place.interests or []))
        return hits + (place.confidence or 0)

    names = _area_names(city)
    ranked = sorted(rows, key=score, reverse=True)[:limit]
    return [_result(place, city, names) for place in ranked]


def _result(place: Place, city: City, area_names: Dict[str, str]) -> Dict[str, Any]:
    area_name = area_names.get(place.area_id or "")
    return {
        "place_id": place.id,
        "google_place_id": place.google_place_id,
        "name": place.name,
        "address": f"{area_name}, {city.name}" if area_name else city.name,
        "area": place.area_id,
        "types": ", ".join(str(c) for c in (place.categories or [])[:3]),
        "interests": list(place.interests or []),
        "maps_url": maps_url(place.name, city, place.google_place_id),
        "demo": False,
    }


def search_demo(city: City, query: str, limit: int = MAX_RESULTS) -> List[Dict[str, Any]]:
    """Demo places for a keyless run, matching ones first."""
    results = []
    for place in demo_search(city, query)[:limit]:
        results.append({
            "place_id": None, "google_place_id": place["google_place_id"], "name": place["name"],
            "address": place["address"], "area": None, "types": place["types"], "interests": [],
            "price_level": place["price_level"], "maps_url": maps_url(place["name"], city, None), "demo": True,
        })
    return results
