"""Scoring candidates (#94)."""

from datetime import date, datetime, timezone

import pytest

import app.schemas.brief as brief_module
from app.core.config import settings
from app.schemas.brief import Brief
from app.services.retrieval import LiveDetails, PlaceCandidate
from app.services.scoring import (
    MAX_SAME_CATEGORY, bayes, km_between, post_check, rank_plan, rank_slot, score, slot_budgets,
)
from app.services.skeleton import Slot

TODAY = date(2026, 12, 3)
TOWN = (-33.9249, 18.4241)
KM_EAST = 1 / (111.32 * 0.829)  # one km of longitude at Cape Town's latitude


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(brief_module, "utc_now", lambda: datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc))


def brief(**fields):
    return Brief.model_validate({"city": "cape-town", "date": TODAY, "mode": "full_day"} | fields)


def slot(kind="activity", interest="nature"):
    start = datetime(2026, 12, 3, 9, 0)
    return Slot(kind, interest, start, start.replace(hour=12), outdoor=interest == "nature", required=True)


_ids = iter(range(1, 10_000))


def place(name, interests=("nature",), categories=("park",), lat=TOWN[0], lng=TOWN[1], confidence=0.8, **extra):
    return PlaceCandidate(place_id=next(_ids), google_place_id=f"ChIJ{name}", name=name, lat=lat, lng=lng, area_id=None,
                          categories=list(categories), interests=list(interests), confidence=confidence, **extra)


def test_a_strong_category_match_beats_a_weak_one_a_km_closer():
    b = brief(interests=[{"interest": "nature", "weight": 1.0}])
    strong = place("Botanical", categories=("botanical_garden",), lng=TOWN[1] + 2 * KM_EAST)
    weak = place("Rooftop Garden Bar", categories=("bar",), lng=TOWN[1] + KM_EAST)  # tagged nature, but a bar first

    ranked = rank_slot([weak, strong], slot(), b, previous=TOWN)

    assert [s.candidate.name for s in ranked] == ["Botanical", "Rooftop Garden Bar"]
    assert ranked[0].parts.interest > ranked[1].parts.interest
    assert ranked[0].km_from_previous == pytest.approx(2, abs=0.05)


def test_with_the_guide_term_on_a_place_in_three_guides_beats_one_in_none():
    b = brief(interests=[{"interest": "nature", "weight": 1.0}])
    known = place("Famous Park", guide_mentions=3)
    unknown = place("Quiet Park")
    ranked = rank_slot([unknown, known], slot(), b)
    assert ranked[0].candidate.name == "Famous Park" and ranked[0].parts.guides > 0


@pytest.mark.parametrize("rating, reviews, verdict, about", [
    (4.6, 4000, "ok", 4.6),
    (3.4, 400, "rating_low", 3.49),
    (5.0, 3, "ok", 4.25),  # a handful of perfect reviews counts as about 4.2
])
def test_post_check_uses_a_bayesian_rating(rating, reviews, verdict, about):
    live = LiveDetails(confirmed=True, rating=rating, user_rating_count=reviews)
    assert post_check(live) == verdict
    assert bayes(rating, reviews) == pytest.approx(about, abs=0.02)


def test_an_unconfirmed_stop_is_kept_and_one_with_no_reviews_is_fine():
    assert post_check(LiveDetails(confirmed=False, reason="quota")) == "unconfirmed"
    assert post_check(LiveDetails(confirmed=True, rating=None, user_rating_count=0)) == "ok"


def test_score_parts_are_returned_and_add_up():
    b = brief(interests=[{"interest": "nature", "weight": 1.0}])
    s = score(place("Park"), slot(), b, previous=TOWN, budget=200)
    parts = vars(s.parts)
    assert set(parts) == {"interest", "confidence", "guides", "local", "price", "distance", "must_include"}
    assert s.score == pytest.approx(sum(parts.values()), abs=1e-3)


