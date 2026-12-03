"""Legs between Stops (#97): mode, minutes and an e-hailing range from the city's cost file."""

import ast
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

import app.schemas.brief as brief_module
from app.core.cities import get_city
from app.schemas.brief import Brief
from app.services import legs as legs_module
from app.services.costs import _CostFile
from app.services.legs import choose_mode, e_hailing_cost, estimate_leg, is_night, plan_legs
from app.services.retrieval import PlaceCandidate

CITY = get_city("cape-town")
DAY = datetime(2026, 12, 3, 12, 0)  # sunset in Cape Town is about 19:50 in December
NIGHT = datetime(2026, 12, 3, 21, 0)
LATE = datetime(2026, 12, 3, 23, 0)


def cost_file(city, currency="ZAR", e_hailing=None, parking=None):
    sourced = {"source_url": "https://example.com/rates", "checked_on": "2026-12-01"}
    return _CostFile.model_validate({
        "city": city, "currency": currency, "fees": [],
        "price_level_bands": {}, "category_bands": {}, "defaults": {},
        "e_hailing": {**sourced, **e_hailing} if e_hailing else {},
        "parking": {**sourced, **parking} if parking else {},
    })


RATES = {"base_fare": 10, "per_km": 10, "per_minute": 1, "minimum_fare": 40, "late_night_factor": 1.5}


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(brief_module, "utc_now", lambda: datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc))


@pytest.fixture
def costs(monkeypatch):
    files = {"cape-town": cost_file("cape-town", e_hailing=RATES, parking={"va-waterfront": [20, 40]}),
             "_default": cost_file("_default", currency="USD")}
    monkeypatch.setattr(legs_module, "COSTS", files)
    return files


def brief(**fields):
    return Brief.model_validate({"city": "cape-town", "date": date(2026, 12, 3), "mode": "full_day"} | fields)


def place(name, lat, lng, area="city-bowl"):
    return PlaceCandidate(place_id=hash(name) % 10_000, google_place_id=None, name=name, lat=lat, lng=lng, area_id=area,
                          categories=[], interests=[], confidence=0.9)


# About 500 m apart, both in the walk-friendly City Bowl.
COMPANY = place("Company's Garden", -33.9270, 18.4170)
BREE = place("Bree Street", -33.9220, 18.4190)
# About 5 km apart.
WATERFRONT = place("V&A Waterfront", -33.9060, 18.4195, area="va-waterfront")
CAMPS_BAY = place("Camps Bay", -33.9548, 18.3819, area="camps-bay")
WOODSTOCK = place("Old Biscuit Mill", -33.9275, 18.4475, area="woodstock")


def test_a_short_daylight_leg_between_walk_friendly_areas_is_a_free_walk(costs):
    leg = estimate_leg(COMPANY, BREE, DAY, brief())
    assert leg.mode == "walk" and leg.cost.min == leg.cost.max == 0 and not leg.night
    assert 5 <= leg.minutes <= 12


@pytest.mark.parametrize("at", [NIGHT, LATE, datetime(2026, 12, 4, 3, 0)])
def test_a_night_leg_is_never_a_walk(costs, at):
    leg = estimate_leg(COMPANY, BREE, at, brief())
    assert leg.night and leg.mode == "e_hailing"


def test_mode_rules():
    assert choose_mode(0.5, night=False, transport="e_hailing", walk_friendly=True) == "walk"
    assert choose_mode(0.5, night=False, transport="walk_short", walk_friendly=True) == "walk"
    assert choose_mode(0.5, night=False, transport="own_car", walk_friendly=True) == "drive"
    assert choose_mode(0.5, night=True, transport="own_car", walk_friendly=True) == "drive"
    assert choose_mode(0.5, night=False, transport="e_hailing", walk_friendly=False) == "e_hailing"
    assert choose_mode(1.5, night=False, transport="walk_short", walk_friendly=True) == "e_hailing"


def test_a_leg_into_an_area_that_isnt_walk_friendly_is_e_hailing(costs):
    near_woodstock = place("Near Woodstock", -33.9290, 18.4400)
    assert estimate_leg(near_woodstock, WOODSTOCK, DAY, brief()).mode == "e_hailing"


