"""
The planner pipeline for one chat turn (#100, ADR 0006):

    skeleton → retrieve → score → compose → validate → store

    validated = await make_plan(db, brief, emit=emit, live=LiveChecks(db, pool), demo=False)

`emit` gets a StatusEvent before each slow step, so the chat shows what's
happening. The Plan goes out as StopEvents and a PlanDoneEvent; what's
stored (`plan_versions`) is IDs and our own fields only (ADR 0002).

Demo mode (no Google key, or an empty catalogue with no key): the same
pipeline over the city's Demo places, placed at their Area's centre, with no
live checks, every event marked demo. With a key, an empty catalogue is an
honest error, never Demo data (ADR 0003).
"""

import logging
from dataclasses import dataclass
from typing import Awaitable, Callable, Dict, List, Optional, Sequence
from urllib.parse import quote

from sqlalchemy.orm import Session

from app.core.cities import get_city
from app.models.chat import PlanVersion
from app.schemas.brief import Brief
from app.schemas.chat import PlanVersionData, StoredStop, TravelLeg
from app.schemas.chat_events import LegOut, PlanDoneEvent, SourceOut, StatusEvent, StopEvent, StopOut
from app.services.areas import areas_for, find_area
from app.services.compose import ComposedPlan, compose
from app.services.demo_places import demo_places
from app.services.llm import llm as default_llm
from app.services.interests import INTERESTS
from app.services.retrieval import PlaceCandidate, candidates_for, search_areas, slot_interests
from app.services.scoring import rank_plan
from app.services.skeleton import Slot, build_skeleton
from app.services.sun import sunset
from app.services.trace import Trace
from app.services.validate import Validated, totals, validate

log = logging.getLogger(__name__)

Emit = Callable[[object], Awaitable[None]]

# Demo places' categories → the Interests they can serve.
DEMO_INTERESTS = {
    "cafe": ("coffee", "food"),
    "food": ("food",),
    "art": ("art", "history"),
    "outdoor": ("nature", "beach", "family"),
    "nightlife": ("clubbing", "bars", "live_music"),
}


class TimedLive:
    """Wraps the live checks so the trace gets their time apart from the rest of validation."""

    def __init__(self, checks, trace: Trace):
        self.checks, self.trace = checks, trace

    async def check(self, candidate):
        with self.trace.step("live_check"):
            return await self.checks.check(candidate)


class NoPlaces(Exception):
    """The catalogue has nothing for this Brief: say so instead of inventing a Plan."""


@dataclass
class PlanResult:
    validated: Validated
    version: PlanVersion
    demo: bool


def demo_candidates(slots: Sequence[Slot], brief: Brief) -> Dict[int, List[PlaceCandidate]]:
    """The city's Demo places as candidates, at their Area's centre (or the city's), never live checked."""
    pool = demo_pool(brief)
    near = {a.slug for a in search_areas(brief) or []}
    out = {}
    for i, slot in enumerate(slots):
        fits = [p for p in pool if set(p.interests) & set(slot_interests(slot, brief))]
        # The asked-for Area first, then its neighbours, then anywhere in the city.
        home = [p for p in fits if brief.area and p.area_id == brief.area]
        nearby = [p for p in fits if p.area_id in near]
        out[i] = home or nearby or fits
    return out


def _demo_interests(category: str, types: Sequence[str]) -> List[str]:
    """
    A Demo place's interests: those its broad category gives, plus every
    interest whose Google types it has, so a museum is found for "museums"
    and a hiking trail for "hiking".
    """
    found = list(DEMO_INTERESTS.get(category, ()))
    for key, interest in INTERESTS.items():
        if key not in found and set(types) & set(interest.included_types):
            found.append(key)
    return found


def demo_pool(brief: Brief) -> List[PlaceCandidate]:
    city = get_city(brief.city)
    pool = []
    for n, place in enumerate(demo_places(city), start=1):
        area = find_area(city.slug, place["address"].split(",")[0])
        types = [t.strip() for t in place["types"].split(",")]
        lat, lng = (area.lat, area.lng) if area else (city.lat, city.lng)
        pool.append(PlaceCandidate(
            place_id=-n, google_place_id=None, name=place["name"], lat=lat, lng=lng, area_id=area.slug if area else None,
            categories=types, interests=_demo_interests(place["category"], types), confidence=0.5,
        ))
    return pool


def maps_url(stop, city_name: str) -> str:
    query = quote(f"{stop.place.name}, {city_name}")
    if stop.place.google_place_id:
        return f"https://www.google.com/maps/search/?api=1&query={query}&query_place_id={stop.place.google_place_id}"
    return f"https://www.google.com/maps/search/?api=1&query={query}"


def _leg_out(leg) -> LegOut:
    return LegOut(mode=leg.mode, minutes=leg.minutes, cost_min=leg.cost.min, cost_max=leg.cost.max)


