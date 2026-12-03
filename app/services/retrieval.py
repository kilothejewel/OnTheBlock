"""
Candidates for each Slot, and the live check of the final Stops (#93).

    found = candidates_for(db, slots, brief)        # {slot index: [PlaceCandidate]}; 0 Google calls
    checks = LiveChecks(db, pool="users")           # at most LIVE_CHECKS_PER_PLAN per Plan
    live = await checks.check(candidate)            # LiveDetails, confirmed or not

Candidates come only from our own catalogue (the `places` table, #119):
places in the city, with a Google place ID (#120), not waiting out a
`skip_until`, whose Interests fit the Slot, inside the Brief's Area or its
neighbours. Google is asked only about the Stops compose picks and repair's
swaps, through the quota guard (#121). When the guard says no, the Stop is
"rating and hours not confirmed" and the Plan still comes back.

Google's terms: live fields (rating, hours, status, price) are returned to
the caller for the stream only and never written anywhere. What we do write
is our own: a wrong match is unlinked, a closed place waits 30 days.
"""

import logging
import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import or_

from app.core.config import settings
from app.models.place import Place
from app.schemas.brief import Brief
from app.services.areas import Area, areas_for
from app.services.interests import INTERESTS
from app.services.skeleton import Slot

log = logging.getLogger(__name__)

# What a Slot looks for when it has no Interest of its own.
KIND_INTERESTS: Dict[str, Tuple[str, ...]] = {
    "breakfast": ("coffee", "food"),
    "lunch": ("food",),
    "dinner": ("food",),
    "drinks": ("bars", "rooftop"),
    "nightlife": ("clubbing", "bars", "live_music"),
    "activity": ("nature", "beach", "art", "history", "markets", "museums"),
}

LIVE_FIELD_MASK = ",".join([
    "id", "displayName", "location", "businessStatus", "rating", "userRatingCount",
    "regularOpeningHours", "utcOffsetMinutes", "priceLevel", "priceRange",
    "websiteUri", "nationalPhoneNumber", "googleMapsUri",
])  # all Enterprise SKU: the price and contact fields cost nothing extra
LIVE_RESOURCE = "google.details_enterprise"
NAME_MATCH_MIN = 0.6
LOCATION_MATCH_MAX_M = 150
CLOSED_RETRY_AFTER = timedelta(days=30)
NEIGHBOUR_GAP_M = 2000  # Areas whose edges are this close count as neighbours


@dataclass(frozen=True)
class GuideSnippet:
    """A line from a guide (Wikivoyage, Wikipedia, #123) and where it's from, for the CC BY-SA credit (#111)."""

    text: str
    source_title: str
    url: str
    licence: str = "CC BY-SA 4.0"


@dataclass
class PlaceCandidate:
    """A catalogue place that could fill a Slot. Our data only: no Google fields."""

    place_id: int
    google_place_id: str
    name: str
    lat: float
    lng: float
    area_id: Optional[str]
    categories: List[str]
    interests: List[str]
    confidence: Optional[float]
    website: Optional[str] = None
    trending: float = 0.0  # from the trending list (#124), 0..1, 0 until it lands
    guide_mentions: int = 0  # guides that mention it (#123), 0 until it lands
    guide_snippets: List["GuideSnippet"] = field(default_factory=list)  # from the guide library (#123), empty until it lands

    @classmethod
    def of(cls, place: Place) -> "PlaceCandidate":
        return cls(
            place_id=place.id, google_place_id=place.google_place_id, name=place.name, lat=place.lat, lng=place.lng,
            area_id=place.area_id, categories=list(place.categories or []), interests=list(place.interests or []),
            confidence=place.confidence, website=place.website,
        )


def slot_interests(slot: Slot, brief: Brief) -> Tuple[str, ...]:
    """The Interests a Slot's candidates must have: its own, else what its kind usually means."""
    if slot.interest:
        return (slot.interest,)
    if slot.kind == "activity":
        # A general activity: the Brief's own activity Interests first, then the usual ones.
        wanted = tuple(i.interest for i in brief.interests if "activity" in INTERESTS[i.interest].slot_kinds)
        return wanted or KIND_INTERESTS["activity"]
    return tuple(k for k in KIND_INTERESTS[slot.kind] if k in INTERESTS)