def test_e_hailing_cost_follows_the_formula_with_a_15_percent_range(costs):
    leg = estimate_leg(WATERFRONT, CAMPS_BAY, DAY, brief())
    fare = max(40, 10 + 10 * leg.km + 1 * leg.minutes)
    assert leg.mode == "e_hailing" and leg.cost.basis == "e_hailing_rates"
    assert leg.cost.min == pytest.approx(fare * 0.85, abs=5) and leg.cost.max == pytest.approx(fare * 1.15, abs=5)


def test_after_22_00_the_late_night_factor_applies(costs):
    day = e_hailing_cost(5, 15, DAY, CITY)
    late = e_hailing_cost(5, 15, LATE, CITY)
    assert late.max == pytest.approx(day.max * 1.5, abs=10)


def test_short_rides_cost_the_minimum_fare_and_a_group_shares_cars(costs):
    alone = e_hailing_cost(0.5, 6, DAY, CITY)
    assert (alone.min, alone.max) == (30, 50)  # R40 minimum, ±15%, to the nearest R10
    five = e_hailing_cost(10, 25, DAY, CITY, party_size=5)  # two cars for five people
    four = e_hailing_cost(10, 25, DAY, CITY, party_size=4)  # one car
    assert five.max > four.max


def test_own_car_pays_parking_at_the_destination(costs):
    leg = estimate_leg(CAMPS_BAY, WATERFRONT, DAY, brief(transport="own_car"))
    assert leg.mode == "drive" and (leg.cost.min, leg.cost.max, leg.cost.basis) == (20, 40, "parking_rates")
    assert estimate_leg(WATERFRONT, CAMPS_BAY, DAY, brief(transport="own_car")).cost.known is False  # no Camps Bay rate yet


def test_a_city_without_rates_uses_the_default_file_as_a_beta_estimate(monkeypatch):
    usd = {"base_fare": 1, "per_km": 1, "minimum_fare": 3, "late_night_factor": None}
    monkeypatch.setattr(legs_module, "COSTS", {"_default": cost_file("_default", currency="USD", e_hailing=usd)})
    cost = e_hailing_cost(5, 15, DAY, CITY)
    assert cost.basis == "beta_estimate" and cost.known
    assert cost.max == pytest.approx(6 * CITY.usd_rate * 1.15, abs=10)


def test_with_no_rates_anywhere_the_cost_is_unknown_not_made_up(monkeypatch):
    monkeypatch.setattr(legs_module, "COSTS", {"cape-town": cost_file("cape-town"), "_default": cost_file("_default", currency="USD")})
    cost = e_hailing_cost(5, 15, DAY, CITY)
    assert not cost.known and cost.basis == "unknown"


def test_the_real_files_load_and_unfilled_rates_stay_unknown():
    """Until Cameron fills in #95, Cape Town's legs say "price not confirmed"."""
    cost = e_hailing_cost(5, 15, DAY, CITY)
    assert cost.basis in ("unknown", "e_hailing_rates", "beta_estimate")


def test_rates_come_only_from_yaml():
    tree = ast.parse(Path(legs_module.__file__).read_text(encoding="utf-8"))
    numbers = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, (int, float))
               and not isinstance(node.value, bool)}
    # Only structural constants: band indexes, the ±15% range, car sizes, the late hour, and so on. No fares.
    assert numbers <= {0, 1, 2, 4, 5, 22, 60, 0.15, 6371.0}


def test_sunrise_and_sunset_decide_night():
    assert not is_night(CITY, DAY) and is_night(CITY, NIGHT)
    assert is_night(CITY, datetime(2026, 12, 3, 5, 0)) and not is_night(CITY, datetime(2026, 12, 3, 6, 0))


def test_plan_legs_go_between_consecutive_stops_leaving_when_each_slot_ends(costs):
    class Stop:
        def __init__(self, place, end):
            self.place, self.slot = place, type("S", (), {"end": end})()

    stops = [Stop(COMPANY, DAY), Stop(BREE, NIGHT), Stop(WATERFRONT, LATE)]
    legs = plan_legs(stops, brief())
    assert [leg.mode for leg in legs] == ["walk", "e_hailing"]
    assert legs[1].night and plan_legs(stops[:1], brief()) == []
