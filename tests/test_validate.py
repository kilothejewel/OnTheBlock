"""Validate and repair (#99): each rule passes and fails, and repair ends in a Plan that fits, with notes."""

from datetime import date, datetime, timezone

import pytest

import app.schemas.brief as brief_module
from app.schemas.brief import Brief
from app.services import compose as compose_module
from app.services.compose import compose
from app.services.costs import UNKNOWN, Cost
from app.services.llm import LLMChain, RulesLLMClient
from app.services.retrieval import LiveDetails, PlaceCandidate
from app.services.scoring import Parts, Scored
from app.services.skeleton import Slot
from app.services.validate import (
    check_after_sunset, check_budget, check_closed, check_duplicate, check_interests, check_night_area, check_rating,
    check_too_far, check_wrong_match, validate,
)

DAY = date(2026, 12, 3)  # a Thursday; sunset in Cape Town is about 19:50
RULES = LLMChain([RulesLLMClient()])
ALWAYS_OPEN = {"periods": [{"open": {"day": 0, "hour": 0, "minute": 0}}]}
WEEKDAYS_9_TO_5 = {"periods": [{"open": {"day": d, "hour": 9, "minute": 0}, "close": {"day": d, "hour": 17, "minute": 0}} for d in range(1, 6)]}

PRICES: dict = {}


@pytest.fixture(autouse=True)
def fixed(monkeypatch):
    monkeypatch.setattr(brief_module, "utc_now", lambda: datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc))
    PRICES.clear()

    def fake_estimate(fields, kind, city):
        band = PRICES.get(fields["name"])
        return Cost(band[0], band[1], "test") if band else UNKNOWN

    monkeypatch.setattr(compose_module, "estimate_stop", fake_estimate)


class FakeLive:
    """Live checks from a dict by place name; anything not listed is confirmed, open all day, 4.5 from 500 reviews."""

    def __init__(self, details=None):
        self.details, self.calls = details or {}, []

    async def check(self, candidate):
        self.calls.append(candidate.name)
        return self.details.get(candidate.name) or LiveDetails(confirmed=True, rating=4.5, user_rating_count=500, opening_hours=ALWAYS_OPEN)


def brief(**fields):
    base = {"city": "cape-town", "date": DAY, "mode": "full_day", "budget_amount": 1000, "budget_basis": "per_person",
            "interests": [{"interest": "nature", "weight": 1.0}, {"interest": "clubbing", "weight": 0.8}]}
    return Brief.model_validate(base | fields)


def slot(kind, interest, start, end, required=True, outdoor=False):
    at = lambda h, m=0: datetime(2026, 12, 3, h, m) if h < 24 else datetime(2026, 12, 4, h - 24, m)  # noqa: E731
    return Slot(kind, interest, at(*start), at(*end), outdoor=outdoor, required=required)


_ids = iter(range(1, 10_000))
WATERFRONT = (-33.9060, 18.4195)


def place(name, interests=("nature",), area="va-waterfront", where=WATERFRONT, price=None, google=True):
    if price is not None:
        PRICES[name] = price
    return PlaceCandidate(place_id=next(_ids), google_place_id=f"ChIJ{name}" if google else None, name=name,
                          lat=where[0], lng=where[1], area_id=area, categories=[], interests=list(interests), confidence=0.9)


def ranked(*places):
    return [Scored(p, 10 - n, Parts(interest=10 - n)) for n, p in enumerate(places)]


async def make(slots, by_slot, b=None):
    b = b or brief()
    return await compose(slots, {i: ranked(*ps) for i, ps in enumerate(by_slot)}, b, llm=RULES), b


HIKE = slot("activity", "nature", (9,), (12,), outdoor=True)
LUNCH = slot("lunch", None, (13,), (14, 30))
CLUB = slot("nightlife", "clubbing", (22,), (25,), required=False)


# ---------------------------------------------------------------- each check, passing and failing


async def test_duplicate():
    park = place("Green Point Park", price=(0, 0))
    plan, b = await make([HIKE, LUNCH], [[park], [place("Lunch Spot", ("food",))]])
    assert check_duplicate(plan, b) == []
    plan.stops[1].scored = plan.stops[0].scored
    assert [i.code for i in check_duplicate(plan, b)] == ["duplicate"]


async def test_wrong_match_and_closed_for_good():
    plan, b = await make([HIKE], [[place("Park")]])
    plan.stops[0].live = LiveDetails(confirmed=True, opening_hours=ALWAYS_OPEN)
    assert check_wrong_match(plan, b) == [] and check_closed(plan, b) == []
    plan.stops[0].live = LiveDetails(confirmed=False, reason="wrong_match")
    assert [i.code for i in check_wrong_match(plan, b)] == ["wrong_match"]
    plan.stops[0].live = LiveDetails(confirmed=False, reason="closed")
    assert [i.code for i in check_closed(plan, b)] == ["closed"]