def search_areas(brief: Brief) -> Optional[List[Area]]:
    """The Brief's Area and its neighbours; None for the whole city."""
    if not brief.area:
        return None
    areas = areas_for(brief.city)
    home = next((a for a in areas if a.slug == brief.area), None)
    if home is None:
        return None
    return [home] + [a for a in areas if a is not home and a.distance_m(home.lat, home.lng) <= home.radius_m + a.radius_m + NEIGHBOUR_GAP_M]


def _bounds(areas: Sequence[Area]) -> Tuple[float, float, float, float]:
    lat_lo = min(a.lat - a.radius_m / 111_320 for a in areas)
    lat_hi = max(a.lat + a.radius_m / 111_320 for a in areas)
    lng_lo = min(a.lng - a.radius_m / (111_320 * math.cos(math.radians(a.lat))) for a in areas)
    lng_hi = max(a.lng + a.radius_m / (111_320 * math.cos(math.radians(a.lat))) for a in areas)
    return lat_lo, lat_hi, lng_lo, lng_hi


def _query(db, city: str, interest: str, areas: Optional[List[Area]], today: date, limit: int) -> List[Place]:
    """One query per (Area, Interest): eligible places, most likely to exist first."""
    q = (
        db.query(Place)
        .filter(Place.city == city, Place.google_place_id.isnot(None))
        .filter(or_(Place.skip_until.is_(None), Place.skip_until <= today))
    )
    if areas:
        lat_lo, lat_hi, lng_lo, lng_hi = _bounds(areas)
        q = q.filter(Place.lat.between(lat_lo, lat_hi), Place.lng.between(lng_lo, lng_hi))
    found = []
    # Interests is a JSON list; filtering it in Python keeps SQLite and Postgres alike.
    for place in q.order_by(Place.confidence.desc().nullslast(), Place.id).yield_per(500):
        if interest in (place.interests or []) and (not areas or any(a.contains(place.lat, place.lng) for a in areas)):
            found.append(place)
            if len(found) >= limit:
                break
    return found


def candidates_for(db, slots: Sequence[Slot], brief: Brief, today: Optional[date] = None) -> Dict[int, List[PlaceCandidate]]:
    """
    Candidates per Slot (keyed by the Slot's index), from the catalogue only:
    no Google call. Each distinct (Areas, Interest) is queried once and shared.
    """
    today = today or date.today()
    areas = search_areas(brief)
    limit = settings.CANDIDATES_PER_QUERY
    cache: Dict[tuple, List[PlaceCandidate]] = {}
    out: Dict[int, List[PlaceCandidate]] = {}

    def find(slot: Slot, scope: Optional[List[Area]]) -> List[PlaceCandidate]:
        merged: Dict[int, PlaceCandidate] = {}
        for interest in slot_interests(slot, brief):
            key = (interest, scope is None)
            if key not in cache:
                cache[key] = [PlaceCandidate.of(p) for p in _query(db, brief.city, interest, scope, today, limit)]
            for candidate in cache[key]:
                merged.setdefault(candidate.place_id, candidate)
        return list(merged.values())

    for index, slot in enumerate(slots):
        found = find(slot, areas)
        if not found and areas is not None:
            found = find(slot, None)  # a thin Area: look across the city; scoring still favours what's near
        out[index] = found
    return out


# --------------------------------------------------------------------------
# The live check
# --------------------------------------------------------------------------


@dataclass
class LiveDetails:
    """What Google says right now about a Stop. Never stored (Google terms)."""

    confirmed: bool
    reason: Optional[str] = None  # not_confirmed: quota, cap, no_key, error; or wrong_match, closed
    name: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    business_status: Optional[str] = None
    rating: Optional[float] = None
    user_rating_count: Optional[int] = None
    opening_hours: Optional[Dict[str, Any]] = None  # regularOpeningHours as Google sends it
    utc_offset_minutes: Optional[int] = None
    price_level: Optional[str] = None
    price_range: Optional[Dict[str, Any]] = None
    website: Optional[str] = None
    phone: Optional[str] = None
    maps_url: Optional[str] = None

    @property
    def usable(self) -> bool:
        """False when the place must be swapped: a wrong match or closed. Unconfirmed is still usable."""
        return self.reason not in ("wrong_match", "closed")


