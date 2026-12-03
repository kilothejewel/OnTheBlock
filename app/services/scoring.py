"""
Scoring candidates (#94): which places best fill each Slot, in plain code.

    ranked = rank_plan(slots, candidates, brief)   # {slot index: [Scored]}, top 5 each, best picks all different
    verdict = post_check(live)                     # "ok", "rating_low" or "unconfirmed"

Ranking uses only what we hold before any Google call (ratings and hours
come from the live check of the picked Stops, #93):

    score = W_INTEREST * interest_match       how well the place fits the Slot's Interest, 0..1
          + W_CONFIDENCE * confidence         the catalogue's "this place exists", 0..1
          + W_GUIDES * log1p(guide_mentions)  0 until the guide library (#123)
          + W_LOCAL * local_signal            trending list (#124), 0 until it lands
          + W_PRICE * price_fit               the cost model (#96) vs this Slot's share of the budget
          - W_DISTANCE_PER_KM * km            from the previous Slot's best place
          + MUST_INCLUDE_BOOST                when the place is one the user asked for by name

Weights live in config (OTB_SCORE_W_*), tuned later by the eval harness.

After the live check, a Bayesian rating keeps a few perfect reviews from
beating many good ones: bayes = (C*m + rating*n) / (C + n), m = 4.2, C = 50.
Below MIN_BAYES (3.9) the Stop is "rating_low" and the validator (#99)
swaps it; an unconfirmed Stop (quota) is kept with a badge.
"""

import logging
import math
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from app.core.cities import get_city
from app.core.config import settings
from app.schemas.brief import Brief
from app.services.costs import estimate_stop
from app.services.interests import INTERESTS
from app.services.retrieval import LiveDetails, PlaceCandidate, slot_interests
from app.services.skeleton import Slot

log = logging.getLogger(__name__)

TOP_N = 5
FALLBACKS = 2  # earlier Slots' best places, kept after the top five in case their Slot is dropped
MAX_SAME_CATEGORY = 2  # at most this many picked Stops with the same primary category

# Each Slot kind's usual share of a person's budget; normalised over the Plan's Slots.
BUDGET_SHARE = {"breakfast": 0.10, "activity": 0.10, "lunch": 0.20, "dinner": 0.30, "drinks": 0.15, "nightlife": 0.25}


@dataclass
class Parts:
    interest: float = 0.0
    confidence: float = 0.0
    guides: float = 0.0
    local: float = 0.0
    price: float = 0.0
    distance: float = 0.0  # already negative
    must_include: float = 0.0

    @property
    def total(self) -> float:
        return round(sum(asdict(self).values()), 4)


@dataclass
class Scored:
    candidate: PlaceCandidate
    score: float
    parts: Parts
    km_from_previous: Optional[float] = None
    notes: List[str] = field(default_factory=list)