async def test_closed_at_the_slots_time_and_unknown_hours_are_not_a_failure():
    plan, b = await make([slot("activity", "nature", (16,), (18,))], [[place("Museum")]])
    plan.stops[0].live = LiveDetails(confirmed=True, opening_hours=WEEKDAYS_9_TO_5)
    assert check_closed(plan, b) == []  # 16:00 for 60 minutes ends at closing time: fine
    plan, b = await make([slot("activity", "nature", (16, 30), (18,))], [[place("Museum")]])
    plan.stops[0].live = LiveDetails(confirmed=True, opening_hours=WEEKDAYS_9_TO_5)  # 16:30 + 60 min runs past 17:00
    assert [i.code for i in check_closed(plan, b)] == ["closed"]
    plan.stops[0].live = LiveDetails(confirmed=True, opening_hours=None)
    assert check_closed(plan, b) == []
    plan.stops[0].live = LiveDetails(confirmed=False, reason="quota")
    assert check_closed(plan, b) == []


async def test_rating():
    plan, b = await make([HIKE], [[place("Park")]])
    plan.stops[0].live = LiveDetails(confirmed=True, rating=4.6, user_rating_count=4000)
    assert check_rating(plan, b) == []
    plan.stops[0].live = LiveDetails(confirmed=True, rating=3.4, user_rating_count=400)
    assert [i.code for i in check_rating(plan, b)] == ["rating_low"]


async def test_night_area():
    plan, b = await make([CLUB], [[place("Waterfront Club", ("clubbing",), area="va-waterfront")]])
    assert check_night_area(plan, b) == []
    plan, b = await make([CLUB], [[place("Long Street Club", ("clubbing",), area="city-bowl")]])
    assert [i.code for i in check_night_area(plan, b)] == ["night_area"]
    plan, b = await make([CLUB], [[place("Unknown Club", ("clubbing",), area=None)]])
    assert [i.code for i in check_night_area(plan, b)] == ["night_area"]


async def test_too_far():
    near = place("Lunch Near", ("food",), where=(-33.9070, 18.4200))
    plan, b = await make([HIKE, LUNCH], [[place("Park")], [near]])
    assert check_too_far(plan, b) == []
    far = place("Lunch In Simon's Town", ("food",), where=(-34.1920, 18.4330), area=None)
    plan, b = await make([HIKE, LUNCH], [[place("Park")], [far]])
    assert [(i.code, i.stop) for i in check_too_far(plan, b)] == [("too_far", 1)]


async def test_waiting_for_a_ride_does_not_make_a_place_too_far():
    """City Bowl to Kirstenbosch is about 22 min by car; the 5 min e-hailing pickup isn't distance."""
    bowl = place("Breakfast In Gardens", ("food",), area="city-bowl", where=(-33.9237, 18.4210))
    garden = place("Kirstenbosch", area="kirstenbosch", where=(-33.9856, 18.4301))
    plan, b = await make([LUNCH, HIKE], [[bowl], [garden]])
    assert plan.legs[0].mode == "e_hailing" and plan.legs[0].minutes > 25
    assert check_too_far(plan, b) == []


async def test_after_sunset():
    plan, b = await make([HIKE], [[place("Park")]])
    assert check_after_sunset(plan, b) == []
    late_hike = slot("activity", "nature", (17,), (19, 30), outdoor=True)
    plan, b = await make([late_hike], [[place("Park")]])
    assert [i.code for i in check_after_sunset(plan, b)] == ["after_sunset"]


async def test_budget():
    plan, b = await make([HIKE, LUNCH], [[place("Park", price=(0, 0))], [place("Lunch", ("food",), price=(150, 250))]])
    assert check_budget(plan, b) == []
    assert [i.code for i in check_budget(plan, brief(budget_amount=200))] == ["over_budget"]
    assert check_budget(plan, brief(budget_amount=None)) == []
    # Σ min must leave some room: R150 minimum on a R170 budget is too tight.
    assert [i.code for i in check_budget(plan, brief(budget_amount=260))] == []
    assert [i.code for i in check_budget(plan, brief(budget_amount=170))] == ["over_budget"]


async def test_a_zero_budget_allows_only_free_stops():
    plan, b = await make([HIKE, LUNCH], [[place("Park", price=(0, 0))], [place("Lunch", ("food",), price=(50, 80))]], brief(budget_amount=0))
    assert [(i.code, i.stop) for i in check_budget(plan, b)] == [("over_budget", 1)]


async def test_interest_missing():
    plan, b = await make([HIKE, CLUB], [[place("Park")], [place("Club", ("clubbing",))]])
    assert check_interests(plan, b) == []
    plan, b = await make([HIKE], [[place("Park")]])
    assert [(i.code, i.detail) for i in check_interests(plan, b)] == [("interest_missing", "clubbing")]


# ---------------------------------------------------------------- repair


