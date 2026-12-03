"""The day's skeleton (#92): Slots from Mode, Interests, pace, time window and sunset."""

import random
from datetime import date, datetime, time, timedelta, timezone

import pytest

import app.schemas.brief as brief_module
from app.core.cities import get_city
from app.schemas.brief import Brief
from app.services.interests import INTERESTS
from app.services.skeleton import NIGHTLIFE_FROM, SUNSET_MARGIN, build_skeleton
from app.services.sun import sunset

JUNE_DAY = date(2027, 6, 19)  # a Saturday in Cape Town's winter
SUMMER_DAY = date(2026, 12, 12)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    # Briefs only accept dates up to 14 days ahead, so "today" follows the test's date.
    today = {"value": datetime(2026, 12, 5, 8, 0, tzinfo=timezone.utc)}
    monkeypatch.setattr(brief_module, "utc_now", lambda: today["value"])
    return today


def brief(fixed_today, day=SUMMER_DAY, **fields):
    fixed_today["value"] = datetime.combine(day - timedelta(days=1), time(8, 0), tzinfo=timezone.utc)
    return Brief.model_validate({"city": "cape-town", "date": day} | fields)


def skeleton(b):
    return build_skeleton(b, sunset=sunset(get_city(b.city), b.date))


def shape(slots):
    return [(s.kind, s.interest) for s in slots]


def interests(*pairs):
    return [{"interest": name, "weight": weight} for name, weight in pairs]


class TestSunset:
    def test_cape_town_in_june_and_december(self):
        assert time(17, 40) <= sunset(get_city("cape-town"), JUNE_DAY) <= time(17, 50)
        assert time(19, 50) <= sunset(get_city("cape-town"), date(2026, 12, 21)) <= time(20, 2)

    def test_johannesburg_sets_earlier_than_cape_town(self):
        assert sunset(get_city("johannesburg"), JUNE_DAY) < sunset(get_city("cape-town"), JUNE_DAY)


class TestTemplates:
    def test_full_day_nature_and_clubbing_is_the_worked_example(self, fixed_today):
        """R1,000, nature + clubbing, Saturday: morning nature, lunch, afternoon nature, sunset dinner, club."""
        b = brief(fixed_today, mode="full_day", interests=interests(("nature", 1.0), ("clubbing", 1.0)))

        slots = skeleton(b)

        assert shape(slots) == [
            ("activity", "nature"), ("lunch", None), ("activity", "nature"), ("dinner", None), ("nightlife", "clubbing"),
        ]
        assert [s.outdoor for s in slots] == [True, False, True, False, False]
        assert all(s.required for s in slots)

    def test_day_is_breakfast_activity_lunch_activity(self, fixed_today):
        b = brief(fixed_today, mode="day", interests=interests(("art", 1.0), ("history", 0.5)))

        slots = skeleton(b)

        assert [s.kind for s in slots] == ["breakfast", "activity", "lunch", "activity"]
        assert {s.interest for s in slots if s.kind == "activity"} == {"art", "history"}
        assert slots[0].start.time() == time(9, 0) and slots[-1].end.time() == time(18, 0)

    def test_night_with_clubbing_is_dinner_drinks_nightlife_past_midnight(self, fixed_today):
        b = brief(fixed_today, mode="night", interests=interests(("clubbing", 1.0)))

        slots = skeleton(b)

        assert shape(slots) == [("dinner", None), ("drinks", None), ("nightlife", "clubbing")]
        assert slots[-1].end == datetime.combine(b.date + timedelta(days=1), time(2, 0))

    def test_night_without_nightlife_interests_has_no_nightlife_slot(self, fixed_today):
        slots = skeleton(brief(fixed_today, mode="night"))
        assert [s.kind for s in slots] == ["dinner", "drinks"]

    def test_a_meal_interest_fills_its_meal(self, fixed_today):
        b = brief(fixed_today, mode="day", interests=interests(("coffee", 0.8), ("beach", 0.9), ("art", 0.5)))

        slots = skeleton(b)

        assert slots[0].kind == "breakfast" and slots[0].interest == "coffee"
        # coffee already has breakfast, so art gets the second activity rather than coffee
        assert sorted(s.interest for s in slots if s.kind == "activity") == ["art", "beach"]

    def test_with_no_interests_activities_are_general(self, fixed_today):
        slots = skeleton(brief(fixed_today, mode="day"))
        assert [(s.kind, s.interest) for s in slots if s.kind == "activity"] == [("activity", None)] * 2
        assert not any(s.required for s in slots if s.kind == "activity")

    def test_a_low_weight_interest_never_takes_two_slots(self, fixed_today):
        slots = skeleton(brief(fixed_today, mode="day", interests=interests(("museums", 0.4))))
        assert [s.interest for s in slots if s.kind == "activity"] == ["museums", None]