def km_between(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    dlat = math.radians(b[0] - a[0])
    dlng = math.radians(b[1] - a[1])
    h = math.sin(dlat / 2) ** 2 + math.cos(math.radians(a[0])) * math.cos(math.radians(b[0])) * math.sin(dlng / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def interest_match(candidate: PlaceCandidate, slot: Slot, brief: Brief) -> float:
    """1.0: its main category is one the Interest names; 0.6: tagged with the Interest some other way; 0.3: only a kind's usual Interest."""
    wanted = slot_interests(slot, brief)
    own = slot.interest is not None or slot.kind == "activity"
    best = 0.0
    for interest in wanted:
        if interest not in candidate.interests:
            continue
        primary = candidate.categories[0] if candidate.categories else None
        strength = 1.0 if primary in INTERESTS[interest].overture_categories else 0.6
        if not own:
            strength = min(strength, 0.6)  # a meal with no Interest of its own: any good fit will do
        best = max(best, strength)
    return best or (0.3 if not own and candidate.interests else 0.0)


def slot_budgets(slots: Sequence[Slot], per_person: Optional[int]) -> Dict[int, Optional[float]]:
    """Each Slot's share of the per-person budget (None when there's no budget)."""
    if per_person is None:
        return {i: None for i in range(len(slots))}
    shares = [BUDGET_SHARE.get(s.kind, 0.1) for s in slots]
    total = sum(shares) or 1.0
    return {i: per_person * share / total for i, share in enumerate(shares)}


def price_fit(candidate: PlaceCandidate, slot: Slot, city_slug: str, budget: Optional[float]) -> float:
    """1 when the cost fits this Slot's share, falling to 0 at twice over; 0.5 when the cost or budget is unknown."""
    if budget is None:
        return 0.5
    cost = estimate_stop(
        {"name": candidate.name, "area": candidate.area_id, "categories": candidate.categories,
         "google_place_id": candidate.google_place_id},
        slot.kind, get_city(city_slug),
    )
    if not cost.known:
        return 0.5
    if budget <= 0:
        return 1.0 if cost.max == 0 else 0.0
    if cost.max <= budget:
        return 1.0
    over = (cost.min + cost.max) / 2 - budget
    return max(0.0, 1.0 - over / budget)


def _mentions(text: str, terms: Sequence[str]) -> bool:
    low = text.lower()
    return any(t.strip().lower() and t.strip().lower() in low for t in terms)


def score(candidate: PlaceCandidate, slot: Slot, brief: Brief, *, previous: Optional[Tuple[float, float]] = None,
          budget: Optional[float] = None) -> Optional[Scored]:
    """One candidate's score for one Slot, with its parts; None when the Brief says to avoid it."""
    blob = " ".join([candidate.name] + candidate.categories)
    if brief.avoid and _mentions(blob, brief.avoid):
        return None
    km = km_between(previous, (candidate.lat, candidate.lng)) if previous else None
    parts = Parts(
        interest=settings.SCORE_W_INTEREST * interest_match(candidate, slot, brief),
        confidence=settings.SCORE_W_CONFIDENCE * (candidate.confidence if candidate.confidence is not None else 0.5),
        guides=settings.SCORE_W_GUIDES * math.log1p(candidate.guide_mentions),
        local=settings.SCORE_W_LOCAL * candidate.trending,
        price=settings.SCORE_W_PRICE * price_fit(candidate, slot, brief.city, budget),
        distance=-settings.SCORE_W_DISTANCE_PER_KM * km if km is not None else 0.0,
        must_include=settings.SCORE_MUST_INCLUDE_BOOST if brief.must_include and _mentions(candidate.name, brief.must_include) else 0.0,
    )
    return Scored(candidate, parts.total, parts, km_from_previous=round(km, 2) if km is not None else None)


def rank_slot(candidates: Sequence[PlaceCandidate], slot: Slot, brief: Brief, *, previous=None, budget=None,
              exclude: Sequence[int] = (), category_counts: Optional[Dict[str, int]] = None, top: int = TOP_N) -> List[Scored]:
    """The best `top` for a Slot, best first. Places in `exclude` are left out; a category already picked twice goes last."""
    counts = category_counts or {}
    scored = [s for c in candidates if c.place_id not in exclude and (s := score(c, slot, brief, previous=previous, budget=budget))]
    scored = [s for s in scored if s.parts.interest > 0 or s.parts.must_include > 0]

    def key(s: Scored):
        primary = s.candidate.categories[0] if s.candidate.categories else None
        crowded = primary is not None and counts.get(primary, 0) >= MAX_SAME_CATEGORY
        return (crowded, -s.score, s.candidate.place_id)

    ranked = sorted(scored, key=key)[:top]
    for s in ranked:
        primary = s.candidate.categories[0] if s.candidate.categories else None
        if primary and counts.get(primary, 0) >= MAX_SAME_CATEGORY:
            s.notes.append("category_crowded")
    return ranked


def rank_plan(slots: Sequence[Slot], candidates: Dict[int, List[PlaceCandidate]], brief: Brief, top: int = TOP_N) -> Dict[int, List[Scored]]:
    """
    Every Slot's top candidates, in time order: distance is from the previous
    Slot's best place, an earlier Slot's best place is kept out of the top
    `top` (it only follows them, as a fallback the validator can use if that
    earlier Stop is dropped), and a primary category already picked twice goes
    to the back. Lists may still share other places (lunch and dinner draw on
    the same restaurants); compose (#98) and the validator (#99) keep the final
    Stops all different.
    """
    budgets = slot_budgets(slots, brief.budget_per_person())
    used: set = set()
    counts: Dict[str, int] = {}
    previous: Optional[Tuple[float, float]] = None
    out: Dict[int, List[Scored]] = {}
    for index, slot in enumerate(slots):
        ranked = rank_slot(candidates.get(index, []), slot, brief, previous=previous, budget=budgets[index],
                           exclude=tuple(used), category_counts=counts, top=top)
        held_back = [c for c in candidates.get(index, []) if c.place_id in used]
        fallbacks = rank_slot(held_back, slot, brief, previous=previous, budget=budgets[index], top=FALLBACKS) if held_back else []
        for fallback in fallbacks:
            fallback.notes.append("earlier_best")
        out[index] = ranked + fallbacks
        if ranked:
            best = ranked[0].candidate
            used.add(best.place_id)
            previous = (best.lat, best.lng)
            if best.categories:
                counts[best.categories[0]] = counts.get(best.categories[0], 0) + 1
        log.debug("slot ranked", extra={"slot": index, "kind": slot.kind, "top": [
            {"place_id": s.candidate.place_id, "score": s.score, "parts": asdict(s.parts)} for s in ranked]})
    return out


def bayes(rating: float, reviews: int) -> float:
    m, c = settings.BAYES_PRIOR_RATING, settings.BAYES_PRIOR_REVIEWS
    return (c * m + rating * reviews) / (c + reviews)


def post_check(live: LiveDetails) -> str:
    """After the live check: "ok", "rating_low" (swap it) or "unconfirmed" (keep it, with a badge)."""
    if not live.confirmed:
        return "unconfirmed"
    if live.rating is None or not live.user_rating_count:
        return "ok"  # no reviews yet: nothing says it's bad
    return "rating_low" if bayes(live.rating, live.user_rating_count) < settings.MIN_BAYES else "ok"
