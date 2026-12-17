"""
Validate and repair (#99): every composed Plan is checked in code before anyone sees it.

    result = await validate(plan, brief, live=LiveChecks(db, pool))

Each rule is its own function returning Issues with a code:

    duplicate         no place twice
    wrong_match       the live check says the catalogue's Google ID is someone else (#93)
    closed            open from the Slot's start for at least 60 minutes (#37); unknown hours → a badge
    rating_low        Bayesian rating ≥ OTB_MIN_BAYES (#94); unconfirmed → a badge
    night_area        Stops after dark in Areas marked night_safe (#35)
    too_far           a leg ≤ 25 min by car or e-hailing, ≤ 15 min on foot (#97)
    after_sunset      outdoor nature ends an hour before sunset (#92)
    over_budget       Σ max (Stops + legs) ≤ budget and Σ min ≤ 85% of it; budget 0 → free Stops, no e-hailing
    interest_missing  every Interest weighted ≥ 0.6 has a Stop (a note, not something a swap can fix)

Repair is deterministic, at most OTB_MAX_REPAIR_SWAPS swaps: the failing
Stop is swapped for the next-best candidate in its Slot (by score, from the
top five #94 kept). For over_budget, the most expensive Stop with a cheaper
alternative goes first (free places first when the budget is 0), then the
lowest-weight optional Slot is dropped. A Slot that runs out of candidates is
dropped with a note in plain words. The first swap may get copy from the LLM
(one compose retry); later swaps use the rules template. Each new place costs
one live check until OTB_LIVE_CHECKS_PER_PLAN is reached; after that it stays
unconfirmed, with a badge. Never Demo data.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Dict, List, Optional, Sequence, Set

from app.core.cities import get_city
from app.core.config import settings
from app.schemas.brief import Brief
from app.services.areas import areas_for
from app.services.compose import ComposedPlan, PlanStop, compose, stop_cost
from app.services.hours import HOURS_NOT_CONFIRMED, is_open
from app.services.legs import is_night, plan_legs
from app.services.llm import LLMChain, RulesLLMClient
from app.services.llm import llm as default_llm
from app.services.retrieval import LiveDetails
from app.services.scoring import Scored, km_between, post_check
from app.services.sun import sunset

log = logging.getLogger(__name__)

OPEN_FOR_MINUTES = 60
MAX_CAR_MINUTES = 25
MAX_WALK_MINUTES = 15
SUNSET_MARGIN = timedelta(minutes=60)
MIN_SHARE_OF_BUDGET = 0.85
KEY_INTEREST_WEIGHT = 0.6

NOT_CONFIRMED = "not confirmed"
PRICE_NOT_CONFIRMED = "price not confirmed"

# Which problem repair deals with first: the ones that make a Stop wrong, then the ones that make the day wrong.
PRIORITY = ("duplicate", "wrong_match", "closed", "rating_low", "night_area", "after_sunset", "too_far", "over_budget")

KIND_WORDS = {"breakfast": "breakfast", "lunch": "lunch", "dinner": "dinner", "drinks": "drinks", "nightlife": "the night out"}
WHY_DROPPED = {
    "duplicate": "every other option was already in your Plan",
    "wrong_match": "we couldn't confirm the places we found are still there",
    "closed": "none of the places we found are open then",
    "rating_low": "none of the places we found are well rated enough",
    "night_area": "none of the places we found are in an area we'd suggest after dark",
    "after_sunset": "it would end too close to sunset",
    "too_far": "every option was too far from the rest of your day",
    "over_budget": "it didn't fit your budget",
}


@dataclass
class Issue:
    code: str
    stop: Optional[int] = None  # index into plan.stops; None for the whole Plan
    detail: str = ""


@dataclass
class Validated:
    plan: ComposedPlan
    issues: List[Issue] = field(default_factory=list)  # what's still wrong after repair
    notes: List[str] = field(default_factory=list)  # for the user, in plain words
    swaps: int = 0
    dropped: List[int] = field(default_factory=list)  # Slot indexes

    @property
    def ok(self) -> bool:
        return not any(i.code in PRIORITY for i in self.issues)


# ---------------------------------------------------------------- checks


def check_duplicate(plan: ComposedPlan, brief: Brief) -> List[Issue]:
    seen: Set[int] = set()
    issues = []
    for i, stop in enumerate(plan.stops):
        if stop.place.place_id in seen:
            issues.append(Issue("duplicate", i, stop.place.name))
        seen.add(stop.place.place_id)
    return issues


def check_wrong_match(plan: ComposedPlan, brief: Brief) -> List[Issue]:
    return [Issue("wrong_match", i) for i, s in enumerate(plan.stops) if s.live and s.live.reason == "wrong_match"]


def check_closed(plan: ComposedPlan, brief: Brief) -> List[Issue]:
    tz = get_city(brief.city).timezone
    issues = []
    for i, stop in enumerate(plan.stops):
        if not stop.live:
            continue
        if stop.live.reason == "closed":
            issues.append(Issue("closed", i, "closed for good"))
            continue
        if not stop.live.confirmed:
            continue
        minutes = min(OPEN_FOR_MINUTES, stop.slot.minutes) or OPEN_FOR_MINUTES
        if is_open(stop.live.opening_hours, stop.slot.start, minutes, tz) is False:
            issues.append(Issue("closed", i, f"closed at {stop.slot.start:%H:%M}"))
    return issues


def check_rating(plan: ComposedPlan, brief: Brief) -> List[Issue]:
    return [Issue("rating_low", i) for i, s in enumerate(plan.stops) if s.live and post_check(s.live) == "rating_low"]


def check_night_area(plan: ComposedPlan, brief: Brief) -> List[Issue]:
    city = get_city(brief.city)
    safe = {a.slug for a in areas_for(brief.city) if a.night_safe}
    return [Issue("night_area", i, s.place.area_id or "outside every Area")
            for i, s in enumerate(plan.stops) if is_night(city, s.slot.start) and s.place.area_id not in safe]


def check_too_far(plan: ComposedPlan, brief: Brief) -> List[Issue]:
    issues = []
    for i, leg in enumerate(plan.legs):
        limit = MAX_WALK_MINUTES if leg.mode == "walk" else MAX_CAR_MINUTES
        waiting = settings.LEG_PICKUP_MINUTES if leg.mode == "e_hailing" else 0  # a wait for the car isn't distance
        if leg.minutes - waiting > limit:
            issues.append(Issue("too_far", i + 1, f"{leg.minutes} min {leg.mode}"))  # the Stop the leg goes to
    return issues


def check_after_sunset(plan: ComposedPlan, brief: Brief) -> List[Issue]:
    city = get_city(brief.city)
    issues = []
    for i, stop in enumerate(plan.stops):
        if stop.slot.outdoor and stop.slot.interest == "nature":
            dusk = datetime.combine(stop.slot.end.date(), sunset(city, stop.slot.end.date())) - SUNSET_MARGIN
            if stop.slot.end > dusk:
                issues.append(Issue("after_sunset", i, f"ends {stop.slot.end:%H:%M}, sunset {dusk + SUNSET_MARGIN:%H:%M}"))
    return issues


def totals(plan: ComposedPlan):
    """Σ min and Σ max per person over Stops and legs, counting only known costs."""
    costs = [s.cost for s in plan.stops] + [leg.cost for leg in plan.legs]
    known = [c for c in costs if c.known]
    return sum(c.min for c in known), sum(c.max for c in known), len(costs) - len(known)


def check_budget(plan: ComposedPlan, brief: Brief) -> List[Issue]:
    budget = brief.budget_per_person()
    if budget is None:
        return []
    if budget == 0:
        issues = [Issue("over_budget", i, "not free") for i, s in enumerate(plan.stops) if not (s.cost.known and s.cost.max == 0)]
        issues += [Issue("over_budget", i + 1, "needs a paid ride") for i, leg in enumerate(plan.legs) if leg.mode == "e_hailing"]
        return issues
    low, high, _ = totals(plan)
    if high > budget or low > MIN_SHARE_OF_BUDGET * budget:
        return [Issue("over_budget", None, f"R{low}–R{high} for a R{budget} budget")]
    return []


def check_interests(plan: ComposedPlan, brief: Brief) -> List[Issue]:
    covered = {i for s in plan.stops for i in s.place.interests}
    return [Issue("interest_missing", None, w.interest) for w in brief.interests
            if w.weight >= KEY_INTEREST_WEIGHT and w.interest not in covered]


CHECKS: Sequence[Callable[[ComposedPlan, Brief], List[Issue]]] = (
    check_duplicate, check_wrong_match, check_closed, check_rating, check_night_area,
    check_after_sunset, check_too_far, check_budget, check_interests,
)


def run_checks(plan: ComposedPlan, brief: Brief) -> List[Issue]:
    return [issue for check in CHECKS for issue in check(plan, brief)]


# ---------------------------------------------------------------- repair


class _Repair:
    def __init__(self, plan: ComposedPlan, brief: Brief, live, llm):
        self.plan, self.brief, self.live, self.llm = plan, brief, live, llm
        self.cache: Dict[int, LiveDetails] = {}
        self.tried: Dict[int, Set[int]] = {s.slot_index: {s.place.place_id} for s in plan.stops}
        self.rejected: Set[int] = set()  # places that broke a rule (closed, low rating, …): never offered again
        self.compose_retry_used = False
        self.notes: List[str] = []
        self.dropped: List[int] = []
        self.swaps = 0

    async def check_live(self, stop: PlanStop) -> None:
        place = stop.place
        if not place.google_place_id or self.live is None:
            stop.live = LiveDetails(confirmed=False, reason="no_google_id")
        elif place.place_id in self.cache:
            stop.live = self.cache[place.place_id]
        else:
            stop.live = self.cache[place.place_id] = await self.live.check(place)
        stop.cost = stop_cost(place, stop.slot.kind, self.brief, stop.live)
        self._badges(stop)

    def _badges(self, stop: PlanStop) -> None:
        badges = []
        if not stop.live.confirmed and stop.live.reason not in ("wrong_match", "closed"):
            badges.append(NOT_CONFIRMED)
        elif is_open(stop.live.opening_hours, stop.slot.start, OPEN_FOR_MINUTES, get_city(self.brief.city).timezone) is None:
            badges.append(HOURS_NOT_CONFIRMED)
        if not stop.cost.known:
            badges.append(PRICE_NOT_CONFIRMED)
        stop.badges = badges

    def refresh(self) -> None:
        self.plan.stops.sort(key=lambda s: s.slot_index)
        self.plan.legs = plan_legs(self.plan.stops, self.brief)

    def _options(self, stop: PlanStop, retry_tried: bool = False) -> List[Scored]:
        """Other places for the Stop's Slot, best first. Ones tried before only come back for the budget."""
        used = {s.place.place_id for s in self.plan.stops if s is not stop}
        tried = self.tried.setdefault(stop.slot_index, set())
        fresh = [a for a in stop.alternatives if a.candidate.place_id not in used | self.rejected | tried]
        if not retry_tried:
            return fresh
        again = [a for a in stop.alternatives if a.candidate.place_id in tried and a.candidate.place_id not in used | self.rejected]
        return fresh + again

    def _pick(self, stop: PlanStop, options: List[Scored]) -> Scored:
        """The best option that keeps the Plan within budget; if none does, the cheapest one."""
        budget = self.brief.budget_per_person()
        if budget is None:
            return options[0]
        _, high, _ = totals(self.plan)
        current = stop.cost.max or 0

        def after(option: Scored) -> int:
            cost = self._cost(stop, option)
            return high - current + (cost.max if cost.known else 0)

        fitting = [o for o in options if after(o) <= budget]
        return fitting[0] if fitting else min(options, key=after)

    async def swap(self, stop: PlanStop, scored: Scored) -> PlanStop:
        """Put `scored` in the Stop's Slot, with copy from one LLM retry or the rules template."""
        self.tried[stop.slot_index].add(scored.candidate.place_id)
        llm = self.llm if not self.compose_retry_used else LLMChain([RulesLLMClient()])
        self.compose_retry_used = True
        one = await compose([stop.slot], {0: [scored]}, self.brief, llm=llm)
        new = one.stops[0]
        new.slot_index = stop.slot_index
        new.alternatives = [a for a in stop.alternatives if a.candidate.place_id != scored.candidate.place_id] + [stop.scored]
        self.plan.stops[self.plan.stops.index(stop)] = new
        self.swaps += 1
        await self.check_live(new)
        self.refresh()
        return new

    def drop(self, stop: PlanStop, code: str) -> None:
        what = KIND_WORDS.get(stop.slot.kind) or (stop.slot.interest or "this stop").replace("_", " ")
        self.notes.append(f"We left out {what} at {stop.slot.start:%H:%M}: {WHY_DROPPED.get(code, 'it did not fit')}.")
        self.dropped.append(stop.slot_index)
        self.plan.stops.remove(stop)
        self.refresh()

    async def fix(self, issue: Issue) -> bool:
        """One step of repair. False when nothing more can be done about this issue."""
        if issue.code == "over_budget":
            return await self.fix_budget(issue)
        if issue.stop is None or issue.stop >= len(self.plan.stops):
            return False
        if issue.code == "too_far" and issue.stop > 0:
            issue = Issue(issue.code, self._outlier(issue.stop - 1, issue.stop), issue.detail)
        stop = self.plan.stops[issue.stop]
        if issue.code == "after_sunset":  # a time problem: another place doesn't move the sunset
            self.drop(stop, issue.code)
            return True
        if issue.code in ("closed", "rating_low", "wrong_match", "night_area", "duplicate"):
            self.rejected.add(stop.place.place_id)
        options = self._options(stop)
        if options:
            await self.swap(stop, self._pick(stop, options))
        else:
            self.drop(stop, issue.code)
        return True

    async def fix_budget(self, issue: Issue) -> bool:
        free_only = self.brief.budget_per_person() == 0
        if free_only and issue.stop is not None and issue.stop < len(self.plan.stops):
            stop = self.plan.stops[issue.stop]
            free = [a for a in self._options(stop) if self._cost(stop, a).known and self._cost(stop, a).max == 0]
            if free:
                await self.swap(stop, free[0])
            else:
                self.drop(stop, "over_budget")
            return True
        # The most expensive Stop with a cheaper option goes first; free places first on a tiny budget.
        # A place the user asked for by name is kept.
        for stop in sorted(self.plan.stops, key=lambda s: -(s.cost.max or 0)):
            if not stop.cost.known or stop.cost.max == 0 or self._asked_for(stop):
                continue
            cheaper = [a for a in self._options(stop, retry_tried=True)
                       if self._cost(stop, a).known and self._cost(stop, a).max < stop.cost.max]
            if cheaper:
                if self._tiny_budget():  # free places first, then the cheapest
                    cheaper.sort(key=lambda a: (self._cost(stop, a).max, -a.score))
                await self.swap(stop, cheaper[0])
                return True
        optional = [s for s in self.plan.stops if not s.slot.required and not self._asked_for(s)]
        if optional:
            self.drop(min(optional, key=self._weight), "over_budget")
            return True
        # Still over: drop the priciest paid Stop the user didn't ask for, keeping at least one.
        paid = [s for s in self.plan.stops if s.cost.known and s.cost.max and not self._asked_for(s)]
        if paid and len(self.plan.stops) > 1:
            self.drop(max(paid, key=lambda s: (s.cost.max, -self._weight(s))), "over_budget")
            return True
        return False

    def _asked_for(self, stop: PlanStop) -> bool:
        wanted = [w.strip().lower() for w in self.brief.must_include if w.strip()]
        return any(w in stop.place.name.lower() for w in wanted)

    def _outlier(self, a: int, b: int) -> int:
        """Of a too-long leg's two ends, the Stop farther from the rest of the day: that's the one to move."""
        def spread(i: int) -> float:
            here = self.plan.stops[i].place
            others = [s.place for j, s in enumerate(self.plan.stops) if j not in (a, b)] or [self.plan.stops[b if i == a else a].place]
            return sum(km_between((here.lat, here.lng), (o.lat, o.lng)) for o in others) / len(others)
        return a if spread(a) > spread(b) else b

    def _cost(self, stop: PlanStop, scored: Scored):
        return stop_cost(scored.candidate, stop.slot.kind, self.brief)

    def _tiny_budget(self) -> bool:
        budget = self.brief.budget_per_person() or 0
        return budget <= settings.TINY_BUDGET_PER_PERSON

    def _weight(self, stop: PlanStop) -> float:
        weights = {w.interest: w.weight for w in self.brief.interests}
        return weights.get(stop.slot.interest or "", 1.0)