class TestRules:
    def test_in_june_no_outdoor_slot_ends_after_an_hour_before_sunset(self, fixed_today):
        b = brief(fixed_today, day=JUNE_DAY, mode="full_day", interests=interests(("nature", 1.0), ("clubbing", 1.0)))
        set_at = datetime.combine(b.date, sunset(get_city("cape-town"), b.date))

        outdoor = [s for s in skeleton(b) if s.outdoor]

        assert outdoor
        assert all(s.end <= set_at - SUNSET_MARGIN for s in outdoor)
        assert max(s.end for s in outdoor).time() <= time(16, 50)

    def test_outdoor_interests_go_to_the_stretch_with_daylight(self, fixed_today):
        # With an (artificially) early sunset the afternoon has no daylight left,
        # so the beach takes the morning even though museums weigh the same and come first.
        b = brief(fixed_today, mode="full_day", interests=interests(("museums", 1.0), ("beach", 1.0)))
        activities = [s for s in build_skeleton(b, sunset=time(14, 30)) if s.kind == "activity"]
        assert [s.interest for s in activities] == ["beach", "museums"]

    def test_an_outdoor_slot_without_an_hour_of_daylight_is_dropped(self, fixed_today):
        b = brief(fixed_today, mode="day", start_time="14:00", interests=interests(("beach", 1.0)))
        assert [s for s in build_skeleton(b, sunset=time(15, 30)) if s.kind == "activity"] == []

    def test_nightlife_never_starts_before_2130(self, fixed_today):
        for mode, start in [("night", "18:00"), ("full_day", None)]:
            fields = {"mode": mode, "interests": interests(("clubbing", 1.0))}
            if start:
                fields["start_time"] = start
            night = [s for s in skeleton(brief(fixed_today, **fields)) if s.kind == "nightlife"]
            assert night and night[0].start.time() >= NIGHTLIFE_FROM

    def test_packed_adds_an_activity_and_relaxed_drops_one(self, fixed_today):
        def count(**fields):
            return sum(s.kind == "activity" for s in skeleton(brief(fixed_today, mode="day", interests=interests(("art", 1.0)), **fields)))

        normal = count()
        assert count(pace="packed") == normal + 1
        assert count(pace="relaxed") == normal - 1

    def test_start_and_end_times_trim_the_template(self, fixed_today):
        b = brief(fixed_today, mode="day", start_time="11:00", end_time="15:00", interests=interests(("art", 1.0)))

        slots = skeleton(b)

        assert slots[0].start.time() >= time(11, 0) and slots[-1].end.time() <= time(15, 0)
        assert "breakfast" not in [s.kind for s in slots]  # 11:00-12:00 is no longer breakfast time


class TestProperties:
    def test_slots_never_overlap_and_stay_inside_the_window(self, fixed_today):
        rng = random.Random(92)
        names = sorted(INTERESTS)
        for _ in range(400):
            day = SUMMER_DAY + timedelta(days=rng.randrange(0, 200))
            fields = {"mode": rng.choice(["day", "night", "full_day"])}
            fields["interests"] = interests(*[(n, rng.choice([0.3, 0.6, 1.0])) for n in rng.sample(names, rng.randrange(0, 4))])
            if rng.random() < 0.4:
                fields["pace"] = rng.choice(["relaxed", "packed"])
            if rng.random() < 0.3:
                fields["start_time"] = f"{rng.randrange(7, 14):02d}:{rng.choice(['00', '30'])}"
            b = brief(fixed_today, day=day, **fields)
            start_t, end_t = b.window()
            start = datetime.combine(b.date, start_t)
            end = datetime.combine(b.date, end_t)
            if end <= start:
                end += timedelta(days=1)
            set_at = datetime.combine(b.date, sunset(get_city("cape-town"), b.date))

            slots = skeleton(b)

            for slot in slots:
                assert start <= slot.start < slot.end <= end, (fields, slot)
                if slot.outdoor:
                    assert slot.end <= set_at - SUNSET_MARGIN, (fields, slot)
                if slot.kind == "nightlife":
                    assert slot.start.time() >= NIGHTLIFE_FROM or slot.start.date() > b.date
            for a, b_ in zip(slots, slots[1:]):
                assert a.end <= b_.start, (fields, a, b_)