def test_a_place_asked_for_by_name_wins_and_avoided_ones_are_left_out():
    b = brief(interests=[{"interest": "nature", "weight": 1.0}], must_include=["Lion's Head"], avoid=["zoo"])
    head = place("Lion's Head", confidence=0.3)
    park = place("Green Point Park", confidence=0.99)
    zoo = place("City Zoo", categories=("zoo",))
    ranked = rank_slot([park, zoo, head], slot(), b)
    assert [s.candidate.name for s in ranked] == ["Lion's Head", "Green Point Park"]


def test_places_that_dont_fit_the_slot_are_not_ranked():
    b = brief(interests=[{"interest": "nature", "weight": 1.0}])
    club = place("Club", interests=("clubbing",), categories=("night_club",))
    assert rank_slot([club], slot(), b) == []


def test_meals_without_an_interest_take_restaurants():
    b = brief(interests=[{"interest": "nature", "weight": 1.0}])
    eatery = place("Kloof Street House", interests=("food",), categories=("restaurant",))
    ranked = rank_slot([eatery], slot("lunch", None), b)
    assert ranked and ranked[0].parts.interest > 0


def test_rank_plan_keeps_each_best_pick_out_of_later_slots():
    b = brief(interests=[{"interest": "nature", "weight": 1.0}])
    parks = [place(f"Park {n}", confidence=0.5 + n / 100) for n in range(8)]
    slots = [slot(), slot(), slot()]

    ranked = rank_plan(slots, {i: parks for i in range(3)}, b)

    bests = [ranked[i][0].candidate.place_id for i in range(3)]
    top = {i: [s.candidate.place_id for s in ranked[i][:5]] for i in range(3)}
    assert len(set(bests)) == 3
    assert bests[0] not in top[1] and not {bests[0], bests[1]} & set(top[2])
    # They follow the top five as fallbacks, in case the earlier Stop is dropped.
    assert [s.candidate.place_id for s in ranked[2][5:]] == sorted([bests[0], bests[1]], key=lambda p: -next(
        x.score for x in ranked[2] if x.candidate.place_id == p))
    assert all("earlier_best" in s.notes for s in ranked[2][5:])


def test_lunch_and_dinner_both_get_restaurants_from_a_small_pool():
    b = brief(interests=[{"interest": "nature", "weight": 1.0}])
    two = [place("Eatery A", interests=("food",), categories=("restaurant",)),
           place("Eatery B", interests=("food",), categories=("restaurant",))]
    ranked = rank_plan([slot("lunch", None), slot("dinner", None)], {0: two, 1: two}, b)
    assert ranked[0] and ranked[1] and ranked[0][0].candidate.place_id != ranked[1][0].candidate.place_id


def test_a_category_picked_twice_goes_to_the_back():
    b = brief(interests=[{"interest": "food", "weight": 1.0}])
    meals = [slot("lunch", "food"), slot("dinner", "food"), slot("dinner", "food")]
    steak = [place(f"Steak {n}", interests=("food",), categories=("steakhouse",), confidence=0.99) for n in range(3)]
    seafood = place("Fish Place", interests=("food",), categories=("seafood_restaurant",), confidence=0.6)

    ranked = rank_plan(meals, {i: steak + [seafood] for i in range(3)}, b)

    picks = [ranked[i][0].candidate.categories[0] for i in range(3)]
    assert picks.count("steakhouse") <= MAX_SAME_CATEGORY and picks[2] == "seafood_restaurant"


def test_budget_shares_follow_the_slot_kinds():
    slots = [slot("activity", "nature"), slot("lunch", None), slot("dinner", None), slot("nightlife", "clubbing")]
    shares = slot_budgets(slots, 1000)
    assert sum(shares.values()) == pytest.approx(1000)
    assert shares[2] > shares[1] > shares[0]  # dinner > lunch > a nature walk
    assert slot_budgets(slots, None) == {i: None for i in range(4)}


def test_distance_is_counted_in_kilometres():
    assert km_between(TOWN, (TOWN[0], TOWN[1] + KM_EAST)) == pytest.approx(1, abs=0.02)
    assert settings.SCORE_W_DISTANCE_PER_KM > 0
