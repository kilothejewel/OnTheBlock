"""
Getting between Stops (#97): how, how long and roughly what it costs.

    leg = estimate_leg(a, b, depart_at, brief)        # two PlaceCandidates
    legs = plan_legs(plan.stops, brief)                # one Leg between each pair of consecutive Stops

Plain code, no API calls:
- distance is the straight line × a road factor (OTB_LEG_ROAD_FACTOR, 1.3);
- minutes come from average speeds by day and by night (config);
- the mode is `walk` only for short daylight legs between two walk-friendly
  Areas (and never with the user's own car), `drive` with their own car
  (plus parking at the destination Area), and `e_hailing` otherwise, so
  every leg after dark is e-hailing or their car;
- e-hailing costs max(minimum_fare, base_fare + per_km × km + per_minute ×
  minutes), × late_night_factor from 22:00, as a ±15% range, from the city's
  cost file (#95). Rates only ever come from YAML: a city without its own
  rates uses _default.yaml's (a beta estimate), and with no rates at all the
  cost is unknown ("price not confirmed") rather than made up.

Getting to the first Stop is out of scope for v1 (the web says so). The
`distances` argument is the seam for Google's Routes API matrix later.
"""

import math
from dataclasses import dataclass
from datetime import datetime, time
from typing import Callable, List, Optional, Sequence, Tuple

from app.core.cities import City, get_city
from app.core.config import settings
from app.schemas.brief import Brief
from app.services.areas import areas_for
from app.services.costs import COSTS, Cost, UNKNOWN, _rate, _round
from app.services.retrieval import PlaceCandidate
from app.services.sun import sunrise, sunset

LATE_FROM = time(22, 0)
RANGE = 0.15  # e-hailing estimates are shown as ±15%
RIDERS_PER_EHAIL = 4  # an ordinary e-hailing car
SEATS_PER_CAR = 5


@dataclass(frozen=True)
class Leg:
    mode: str  # "walk", "drive" or "e_hailing"
    km: float  # road distance, estimated
    minutes: int
    cost: Cost  # per person, in the city's currency
    night: bool = False


def km_between(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    dlat = math.radians(b[0] - a[0])
    dlng = math.radians(b[1] - a[1])
    h = math.sin(dlat / 2) ** 2 + math.cos(math.radians(a[0])) * math.cos(math.radians(b[0])) * math.sin(dlng / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def straight_line_roads(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    """Road km from the straight line; the Routes API matrix would replace this."""
    return km_between(a, b) * settings.LEG_ROAD_FACTOR


def is_night(city: City, at: datetime) -> bool:
    now = at.time()
    return now >= sunset(city, at.date()) or now < sunrise(city, at.date())


def _area(city_slug: str, slug: Optional[str]):
    return next((a for a in areas_for(city_slug) if a.slug == slug), None) if slug else None


def _rates(city: City) -> Tuple[Optional[dict], str, Optional[str]]:
    """The e-hailing rows to use, the cost basis, and their file's currency."""
    for key, basis in ((city.slug, "e_hailing_rates"), ("_default", "beta_estimate")):
        cost_file = COSTS.get(key)
        if cost_file is None:
            continue
        rows = cost_file.e_hailing.rows
        if all(rows.get(name) is not None for name in ("base_fare", "per_km", "minimum_fare")):
            return rows, basis, cost_file.currency
    return None, "unknown", None


def e_hailing_cost(km: float, minutes: int, at: datetime, city: City, party_size: int = 1) -> Cost:
    """Per person: the fare for the cars the party needs, split between them."""
    rows, basis, currency = _rates(city)
    rate = _rate(currency, city) if rows else None
    if rows is None or rate is None:
        return UNKNOWN
    late = rows.get("late_night_factor") if at.time() >= LATE_FROM or at.time() < time(4, 0) else None

    def fare(i: int) -> float:  # i = 0 for the low end of each band, 1 for the high end
        per_minute = rows.get("per_minute")
        amount = rows["base_fare"][i] + rows["per_km"][i] * km + (per_minute[i] * minutes if per_minute else 0)
        return max(rows["minimum_fare"][i], amount) * (late[i] if late else 1.0)

    cars = math.ceil(party_size / RIDERS_PER_EHAIL)
    low, high = (fare(i) * cars / party_size * rate for i in (0, 1))
    return Cost(max(0, _round(low * (1 - RANGE), city.currency)), max(0, _round(high * (1 + RANGE), city.currency)), basis)


def parking_cost(area_slug: Optional[str], city: City, party_size: int = 1) -> Cost:
    """Per person: parking at the destination Area, from the cost file; unknown when it has none."""
    cost_file = COSTS.get(city.slug)
    band = cost_file.parking.rows.get(area_slug or "") if cost_file else None
    rate = _rate(cost_file.currency, city) if cost_file else None
    if band is None or rate is None:
        return UNKNOWN
    cars = math.ceil(party_size / SEATS_PER_CAR)
    low, high = (band[i] * cars / party_size * rate for i in (0, 1))
    return Cost(_round(low, city.currency), _round(high, city.currency), "parking_rates")


def choose_mode(km: float, night: bool, transport: str, walk_friendly: bool) -> str:
    if transport == "own_car":
        return "drive"
    if not night and km < settings.LEG_WALK_MAX_KM and walk_friendly:
        return "walk"
    return "e_hailing"


def estimate_leg(a: PlaceCandidate, b: PlaceCandidate, depart_at: datetime, brief: Brief,
                 distances: Callable[[Tuple[float, float], Tuple[float, float]], float] = straight_line_roads) -> Leg:
    city = get_city(brief.city)
    km = round(distances((a.lat, a.lng), (b.lat, b.lng)), 2)
    night = is_night(city, depart_at)
    area_a, area_b = _area(brief.city, a.area_id), _area(brief.city, b.area_id)
    walk_friendly = bool(area_a and area_b and area_a.walk_friendly and area_b.walk_friendly)
    mode = choose_mode(km, night, brief.transport, walk_friendly)

    if mode == "walk":
        minutes = math.ceil(km / settings.LEG_WALK_KMH * 60)
        return Leg(mode, km, max(1, minutes), Cost(0, 0, "free"), night)
    speed = settings.LEG_SPEED_NIGHT_KMH if night else settings.LEG_SPEED_DAY_KMH
    minutes = max(1, math.ceil(km / speed * 60))
    if mode == "drive":
        return Leg(mode, km, minutes, parking_cost(b.area_id, city, brief.party_size), night)
    minutes += settings.LEG_PICKUP_MINUTES
    return Leg(mode, km, minutes, e_hailing_cost(km, minutes, depart_at, city, brief.party_size), night)


def plan_legs(stops: Sequence, brief: Brief) -> List[Leg]:
    """A Leg from each Stop to the next, leaving when the earlier Stop's Slot ends."""
    return [estimate_leg(prev.place, nxt.place, prev.slot.end, brief) for prev, nxt in zip(stops, stops[1:])]