def _metres(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlng / 2) ** 2
    return 6_371_000 * 2 * math.asin(math.sqrt(a))


def _same_name(a: str, b: str) -> float:
    norm = lambda s: " ".join("".join(ch.lower() if ch.isalnum() else " " for ch in s).split())  # noqa: E731
    return SequenceMatcher(None, norm(a), norm(b)).ratio()


class LiveChecks:
    """The live checks for one Plan: at most LIVE_CHECKS_PER_PLAN, each through the quota guard."""

    def __init__(self, db, pool: str = "users", places=None, quota=None, limit: Optional[int] = None, today: Optional[date] = None):
        from app.services.places import places_service
        from app.services.quota import quota as default_quota

        self.db = db
        self.pool = pool
        self.places = places or places_service
        self.quota = quota or default_quota
        self.limit = settings.LIVE_CHECKS_PER_PLAN if limit is None else limit
        self.today = today or date.today()
        self.calls = 0  # Google calls made, for the planner trace (#105)
        self.refused = 0  # checks the quota guard refused (#121)
        self.capped = 0  # checks past the per-Plan cap

    async def check(self, candidate: PlaceCandidate) -> LiveDetails:
        if not self.places.live:
            return LiveDetails(confirmed=False, reason="no_key")
        if self.calls >= self.limit:
            self.capped += 1
            return LiveDetails(confirmed=False, reason="cap")
        if not self.quota.take(LIVE_RESOURCE, pool=self.pool):
            self.refused += 1
            return LiveDetails(confirmed=False, reason="quota")
        self.calls += 1
        from app.services.places import PlacesError

        try:
            data = await self.places._request(
                "GET", f"places/{candidate.google_place_id}", field_mask=LIVE_FIELD_MASK, api_key=self.places.live_key,
            )
        except PlacesError as exc:
            log.info("live check failed", extra={"place_id": candidate.place_id, "error": str(exc)[:120]})
            return LiveDetails(confirmed=False, reason="error")

        location = data.get("location") or {}
        live = LiveDetails(
            confirmed=True,
            name=(data.get("displayName") or {}).get("text"),
            lat=location.get("latitude"),
            lng=location.get("longitude"),
            business_status=data.get("businessStatus"),
            rating=data.get("rating"),
            user_rating_count=data.get("userRatingCount"),
            opening_hours=data.get("regularOpeningHours"),
            utc_offset_minutes=data.get("utcOffsetMinutes"),
            price_level=data.get("priceLevel"),
            price_range=data.get("priceRange"),
            website=data.get("websiteUri"),
            phone=data.get("nationalPhoneNumber"),
            maps_url=data.get("googleMapsUri"),
        )
        return self._verify(candidate, live)

    def _verify(self, candidate: PlaceCandidate, live: LiveDetails) -> LiveDetails:
        """Our own records only: unlink a wrong match, rest a closed place. Live fields are never written."""
        place = self.db.get(Place, candidate.place_id)
        far = live.lat is not None and live.lng is not None and _metres(candidate.lat, candidate.lng, live.lat, live.lng) > LOCATION_MATCH_MAX_M
        if (live.name and _same_name(candidate.name, live.name) < NAME_MATCH_MIN) or far:
            if place is not None:
                place.google_place_id = None
                place.google_matched_at = None
                self.db.commit()
            return LiveDetails(confirmed=False, reason="wrong_match")
        if live.business_status and live.business_status != "OPERATIONAL":
            if place is not None:
                place.skip_until = self.today + CLOSED_RETRY_AFTER
                self.db.commit()
            return LiveDetails(confirmed=False, reason="closed", business_status=live.business_status)
        return live
