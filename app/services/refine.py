"""
Changes to a Plan already shown (#102): change only what was asked.

    result = await refine(db, chat_id, brief, version, change, emit=emit, live=..., demo=...)

The Plan on screen is rebuilt from its stored version (place IDs and our own
copy), the Skeleton is rebuilt from the (possibly changed) Brief, and:

- a Stop whose Slot still exists keeps its place and copy, with fresh
  alternatives so the validator can still swap it if it no longer fits;
- "swap" re-scores only that Slot, without the old place, and re-composes
  only that Slot;
- "remove" drops only that Stop;
- "cheaper" / "pricier" move the budget by 25%, "earlier" / "later" move the
  start by an hour, and any other Brief change re-plans what it affects;
- the whole Plan is validated again, a new plan_version is written, and a
  plain summary says what changed ("Swapped The Gin Bar for Tjing Tjing").

When a change can't be met (no other club open then), it says so and keeps
the Plan as it was. Undo is POST /chats/{id}/revert (a copy of an earlier
version becomes the latest), so history is never rewritten.
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import List, Optional, Sequence, Set

from sqlalchemy.orm import Session

from app.core.cities import get_city
from app.models.chat import PlanVersion
from app.models.place import Place
from app.schemas.brief import Brief, BriefPatch
from app.schemas.chat import StoredStop
from app.schemas.chat_events import PlanChangeEvent, PlanDoneEvent, StatusEvent
from app.schemas.llm import ChangeRequest
from app.services.compose import ComposedPlan, PlanStop, compose, stop_cost
from app.services.costs import Cost
from app.services.legs import plan_legs
from app.services.llm import LLMMeta
from app.services.llm import llm as default_llm
from app.services.planner import Emit, TimedLive, demo_candidates, stop_events, stored
from app.services.retrieval import PlaceCandidate, candidates_for
from app.services.scoring import Parts, Scored, rank_plan
from app.services.skeleton import Slot, build_skeleton
from app.services.sun import sunset
from app.services.trace import Trace
from app.services.validate import totals, validate

log = logging.getLogger(__name__)

BUDGET_STEP = 0.25
TIME_STEP = timedelta(hours=1)

# Words people use for a Stop → the Slot kinds they mean.
STOP_WORDS = {
    "club": ("nightlife",), "clubbing": ("nightlife",), "nightclub": ("nightlife",), "party": ("nightlife",),
    "bar": ("drinks", "nightlife"), "drinks": ("drinks", "nightlife"), "pub": ("drinks", "nightlife"),
    "breakfast": ("breakfast",), "brunch": ("breakfast",), "coffee": ("breakfast",), "cafe": ("breakfast",),
    "lunch": ("lunch",), "dinner": ("dinner",), "supper": ("dinner",), "restaurant": ("lunch", "dinner"),
    "hike": ("activity",), "walk": ("activity",), "beach": ("activity",), "museum": ("activity",), "gallery": ("activity",),
    "market": ("activity",), "park": ("activity",), "activity": ("activity",),
}


class CantChange(Exception):
    """The change can't be met; the message says why and what's closest."""


@dataclass
class RefineResult:
    version: PlanVersion
    summary: str
    brief_patch: Optional[BriefPatch] = None
    notes: List[str] = field(default_factory=list)


def _at(on, hhmm: str) -> datetime:
    hour, minute = (int(x) for x in hhmm.split(":"))
    return datetime(on.year, on.month, on.day, hour, minute)


def which_stops(change: ChangeRequest, stops: Sequence[StoredStop], names: Sequence[str]) -> List[int]:
    """0-based indexes of the Stops a change is about: the numbers given, else words like "the club", else a name."""
    if change.stops:
        return sorted({n - 1 if n > 0 else len(stops) + n for n in change.stops if -len(stops) <= n <= len(stops) and n != 0})
    text = (change.detail or "").lower()
    found = []
    for word, meanings in STOP_WORDS.items():
        if re.search(rf"\b{word}s?\b", text):
            found += [i for i, s in enumerate(stops) if s.slot_kind in meanings]
    if not found:
        found = [i for i, name in enumerate(names) if name and name.lower() in text]
    return sorted(set(found))


def _brief_change(change: ChangeRequest, brief: Brief, current_total: int, starts_at: Optional[datetime]) -> Optional[BriefPatch]:
    """The Brief patch a quick change means: ±25% budget, ±1 hour start."""
    if change.kind in ("cheaper", "pricier"):
        base = brief.budget_per_person() or current_total
        if not base:
            return None
        factor = 1 - BUDGET_STEP if change.kind == "cheaper" else 1 + BUDGET_STEP
        amount = int(round(base * factor / 10) * 10)
        return BriefPatch(budget_amount=amount, budget_basis="per_person")
    if change.kind in ("earlier", "later") and starts_at is not None:
        moved = starts_at + (TIME_STEP if change.kind == "later" else -TIME_STEP)
        return BriefPatch(start_time=moved.time())
    return None


class _Rebuild:
    """The shown Plan as PlanStops again: places from the catalogue (or Demo), copy and costs as stored."""

    def __init__(self, db: Session, brief: Brief, demo: bool, slots: Sequence[Slot]):
        self.db, self.brief, self.demo = db, brief, demo
        self.demo_pool = {c.name: c for cs in demo_candidates(slots, brief).values() for c in cs} if demo else {}

    def place(self, stop: StoredStop) -> Optional[PlaceCandidate]:
        if self.demo:
            return self.demo_pool.get(stop.title)
        row = self.db.get(Place, stop.catalogue_place_id) if stop.catalogue_place_id else None
        return PlaceCandidate.of(row) if row else None

    def stop(self, index: int, slot: Slot, stored_stop: StoredStop, place: PlaceCandidate, alternatives: List[Scored]) -> PlanStop:
        cost = Cost(stored_stop.cost_min, stored_stop.cost_max, stored_stop.cost_basis or "unknown")
        if not cost.known:
            cost = stop_cost(place, slot.kind, self.brief)
        return PlanStop(
            slot_index=index, slot=slot, scored=Scored(place, 0.0, Parts()), title=stored_stop.title,
            why=stored_stop.description, tip=None, cost=cost, copy_by="kept", alternatives=alternatives,
        )


def summary_of(before: Sequence[str], after: Sequence[str], patch: Optional[BriefPatch], currency_amount) -> str:
    parts = []
    if patch is not None and "budget_amount" in patch.model_fields_set:
        parts.append(f"Budget now {currency_amount(patch.budget_amount)} per person")
    if patch is not None and "start_time" in patch.model_fields_set:
        parts.append(f"Starting at {patch.start_time:%H:%M}")
    gone = [n for n in before if n not in after]
    new = [n for n in after if n not in before]
    if gone and new and len(gone) == len(new):
        parts += [f"Swapped {g} for {n}" for g, n in zip(gone, new)]
    else:
        parts += [f"Removed {g}" for g in gone]
        parts += [f"Added {n}" for n in new]
    if not gone and not new and not parts:
        return "Nothing needed to change: this already fits."
    return ". ".join(parts) + "."


async def refine(db: Session, chat_id: str, brief: Brief, version: PlanVersion, brief_version: int, change: ChangeRequest, *,
                 emit: Emit, live=None, llm=default_llm, demo: bool = False, country: Optional[str] = None,
                 pool: str = "users", trace: Optional[Trace] = None) -> RefineResult:
    trace = trace or Trace(chat_id, brief.city, kind="change")
    trace.data.update(demo=demo, change={"kind": change.kind, "stops": list(change.stops)})
    city = get_city(brief.city)
    old = [StoredStop.model_validate(s) for s in version.data.get("stops", [])]
    old_slots = build_skeleton(brief, sunset(city, brief.date))
    rebuild = _Rebuild(db, brief, demo, old_slots)
    old_places = [rebuild.place(s) for s in old]
    old_names = [p.name if p else s.title for p, s in zip(old_places, old)]

    targets: Set[int] = set()
    if change.kind in ("swap", "remove"):
        targets = set(which_stops(change, old, old_names))
        if not targets:
            raise CantChange("Which stop should I change? Tap Swap a stop and pick one.")

    starts_at = _at(brief.date, old[0].start_time) if old else None
    patch = _brief_change(change, brief, int(version.data.get("total_max") or 0), starts_at)
    if patch is None and change.kind in ("cheaper", "pricier"):
        raise CantChange("I don't have prices for these places yet, so tell me a budget per person and I'll plan to it.")
    if patch is not None:
        brief = Brief.model_validate({**brief.model_dump(mode="json"), **patch.model_dump(mode="json", exclude_unset=True)})

    trace.brief(brief)
    await emit(StatusEvent(demo=demo, text="Changing your plan…"))
    slots = build_skeleton(brief, sunset(city, brief.date))
    trace.slots(slots)
    with trace.step("retrieve"):
        candidates = demo_candidates(slots, brief) if demo else candidates_for(db, slots, brief)
        trace.candidates(candidates)
        ranked = rank_plan(slots, candidates, brief)

    # Match the shown Stops to the new Slots by kind, in time order (a changed Brief can reorder the day).
    unmatched = list(enumerate(old))
    kept: List[PlanStop] = []
    keep_ids: Set[int] = set()
    to_compose: List[int] = []
    for index, slot in enumerate(slots):
        found = next(((i, s) for i, s in unmatched if s.slot_kind == slot.kind), None)
        if found:
            unmatched.remove(found)
        old_index, stored_stop = found if found else (None, None)
        place = old_places[old_index] if old_index is not None else None
        if stored_stop is not None and old_index in targets and change.kind == "remove":
            continue
        if stored_stop is not None and place is not None and stored_stop.slot_kind == slot.kind and old_index not in targets:
            alternatives = [s for s in ranked.get(index, []) if s.candidate.place_id != place.place_id]
            kept.append(rebuild.stop(index, slot, stored_stop, place, alternatives))
            keep_ids.add(place.place_id)
        elif stored_stop is not None or change.kind not in ("swap", "remove"):
            to_compose.append(index)

    # "Make it cheaper" always changes something: the priciest Stop that has a cheaper option is re-picked from those.
    cheaper_than: dict = {}
    if change.kind == "cheaper":
        def cheaper_options(stop: PlanStop) -> List[Scored]:
            return [a for a in stop.alternatives if a.candidate.place_id not in keep_ids
                    and stop_cost(a.candidate, stop.slot.kind, brief).known
                    and stop_cost(a.candidate, stop.slot.kind, brief).max < (stop.cost.max or 0)]
        priced = sorted((s for s in kept if s.cost.known and s.cost.max and cheaper_options(s)), key=lambda s: -s.cost.max)
        if priced:
            pricey = priced[0]
            kept.remove(pricey)
            keep_ids.discard(pricey.place.place_id)
            to_compose.append(pricey.slot_index)
            to_compose.sort()
            cheaper_than[pricey.slot_index] = pricey.cost.max

    excluded = keep_ids | {old_places[i].place_id for i in targets if old_places[i] is not None}
    sub_slots = [slots[i] for i in to_compose]
    sub_ranked = {}
    for n, i in enumerate(to_compose):
        options = [s for s in ranked.get(i, []) if s.candidate.place_id not in excluded]
        if i in cheaper_than:
            options = [s for s in options if (c := stop_cost(s.candidate, slots[i].kind, brief)).known and c.max < cheaper_than[i]]
        sub_ranked[n] = options
    if change.kind == "swap" and not any(sub_ranked.values()):
        what = old_names[min(targets)]
        raise CantChange(f"I couldn't find anything else that fits instead of {what}. Want to keep it, or remove it?")

    with trace.step("compose"):
        composed = await compose(sub_slots, sub_ranked, brief, llm=llm, country=country, pool=pool) if sub_slots else None
    trace.llm("compose", composed.meta if composed else None)
    new_stops = list(composed.stops) if composed else []
    for stop in new_stops:
        stop.slot_index = to_compose[stop.slot_index]
    stops = sorted(kept + new_stops, key=lambda s: s.slot_index)
    plan = ComposedPlan(title=version.data.get("intro") or (composed.title if composed else "Your plan"), stops=stops,
                        meta=composed.meta if composed else LLMMeta(provider="none"), legs=plan_legs(stops, brief))

    checks = None if demo else live
    try:
        with trace.step("validate"):
            validated = await validate(plan, brief, live=TimedLive(checks, trace) if checks is not None else None, llm=llm)
    finally:
        trace.live(checks)  # counted even if validation fails
    trace.plan(validated)
    if not validated.plan.stops:
        raise CantChange("That change would leave nothing in your plan, so I kept it as it was.")

    after_names = [s.place.name for s in validated.plan.stops]
    low, high, _ = totals(validated.plan)
    if change.kind == "cheaper" and high >= int(version.data.get("total_max") or 0) > 0:
        raise CantChange("This is already about the cheapest I can find for this day. Want me to drop a stop instead?")

    summary = summary_of(old_names, after_names, patch, lambda a: f"{'R' if city.currency == 'ZAR' else ''}{a:,}")
    first_before = old[0].start_time if old else None
    first_after = validated.plan.stops[0].slot.start if validated.plan.stops else None
    if summary.startswith("Nothing needed") and first_before is not None and first_after is not None:
        moved = first_after.strftime("%H:%M")
        if moved != str(first_before)[:5]:
            # A Brief change made earlier in the turn (a typed "start around 10am") moved the day, not the places.
            summary = f"Starting at {moved} now. Same places."
    new_version = PlanVersion(chat_id=chat_id, brief_version=brief_version, trace_id=trace.id,
                              data=stored(validated.plan, validated.notes).model_dump(mode="json"))
    db.add(new_version)
    db.commit()

    await emit(PlanChangeEvent(demo=demo, summary=summary, previous_version_id=version.id))
    for event in stop_events(validated.plan, brief, demo):
        await emit(event)
    await emit(PlanDoneEvent(demo=demo, plan_version_id=new_version.id, title=validated.plan.title, total_min=low,
                             total_max=high, currency=city.currency, notes=validated.notes, trace_id=trace.id))
    log.info("plan changed", extra={"chat_id": chat_id, "kind": change.kind, "targets": sorted(targets),
                                    "swaps": validated.swaps, "summary": summary})
    return RefineResult(new_version, summary, patch, validated.notes)


def revert(db: Session, chat_id: str, version_id: str) -> PlanVersion:
    """Undo: a copy of an earlier version becomes the latest, so the record of changes stays."""
    old = db.get(PlanVersion, version_id)
    if old is None or old.chat_id != chat_id:
        raise LookupError(version_id)
    copy = PlanVersion(chat_id=chat_id, brief_version=old.brief_version, data=dict(old.data))
    db.add(copy)
    db.commit()
    return copy

