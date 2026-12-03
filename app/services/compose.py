"""
Compose (#98): the one step where a model writes, and it can only pick.

    plan = await compose(slots, ranked, brief)         # after scoring (#94)
    stop = await compose_one(slot, ranked[i], brief, exclude=used_ids)   # a swap during repair (#99)

Each Slot's top candidates go to the LLM chain under short keys (s1c1 … s1c5)
that code maps back to places, with an enum per Slot in the JSON schema, so
no other place can come back. The model sees name, category, Area, up to two
guide snippets (≤ 60 words, keyed g1, g2 …) and the trending note; never
ratings, hours, addresses or photos (unknown before the live check, or not
ours to send). It writes title, why, tip and which snippets it used.

What the model can still get wrong is fixed here, not passed on:
- a Slot it got wrong after its one repair try gets the rules template copy
  (the chain only falls over to the next provider when every Slot is wrong);
- a place picked for two Slots keeps the earlier Slot; the later one gets
  its best unused candidate with template copy;
- copy that used a guide snippet carries the snippet's source link
  (CC BY-SA credit, #111).

Times come from the Skeleton, costs from the cost model and the legs between
Stops from app/services/legs.py (#97); the validator (#99) recomputes them
after any swap.
"""

import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Set

from app.core.cities import get_city
from app.schemas.brief import Brief
from app.schemas.llm import Candidate, ComposedStop, LLMMeta, SkeletonSlot, Snippet
from app.services.areas import areas_for
from app.services.costs import Cost, estimate_stop
from app.services.legs import Leg, plan_legs
from app.services.llm import llm as default_llm
from app.services.llm import template_stop, template_title
from app.services.retrieval import GuideSnippet, LiveDetails
from app.services.scoring import Scored
from app.services.skeleton import Slot

log = logging.getLogger(__name__)

SNIPPET_WORDS = 60
SNIPPETS_PER_PLACE = 2


@dataclass
class Source:
    title: str
    url: str
    licence: str


@dataclass
class PlanStop:
    slot_index: int
    slot: Slot
    scored: Scored  # the picked place, with its score parts
    title: str
    why: str
    tip: Optional[str]
    cost: Cost
    sources: List[Source] = field(default_factory=list)
    copy_by: str = "llm"  # "llm" or "rules"
    alternatives: List[Scored] = field(default_factory=list)  # the rest of the Slot's top 5, for swaps (#99, #102)
    live: Optional[LiveDetails] = None  # from the validator's live check (#99); never stored
    badges: List[str] = field(default_factory=list)  # e.g. "hours not confirmed", shown on the Stop

    @property
    def place(self):
        return self.scored.candidate


@dataclass
class ComposedPlan:
    title: str
    stops: List[PlanStop]
    meta: LLMMeta
    empty_slots: List[int] = field(default_factory=list)  # no candidates at all: the validator (#99) decides
    legs: List[Leg] = field(default_factory=list)  # legs[i] goes from stops[i] to stops[i + 1] (#97)
    template_slots: List[int] = field(default_factory=list)  # copy from the rules template


def _words(text: str, limit: int) -> str:
    words = text.split()
    return " ".join(words[:limit]) + ("…" if len(words) > limit else "")


def _brief_dict(brief: Brief) -> dict:
    return {**brief.model_dump(mode="json"), "interests": [i.interest for i in brief.interests]}


class _Keys:
    """Short keys for the model and the maps back to places and sources."""

    def __init__(self, city: str):
        self.area_names = {a.slug: a.name for a in areas_for(city)}
        self.places: Dict[str, Scored] = {}
        self.snippets: Dict[str, GuideSnippet] = {}

    def candidates(self, slot_id: str, ranked: Sequence[Scored]) -> List[Candidate]:
        out = []
        for n, scored in enumerate(ranked, start=1):
            place = scored.candidate
            key = f"{slot_id}c{n}"
            self.places[key] = scored
            snippets = []
            for guide in place.guide_snippets[:SNIPPETS_PER_PLACE]:
                skey = f"g{len(self.snippets) + 1}"
                self.snippets[skey] = guide
                snippets.append(Snippet(key=skey, text=_words(guide.text, SNIPPET_WORDS)))
            note = "Trending with locals right now" if place.trending >= 0.5 else None
            category = place.categories[0].replace("_", " ") if place.categories else None
            out.append(Candidate(key=key, name=place.name, category=category, area=self.area_names.get(place.area_id or ""),
                                 snippets=snippets, note=note, score=scored.score))
        return out

    def sources(self, refs: Sequence[str]) -> List[Source]:
        seen, out = set(), []
        for ref in refs:
            guide = self.snippets.get(ref)
            if guide and guide.url not in seen:
                seen.add(guide.url)
                out.append(Source(guide.source_title, guide.url, guide.licence))
        return out


