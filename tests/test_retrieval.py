"""Candidates from the catalogue and the live check of final Stops (#93)."""

import asyncio
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import inspect

import app.schemas.brief as brief_module
from app.models.place import Place
from app.schemas.brief import Brief
from app.services.areas import areas_for
from app.services.places import PlacesError
from app.services.retrieval import LIVE_FIELD_MASK, LiveChecks, PlaceCandidate, candidates_for, search_areas
from app.services.skeleton import build_skeleton
from app.services.sun import sunset
from app.core.cities import get_city

TODAY = date(2026, 12, 3)
CITY_BOWL = next(a for a in areas_for("cape-town") if a.slug == "city-bowl")


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(brief_module, "utc_now", lambda: datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc))


def add(db, name, interests, *, lat=None, lng=None, google="auto", city="cape-town", confidence=0.9, **fields):
    place = Place(
        city=city, name=name, lat=CITY_BOWL.lat if lat is None else lat, lng=CITY_BOWL.lng if lng is None else lng,
        categories=fields.pop("categories", []), interests=interests, confidence=confidence,
        google_place_id=f"ChIJ{name.replace(' ', '')}" if google == "auto" else google, **fields,
    )
    db.add(place)
    db.commit()
    return place


def brief(**fields):
    return Brief.model_validate({"city": "cape-town", "date": TODAY} | fields)


def golden():
    return brief(mode="full_day", budget_amount=1000, interests=[{"interest": "nature", "weight": 1.0}, {"interest": "clubbing", "weight": 1.0}])


def skeleton(b):
    return build_skeleton(b, sunset=sunset(get_city("cape-town"), b.date))


# ---------------------------------------------------------------- candidates


def test_each_slot_gets_places_with_its_interest(db_session):
    add(db_session, "Kirstenbosch", ["nature"])
    add(db_session, "Club Galaxy", ["clubbing"])
    add(db_session, "Kloof Street House", ["food"])
    b = golden()
    slots = skeleton(b)

    found = candidates_for(db_session, slots, b, today=TODAY)

    names = {slots[i].kind + ":" + (slots[i].interest or ""): [c.name for c in cs] for i, cs in found.items()}
    assert names["activity:nature"] == ["Kirstenbosch"]
    assert names["lunch:"] == ["Kloof Street House"] and names["dinner:"] == ["Kloof Street House"]
    assert names["nightlife:clubbing"] == ["Club Galaxy"]


def test_places_without_a_google_id_or_waiting_or_elsewhere_are_never_candidates(db_session):
    add(db_session, "Unmatched Park", ["nature"], google=None)
    add(db_session, "Closed Park", ["nature"], skip_until=date(2026, 12, 20))
    add(db_session, "Durban Park", ["nature"], city="durban", lat=-29.86, lng=31.02)
    ok = add(db_session, "Open Park", ["nature"], skip_until=date(2026, 11, 1))
    b = golden()

    found = candidates_for(db_session, skeleton(b), b, today=TODAY)

    names = {c.name for cs in found.values() for c in cs}
    assert names == {ok.name}


def test_an_area_brief_keeps_to_the_area_and_its_neighbours(db_session):
    add(db_session, "In Town", ["food"])
    add(db_session, "Far Away", ["food"], lat=-34.2, lng=18.45)  # Simon's Town direction
    b = brief(mode="day", area="city-bowl", interests=[{"interest": "food", "weight": 1.0}])

    found = candidates_for(db_session, skeleton(b), b, today=TODAY)

    assert {c.name for cs in found.values() for c in cs} == {"In Town"}
    assert "bo-kaap" in {a.slug for a in search_areas(b)}  # next door to the City Bowl


def test_each_interest_is_queried_once_and_shared(db_session, monkeypatch):
    import app.services.retrieval as retrieval

    add(db_session, "Lunch Spot", ["food"])
    seen = []
    real = retrieval._query
    monkeypatch.setattr(retrieval, "_query", lambda db, city, interest, *a: seen.append(interest) or real(db, city, interest, *a))
    b = golden()

    candidates_for(db_session, skeleton(b), b, today=TODAY)

    assert sorted(seen) == sorted(set(seen))  # lunch and dinner share "food"
    assert "food" in seen


def test_the_most_likely_to_exist_come_first_and_the_cap_holds(db_session, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "CANDIDATES_PER_QUERY", 2)
    add(db_session, "Maybe", ["nature"], confidence=0.5)
    add(db_session, "Surely", ["nature"], confidence=0.99)
    add(db_session, "Probably", ["nature"], confidence=0.8)
    b = brief(mode="day", interests=[{"interest": "nature", "weight": 1.0}])

    found = candidates_for(db_session, skeleton(b), b, today=TODAY)

    activity = next(cs for i, cs in found.items() if cs and cs[0].interests == ["nature"])
    assert [c.name for c in activity] == ["Surely", "Probably"]


# ---------------------------------------------------------------- live check


class FakePlaces:
    def __init__(self, answers, live=True):
        self.answers, self.live, self.live_key, self.requests = answers, live, "live-key", []

    async def _request(self, method, path, *, field_mask=None, json=None, params=None, api_key=None):
        self.requests.append((path, field_mask, api_key))
        answer = self.answers[path.split("/")[-1]]
        if isinstance(answer, Exception):
            raise answer
        return answer


class Quota:
    def __init__(self, allow=True):
        self.allow, self.taken = allow, []

    def take(self, resource, n=1, pool="users"):
        self.taken.append((resource, pool))
        return self.allow