def stop_events(plan: ComposedPlan, brief: Brief, demo: bool) -> List[StopEvent]:
    city = get_city(brief.city)
    area_names = {a.slug: a.name for a in areas_for(city.slug)}
    events = []
    for i, stop in enumerate(plan.stops):
        live = stop.live if stop.live and stop.live.confirmed else None
        events.append(StopEvent(demo=demo, stop=StopOut(
            index=i + 1, slot_kind=stop.slot.kind, start_time=f"{stop.slot.start:%H:%M}", end_time=f"{stop.slot.end:%H:%M}",
            name=stop.place.name, area=area_names.get(stop.place.area_id or ""), maps_url=maps_url(stop, city.name),
            title=stop.title, why=stop.why, tip=stop.tip,
            cost_min=stop.cost.min, cost_max=stop.cost.max, cost_basis=stop.cost.basis, badges=list(stop.badges),
            rating=live.rating if live else None, user_rating_count=live.user_rating_count if live else None,
            sources=[SourceOut(title=s.title, url=s.url, licence=s.licence) for s in stop.sources],
            travel_to_next=_leg_out(plan.legs[i]) if i < len(plan.legs) else None,
        )))
    return events


def stored(plan: ComposedPlan, notes: List[str]) -> PlanVersionData:
    """IDs and our own fields only: what plan_versions keeps (ADR 0002)."""
    stops = []
    for i, stop in enumerate(plan.stops):
        leg = plan.legs[i] if i < len(plan.legs) else None
        stops.append(StoredStop(
            slot_id=f"s{stop.slot_index + 1}", slot_kind=stop.slot.kind,
            start_time=f"{stop.slot.start:%H:%M}", end_time=f"{stop.slot.end:%H:%M}",
            catalogue_place_id=stop.place.place_id if stop.place.place_id > 0 else None,
            google_place_id=stop.place.google_place_id,
            title=stop.title, description=(f"{stop.why} {stop.tip}" if stop.tip else stop.why)[:600],
            cost_min=stop.cost.min, cost_max=stop.cost.max, cost_basis=stop.cost.basis, badges=list(stop.badges),
            travel_to_next=TravelLeg(mode="car" if leg.mode == "drive" else leg.mode, minutes=leg.minutes,
                                     cost_min=leg.cost.min or 0, cost_max=leg.cost.max or 0) if leg else None,
        ))
    low, high, _ = totals(plan)
    return PlanVersionData(intro=plan.title[:600], stops=stops, total_min=low, total_max=high, notes=notes)


def _where(brief: Brief) -> str:
    city = get_city(brief.city)
    area = next((a for a in areas_for(city.slug) if a.slug == brief.area), None)
    return area.name if area else city.name


async def make_plan(db: Session, chat_id: str, brief: Brief, brief_version: int, *, emit: Emit, live=None,
                    llm=default_llm, demo: bool = False, country: Optional[str] = None, pool: str = "users",
                    trace: Optional[Trace] = None) -> PlanResult:
    trace = trace or Trace(chat_id, brief.city)
    trace.data["demo"] = demo
    trace.brief(brief)
    city = get_city(brief.city)
    slots = build_skeleton(brief, sunset(city, brief.date))
    trace.slots(slots)
    interests = ", ".join(i.interest.replace("_", " ") for i in brief.interests[:3]) or "good"
    await emit(StatusEvent(demo=demo, text=f"Finding {interests} spots in {_where(brief)}…"))

    with trace.step("retrieve"):
        candidates = demo_candidates(slots, brief) if demo else candidates_for(db, slots, brief)
        trace.candidates(candidates)
        if not any(candidates.values()):
            raise NoPlaces(city.name)
        ranked = rank_plan(slots, candidates, brief)

    await emit(StatusEvent(demo=demo, text="Writing your plan…"))
    with trace.step("compose"):
        plan = await compose(slots, ranked, brief, llm=llm, country=country, pool=pool)
    trace.llm("compose", plan.meta)
    if not plan.stops:
        raise NoPlaces(city.name)

    await emit(StatusEvent(demo=demo, text="Checking opening hours and your budget…"))
    checks = None if demo else live
    try:
        with trace.step("validate"):
            validated = await validate(plan, brief, live=TimedLive(checks, trace) if checks is not None else None, llm=llm)
    finally:
        trace.live(checks)  # counted even if validation fails
    trace.plan(validated)
    if not validated.plan.stops:
        raise NoPlaces(city.name)

    version = PlanVersion(chat_id=chat_id, brief_version=brief_version, trace_id=trace.id,
                          data=stored(validated.plan, validated.notes).model_dump(mode="json"))
    db.add(version)
    db.commit()

    for event in stop_events(validated.plan, brief, demo):
        await emit(event)
    low, high, _ = totals(validated.plan)
    await emit(PlanDoneEvent(demo=demo, plan_version_id=version.id, title=validated.plan.title, total_min=low,
                             total_max=high, currency=city.currency, notes=validated.notes, trace_id=trace.id))
    log.info("plan made", extra={"chat_id": chat_id, "stops": len(validated.plan.stops), "swaps": validated.swaps,
                                 "provider": plan.meta.provider, "demo": demo,
                                 "issues": [i.code for i in validated.issues]})
    return PlanResult(validated, version, demo)

