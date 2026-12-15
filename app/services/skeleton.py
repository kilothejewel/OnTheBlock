"""
The day's skeleton (#92): which Slots a Plan has and when, from the Brief's
Mode, Interests, pace and time window, and the day's sunset. Pure code: no
LLM, no network. Retrieval (#93) then fills each Slot with real Places.

    slots = build_skeleton(brief, sunset=sunset(city, brief.date))

How a skeleton is built:

1. Fixed Slots for the Mode: meals at their usual times and, when the Brief
   wants it, nightlife from 21:30 (never earlier). Breakfast only when the
   day starts by 10:30.
     Day       09:00-18:00  breakfast or coffee, lunch
     Night     19:00-late   dinner, drinks, nightlife
     Full day  09:00-late   lunch, dinner around sunset, nightlife
2. Activity Slots fill the daytime gaps between them (an hour or more).
   `pace` changes the count only when the Brief sets it: packed splits the
   longest gap, relaxed drops the shortest activity (never the last one).
3. Activity Interests go to activity Slots by weight. Every Interest gets one
   before any gets two (a meal it already fills counts as one); only a
   high-weight Interest takes a second Slot.
   Among the possible placements, the one that best fits each Interest's
   time of day and keeps outdoor ones in daylight wins.
4. Outdoor Slots end at least 60 minutes before sunset; one that ends up
   shorter than an hour is dropped.
5. The Brief's start_time and end_time trim everything; a Slot cut shorter
   than its minimum is dropped.

Times are naive datetimes on the city's clock, so a night that runs past
midnight stays in order.
"""

from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from itertools import permutations
from typing import List, Literal, Optional, Sequence, Tuple

from app.schemas.brief import Brief
from app.services.interests import INTERESTS

Kind = Literal["breakfast", "activity", "lunch", "dinner", "drinks", "nightlife"]

HIGH_WEIGHT = 0.7  # an Interest at least this strong may take a second activity Slot
SUNSET_MARGIN = timedelta(minutes=60)  # outdoor Slots end this long before sunset
NIGHTLIFE_FROM = time(21, 30)
DAYTIME_UNTIL = time(18, 0)  # activity Slots only fill gaps that start before this
LUNCH_AT = time(12, 30)
BREAKFAST_UNTIL = time(10, 30)  # a day that starts later has no breakfast Slot
DEFAULT_SUNSET = time(18, 30)  # only when no sunset is passed in

MINUTES = {"breakfast": 45, "activity": 60, "lunch": 45, "dinner": 60, "drinks": 45, "nightlife": 90}
LENGTH = {"breakfast": 60, "lunch": 75, "dinner": 90, "drinks": 90}  # usual length of the fixed Slots

# The parts of the day each Interest's time_of_day covers (interests.yaml).
PARTS = {
    "morning": (time(0, 0), time(12, 0)),
    "afternoon": (time(12, 0), time(17, 0)),
    "evening": (time(17, 0), time(21, 30)),
    "late_night": (time(21, 30), time(23, 59, 59)),
}