def google(name, lat, lng, status="OPERATIONAL"):
    return {"displayName": {"text": name}, "location": {"latitude": lat, "longitude": lng}, "businessStatus": status,
            "rating": 4.6, "userRatingCount": 812, "regularOpeningHours": {"weekdayDescriptions": ["Monday: 08:00–18:00"]},
            "priceLevel": "PRICE_LEVEL_MODERATE"}


def run(coro):
    return asyncio.run(coro)


def test_a_confirmed_check_uses_the_live_key_and_the_enterprise_mask(db_session):
    place = add(db_session, "Kirstenbosch", ["nature"])
    fake = FakePlaces({place.google_place_id: google("Kirstenbosch", place.lat, place.lng)})
    quota = Quota()
    checks = LiveChecks(db_session, pool="guests", places=fake, quota=quota)

    live = run(checks.check(PlaceCandidate.of(place)))

    assert live.confirmed and live.rating == 4.6 and live.usable
    assert fake.requests == [(f"places/{place.google_place_id}", LIVE_FIELD_MASK, "live-key")]
    assert quota.taken == [("google.details_enterprise", "guests")]


def test_quota_refused_means_not_confirmed_and_no_call(db_session):
    place = add(db_session, "Kirstenbosch", ["nature"])
    fake = FakePlaces({})
    live = run(LiveChecks(db_session, places=fake, quota=Quota(allow=False)).check(PlaceCandidate.of(place)))
    assert (live.confirmed, live.reason, live.usable) == (False, "quota", True)
    assert fake.requests == []


def test_at_most_eight_checks_per_plan(db_session):
    places = [add(db_session, f"Spot {n}", ["food"]) for n in range(10)]
    fake = FakePlaces({p.google_place_id: google(p.name, p.lat, p.lng) for p in places})
    checks = LiveChecks(db_session, places=fake, quota=Quota())

    results = [run(checks.check(PlaceCandidate.of(p))) for p in places]

    assert len(fake.requests) == 8 and checks.calls == 8
    assert [r.reason for r in results[8:]] == ["cap", "cap"]


def test_a_wrong_match_is_unlinked(db_session):
    place = add(db_session, "Kirstenbosch", ["nature"])
    fake = FakePlaces({place.google_place_id: google("Totally Different Bar", place.lat, place.lng)})

    live = run(LiveChecks(db_session, places=fake, quota=Quota()).check(PlaceCandidate.of(place)))

    assert live.reason == "wrong_match" and not live.usable
    db_session.refresh(place)
    assert place.google_place_id is None


def test_a_match_too_far_away_is_unlinked(db_session):
    place = add(db_session, "Kirstenbosch", ["nature"])
    fake = FakePlaces({place.google_place_id: google("Kirstenbosch", place.lat + 0.01, place.lng)})  # about 1.1 km
    live = run(LiveChecks(db_session, places=fake, quota=Quota()).check(PlaceCandidate.of(place)))
    assert live.reason == "wrong_match"


def test_a_closed_place_waits_30_days(db_session):
    place = add(db_session, "Old Bar", ["bars"])
    fake = FakePlaces({place.google_place_id: google("Old Bar", place.lat, place.lng, status="CLOSED_PERMANENTLY")})

    live = run(LiveChecks(db_session, places=fake, quota=Quota(), today=TODAY).check(PlaceCandidate.of(place)))

    assert live.reason == "closed" and not live.usable
    db_session.refresh(place)
    assert place.skip_until == date(2027, 1, 2) and place.google_place_id is not None


def test_a_failed_call_is_not_confirmed_but_still_usable(db_session):
    place = add(db_session, "Kirstenbosch", ["nature"])
    fake = FakePlaces({place.google_place_id: PlacesError("503")})
    live = run(LiveChecks(db_session, places=fake, quota=Quota()).check(PlaceCandidate.of(place)))
    assert (live.confirmed, live.reason, live.usable) == (False, "error", True)


def test_without_a_key_nothing_is_called(db_session):
    place = add(db_session, "Kirstenbosch", ["nature"])
    fake = FakePlaces({}, live=False)
    live = run(LiveChecks(db_session, places=fake, quota=Quota()).check(PlaceCandidate.of(place)))
    assert live.reason == "no_key" and fake.requests == []


def test_the_golden_plan_uses_zero_google_calls_to_retrieve_and_at_most_eight_to_check(db_session):
    for name, interests in [("Kirstenbosch", ["nature"]), ("Lion's Head", ["nature"]), ("Kloof Street House", ["food"]),
                            ("The Waiting Room", ["clubbing"]), ("Truth", ["coffee"])]:
        add(db_session, name, interests)
    b = golden()
    slots = skeleton(b)
    fake = FakePlaces({p.google_place_id: google(p.name, p.lat, p.lng) for p in db_session.query(Place)})
    checks = LiveChecks(db_session, places=fake, quota=Quota())

    found = candidates_for(db_session, slots, b, today=TODAY)
    assert fake.requests == []  # retrieval asked Google nothing
    picks = [cs[0] for cs in found.values() if cs]
    for pick in picks:
        run(checks.check(pick))

    assert 0 < len(fake.requests) <= 8


def test_no_live_google_field_is_ever_written(db_session):
    place = add(db_session, "Kirstenbosch", ["nature"])
    fake = FakePlaces({place.google_place_id: google("Kirstenbosch", place.lat, place.lng)})
    run(LiveChecks(db_session, places=fake, quota=Quota()).check(PlaceCandidate.of(place)))

    columns = {c.key for c in inspect(Place).mapper.column_attrs}
    assert not columns & {"rating", "user_rating_count", "opening_hours", "price_level", "price_range", "business_status"}
    db_session.refresh(place)
    stored = {c: getattr(place, c) for c in columns}
    assert 4.6 not in stored.values() and "PRICE_LEVEL_MODERATE" not in stored.values()