async def test_golden_r1000_brief_with_a_forced_r600_club_ends_within_budget():
    slots = [HIKE, LUNCH, slot("dinner", None, (19,), (21,)), CLUB]
    plan, b = await make(slots, [
        [place("Lion's Head", price=(0, 0))],
        [place("Kloof Street House", ("food",), price=(150, 250))],
        [place("Harbour House", ("food",), price=(250, 350))],
        [place("Pricey Club", ("clubbing",), price=(450, 600)), place("Local Club", ("clubbing",), price=(100, 150))],
    ])
    assert [i.code for i in check_budget(plan, b)] == ["over_budget"]  # R1,200 at most

    result = await validate(plan, b, live=FakeLive(), llm=RULES)

    assert result.ok, result.issues
    assert [s.place.name for s in result.plan.stops][-1] == "Local Club"
    assert check_budget(result.plan, b) == [] and result.swaps == 1


async def test_a_closed_stop_is_swapped_for_the_next_best_and_its_swap_is_live_checked():
    live = FakeLive({"Closed Cafe": LiveDetails(confirmed=True, rating=4.5, user_rating_count=100, opening_hours=WEEKDAYS_9_TO_5)})
    late_lunch = slot("lunch", None, (17,), (18, 30))
    plan, b = await make([late_lunch], [[place("Closed Cafe", ("food",)), place("Open Cafe", ("food",))]])
    result = await validate(plan, b, live=live, llm=RULES)
    assert [s.place.name for s in result.plan.stops] == ["Open Cafe"]
    assert live.calls == ["Closed Cafe", "Open Cafe"] and result.ok


async def test_a_slot_that_runs_out_is_dropped_with_a_plain_note():
    low = LiveDetails(confirmed=True, rating=3.0, user_rating_count=900, opening_hours=ALWAYS_OPEN)
    plan, b = await make([HIKE, LUNCH], [[place("Park")], [place("Bad Lunch", ("food",)), place("Worse Lunch", ("food",))]],
                         brief(interests=[{"interest": "nature", "weight": 1.0}]))
    result = await validate(plan, b, live=FakeLive({"Bad Lunch": low, "Worse Lunch": low}), llm=RULES)
    assert [s.place.name for s in result.plan.stops] == ["Park"]
    assert result.notes == ["We left out lunch at 13:00: none of the places we found are well rated enough."]
    assert result.dropped == [1] and result.plan.legs == []


async def test_unconfirmed_stops_stay_with_badges_and_never_fail():
    plan, b = await make([HIKE], [[place("Park")]])
    result = await validate(plan, b, live=FakeLive({"Park": LiveDetails(confirmed=False, reason="quota")}), llm=RULES)
    assert result.ok and result.plan.stops[0].badges == ["not confirmed", "price not confirmed"]


async def test_over_budget_drops_the_lowest_weight_optional_slot_when_nothing_is_cheaper():
    slots = [HIKE, LUNCH, CLUB]
    plan, b = await make(slots, [[place("Park", price=(0, 0))], [place("Lunch", ("food",), price=(200, 300))],
                                 [place("Club", ("clubbing",), price=(500, 800))]])
    result = await validate(plan, b, live=FakeLive(), llm=RULES)
    assert [s.place.name for s in result.plan.stops] == ["Park", "Lunch"]
    assert result.notes == ["We left out the night out at 22:00: it didn't fit your budget.",
                            "We couldn't find a good clubbing spot for this Plan."]  # clubbing is gone, and it says so
    assert result.ok


async def test_a_zero_budget_swaps_to_free_places():
    b = brief(budget_amount=0)
    plan, _ = await make([HIKE], [[place("Paid Garden", price=(50, 80)), place("Free Beach", price=(0, 0))]], b)
    result = await validate(plan, b, live=FakeLive(), llm=RULES)
    assert [s.place.name for s in result.plan.stops] == ["Free Beach"] and result.ok


async def test_repair_stops_after_the_swap_limit():
    low = LiveDetails(confirmed=True, rating=2.0, user_rating_count=900, opening_hours=ALWAYS_OPEN)
    names = [f"Cafe {n}" for n in range(5)]
    plan, b = await make([LUNCH], [[place(n, ("food",)) for n in names]])
    result = await validate(plan, b, live=FakeLive({n: low for n in names}), llm=RULES, max_swaps=2)
    assert result.swaps == 2 and not result.ok


async def test_only_the_first_swap_may_use_the_llm():
    from app.services.llm import FakeLLMClient

    calls = []

    class Counting(LLMChain):
        async def compose_plan(self, *args, **kwargs):
            calls.append(1)
            return await super().compose_plan(*args, **kwargs)

    class AllowAll:
        def take(self, *a, **k):
            return True

    low = LiveDetails(confirmed=True, rating=2.0, user_rating_count=900, opening_hours=ALWAYS_OPEN)
    names = [f"Cafe {n}" for n in range(4)]
    plan, b = await make([LUNCH], [[place(n, ("food",)) for n in names]])
    model = Counting([FakeLLMClient("gemini", compose=["rate_limited"])], quota=AllowAll())
    await validate(plan, b, live=FakeLive({n: low for n in names[:3]}), llm=model)
    assert calls == [1]