@dataclass(frozen=True)
class Slot:
    kind: Kind
    interest: Optional[str]  # the Interest it serves; None for a plain meal
    start: datetime
    end: datetime
    outdoor: bool
    required: bool  # the validator (#99) may drop a Slot that isn't

    @property
    def minutes(self) -> int:
        return int((self.end - self.start).total_seconds() // 60)


def _at(day: date, at: time, after: Optional[datetime] = None) -> datetime:
    """`at` on `day`, or on the next day when that would fall before `after` (past midnight)."""
    moment = datetime.combine(day, at)
    if after is not None and moment < after:
        moment += timedelta(days=1)
    return moment


def _window(brief: Brief) -> Tuple[datetime, datetime]:
    start_t, end_t = brief.window()
    start = datetime.combine(brief.date, start_t)
    return start, _at(brief.date, end_t, after=start + timedelta(minutes=1))


def _ranked(brief: Brief, kind: str) -> List[Tuple[str, float]]:
    """The Brief's Interests that can fill this kind of Slot, strongest first (ties keep the Brief's order)."""
    found = [(i.interest, i.weight) for i in brief.interests if i.weight > 0 and kind in INTERESTS[i.interest].slot_kinds]
    return sorted(found, key=lambda pair: -pair[1])


def _top(brief: Brief, kind: str) -> Optional[str]:
    ranked = _ranked(brief, kind)
    return ranked[0][0] if ranked else None


def _fixed(brief: Brief, start: datetime, end: datetime, sunset_at: datetime) -> List[Slot]:
    """The Mode's meals and nightlife, before trimming to the window."""
    day = brief.date
    nightlife_wanted = bool(_ranked(brief, "nightlife"))
    slots: List[Slot] = []

    def add(kind: Kind, at: datetime, minutes: int, interest: Optional[str], required: bool, until: Optional[datetime] = None):
        slots.append(Slot(kind, interest, at, until or at + timedelta(minutes=minutes), False, required))

    if brief.mode == "day":
        if start.time() <= BREAKFAST_UNTIL:
            add("breakfast", start, LENGTH["breakfast"], _top(brief, "breakfast"), False)
        add("lunch", _at(day, LUNCH_AT), LENGTH["lunch"], _top(brief, "lunch"), True)
    elif brief.mode == "full_day":
        add("lunch", _at(day, LUNCH_AT), LENGTH["lunch"], _top(brief, "lunch"), True)
        # Dinner with the sunset: from 15 min before it, kept between 18:00 and 19:30.
        dinner = min(max(sunset_at - timedelta(minutes=15), _at(day, time(18, 0))), _at(day, time(19, 30)))
        add("dinner", dinner, LENGTH["dinner"], _top(brief, "dinner"), True)
        if nightlife_wanted:
            at = max(_at(day, NIGHTLIFE_FROM), dinner + timedelta(minutes=LENGTH["dinner"] + 30))
            add("nightlife", at, 0, _top(brief, "nightlife"), True, until=end)
    else:  # night
        add("dinner", start, LENGTH["dinner"], _top(brief, "dinner"), True)
        drinks = start + timedelta(minutes=LENGTH["dinner"])
        if nightlife_wanted:
            nightlife = max(_at(day, NIGHTLIFE_FROM, after=start), drinks + timedelta(minutes=LENGTH["drinks"]))
            add("drinks", drinks, 0, None, False, until=nightlife)
            add("nightlife", nightlife, 0, _top(brief, "nightlife"), True, until=end)
        else:
            add("drinks", drinks, 150, None, False)
    return slots


def _trim(slots: Sequence[Slot], start: datetime, end: datetime) -> List[Slot]:
    """Cut the Slots to the window, then to each other: a later Slot starts when the one before ends."""
    kept: List[Slot] = []
    for slot in sorted(slots, key=lambda s: s.start):
        earliest = max(start, kept[-1].end) if kept else start
        cut = replace(slot, start=max(slot.start, earliest), end=min(slot.end, end))
        if cut.minutes >= MINUTES[slot.kind]:
            kept.append(cut)
    return kept


def _gaps(fixed: Sequence[Slot], start: datetime, end: datetime, day: date) -> List[Tuple[datetime, datetime]]:
    """Daytime stretches with no fixed Slot, an hour or longer."""
    gaps, cursor = [], start
    for slot in sorted(fixed, key=lambda s: s.start):
        if slot.start > cursor:
            gaps.append((cursor, slot.start))
        cursor = max(cursor, slot.end)
    if end > cursor:
        gaps.append((cursor, end))
    daytime = _at(day, DAYTIME_UNTIL)
    return [(a, b) for a, b in gaps if a < daytime and b - a >= timedelta(minutes=MINUTES["activity"])]


def _apply_pace(brief: Brief, gaps: List[Tuple[datetime, datetime]]) -> List[Tuple[datetime, datetime]]:
    if "pace" not in brief.model_fields_set or not gaps:
        return gaps  # the templates are the normal pace
    if brief.pace == "packed":
        longest = max(gaps, key=lambda g: g[1] - g[0])
        if longest[1] - longest[0] >= timedelta(minutes=180):
            mid = longest[0] + (longest[1] - longest[0]) / 2
            gaps = [g for g in gaps if g != longest] + [(longest[0], mid), (mid, longest[1])]
    elif brief.pace == "relaxed" and len(gaps) > 1:
        shortest = min(gaps, key=lambda g: g[1] - g[0])
        gaps = [g for g in gaps if g != shortest]
    return sorted(gaps)


def _activity_interests(brief: Brief, count: int, served: Sequence[str] = ()) -> List[Tuple[Optional[str], float]]:
    """
    `count` Interests for the activity Slots: each once by weight, then
    high-weight ones again. Interests a meal already serves (coffee at
    breakfast, wine at lunch) come after the ones nothing serves yet.
    """
    ranked = _ranked(brief, "activity")
    ranked = [p for p in ranked if p[0] not in served] + [p for p in ranked if p[0] in served]
    chosen = ranked[:count]
    seconds = [pair for pair in ranked if pair[1] >= HIGH_WEIGHT]
    i = 0
    while len(chosen) < count and seconds:
        chosen.append(seconds[i % len(seconds)])
        i += 1
    chosen += [(None, 0.0)] * (count - len(chosen))  # no Interest left: a general activity
    return chosen


def _daylight_end(gap: Tuple[datetime, datetime], sunset_at: datetime) -> datetime:
    return min(gap[1], sunset_at - SUNSET_MARGIN)


def _fit(interest: Optional[str], gap: Tuple[datetime, datetime], sunset_at: datetime) -> float:
    """How well an Interest suits a stretch of the day: time of day, and daylight for outdoor ones."""
    if interest is None:
        return 0.0
    info = INTERESTS[interest]
    score = 0.0
    middle = (gap[0] + (gap[1] - gap[0]) / 2).time()
    if any(a <= middle < b for a, b in (PARTS[p] for p in info.time_of_day)):
        score += 1.0
    if info.outdoor:
        daylight = _daylight_end(gap, sunset_at) - gap[0]
        score += 2.0 if daylight >= timedelta(minutes=MINUTES["activity"]) else -5.0
    return score


def _activities(brief: Brief, gaps: List[Tuple[datetime, datetime]], sunset_at: datetime, served: Sequence[str]) -> List[Slot]:
    interests = _activity_interests(brief, len(gaps), served)
    # At most 4 activity Slots, so trying every placement is cheap; ties keep weight order.
    best = max(
        permutations(range(len(interests))),
        key=lambda order: sum(_fit(interests[k][0], gap, sunset_at) for k, gap in zip(order, gaps)),
    )
    slots = []
    for k, gap in zip(best, gaps):
        interest, weight = interests[k]
        outdoor = interest is not None and INTERESTS[interest].outdoor
        end = _daylight_end(gap, sunset_at) if outdoor else gap[1]
        slot = Slot("activity", interest, gap[0], end, outdoor, required=weight >= HIGH_WEIGHT)
        if slot.minutes >= MINUTES["activity"]:
            slots.append(slot)
    return slots


def build_skeleton(brief: Brief, sunset: Optional[time] = None) -> List[Slot]:
    """The Plan's Slots in time order. `sunset` is the city's local sunset on the Brief's date."""
    start, end = _window(brief)
    sunset_at = _at(brief.date, sunset or DEFAULT_SUNSET)
    fixed = _trim(_fixed(brief, start, end, sunset_at), start, end)
    gaps = _apply_pace(brief, _gaps(fixed, start, end, brief.date))
    served = [slot.interest for slot in fixed if slot.interest]
    return sorted(fixed + _activities(brief, gaps, sunset_at, served), key=lambda s: s.start)