async def validate(plan: ComposedPlan, brief: Brief, *, live=None, llm=default_llm,
                   max_swaps: Optional[int] = None) -> Validated:
    """Check every rule, repair what a swap or a drop can fix, and say in plain words what changed."""
    repair = _Repair(plan, brief, live, llm)
    for stop in plan.stops:
        await repair.check_live(stop)
    repair.refresh()

    limit = settings.MAX_REPAIR_SWAPS if max_swaps is None else max_swaps
    stuck: Set[tuple] = set()
    while repair.swaps < limit:
        issues = [i for i in run_checks(plan, brief) if i.code in PRIORITY and (i.code, i.stop) not in stuck]
        if not issues:
            break
        issue = min(issues, key=lambda i: (PRIORITY.index(i.code), i.stop if i.stop is not None else -1))
        if not await repair.fix(issue):
            stuck.add((issue.code, issue.stop))

    remaining = run_checks(plan, brief)
    notes = list(repair.notes)
    for issue in remaining:
        if issue.code == "interest_missing":
            notes.append(f"We couldn't find a good {issue.detail.replace('_', ' ')} spot for this Plan.")
        elif issue.code == "over_budget":
            notes.append("This Plan may go over your budget: we couldn't find cheaper options that fit.")
    if plan.empty_slots:
        notes.append("We couldn't find a place for every part of your day, so we left those parts out.")
    if remaining:
        log.info("plan validated with issues", extra={"issues": [(i.code, i.stop) for i in remaining], "swaps": repair.swaps})
    return Validated(plan=plan, issues=remaining, notes=notes, swaps=repair.swaps, dropped=repair.dropped)