def _skeleton_slot(index: int, slot: Slot) -> SkeletonSlot:
    return SkeletonSlot(slot_id=f"s{index + 1}", kind=slot.kind, start=slot.start.strftime("%H:%M"), interest=slot.interest)


def stop_cost(place, kind: str, brief: Brief, live=None) -> Cost:
    """Per person, from the cost model (#96); the live check's price fields count once confirmed, never stored."""
    fields = {"name": place.name, "area": place.area_id, "categories": place.categories, "google_place_id": place.google_place_id}
    if live is not None and live.confirmed:
        fields.update(confirmed=True, price_level=live.price_level, price_range=live.price_range)
    return estimate_stop(fields, kind, get_city(brief.city))


def _stop(index: int, slot: Slot, scored: Scored, copy: ComposedStop, keys: _Keys, brief: Brief,
          ranked: Sequence[Scored], copy_by: str) -> PlanStop:
    place = scored.candidate
    cost = stop_cost(place, slot.kind, brief)
    return PlanStop(
        slot_index=index, slot=slot, scored=scored, title=copy.title, why=copy.why, tip=copy.tip, cost=cost,
        sources=keys.sources(copy.source_refs), copy_by=copy_by,
        alternatives=[s for s in ranked if s.candidate.place_id != place.place_id],
    )


async def compose(slots: Sequence[Slot], ranked: Dict[int, List[Scored]], brief: Brief, *, llm=default_llm,
                  country: Optional[str] = None, pool: str = "users") -> ComposedPlan:
    """One Stop per Slot that has candidates, each a place we offered, with copy and its sources."""
    keys = _Keys(brief.city)
    skeleton, offered, index_of = [], {}, {}
    empty = []
    for index, slot in enumerate(slots):
        top = ranked.get(index) or []
        if not top:
            empty.append(index)
            continue
        sk = _skeleton_slot(index, slot)
        skeleton.append(sk)
        offered[sk.slot_id] = keys.candidates(sk.slot_id, top)
        index_of[sk.slot_id] = index

    if not skeleton:
        return ComposedPlan(title=template_title(_brief_dict(brief)), stops=[], meta=LLMMeta(provider="none"), empty_slots=empty)

    result = await llm.compose_plan(skeleton, offered, _brief_dict(brief), country=country, pool=pool)
    copy_by = "rules" if result.meta.provider == "rules" else "llm"
    by_slot = result.by_slot()

    stops, templated = [], []
    used: Set[int] = set()
    for sk in skeleton:
        index = index_of[sk.slot_id]
        copy = by_slot.get(sk.slot_id)
        scored = keys.places[copy.candidate_key] if copy else None
        this_copy_by = copy_by
        if scored is None or scored.candidate.place_id in used:
            # The model got this Slot wrong, or picked a place an earlier Slot has:
            # the best unused candidate, with template copy.
            if copy is not None:
                log.info("compose picked a place twice", extra={"slot": sk.slot_id})
            pick = next(((key, s) for key, s in keys.places.items()
                         if key.startswith(f"{sk.slot_id}c") and s.candidate.place_id not in used), None)
            if pick is None:
                empty.append(index)
                continue
            key, scored = pick
            copy = template_stop(sk, next(c for c in offered[sk.slot_id] if c.key == key))
            this_copy_by = "rules"
            templated.append(index)
        used.add(scored.candidate.place_id)
        stops.append(_stop(index, slots[index], scored, copy, keys, brief, ranked[index], this_copy_by))

    if result.missing:
        log.info("compose fell back to the template for some Slots", extra={"slots": result.missing})
    return ComposedPlan(title=result.title, stops=stops, meta=result.meta, empty_slots=sorted(empty), template_slots=templated,
                        legs=plan_legs(stops, brief))


async def compose_one(index: int, slot: Slot, ranked: Sequence[Scored], brief: Brief, *, exclude: Set[int] = frozenset(),
                      llm=default_llm, country: Optional[str] = None, pool: str = "users") -> Optional[PlanStop]:
    """
    A single Slot (a swap during repair, #99, or a change, #102): its best
    candidate not in `exclude`, with copy from a one-Slot compose call, or the
    rules template once the LLM allowance is used.
    """
    remaining = [s for s in ranked if s.candidate.place_id not in exclude]
    if not remaining:
        return None
    plan = await compose([slot], {0: remaining}, brief, llm=llm, country=country, pool=pool)
    if not plan.stops:
        return None
    stop = plan.stops[0]
    stop.slot_index = index
    return stop


