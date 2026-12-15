"""Discover searches our places catalogue, never Google (#128)."""

import pytest

from app.models.place import Place
from app.services import places as places_module
from tests.test_chats import guest_headers

DISCOVER = "/api/v1/discover"


@pytest.fixture
def live(monkeypatch):
    """A Google key is set, so the app is live (not Demo): Discover must still not call Google."""
    monkeypatch.setattr(places_module.places_service, "api_key", "real-key")


@pytest.fixture
def catalogue(db_session):
    rows = [
        ("Truth Coffee Roasting", "city-bowl", ["coffee_shop"], ["coffee"], "ChIJtruth0000001"),
        ("Bootlegger Coffee Company", "sea-point", ["cafe"], ["coffee"], None),
        ("Lion's Head", "table-mountain", ["hiking_trail"], ["hiking", "nature"], "ChIJlions000001"),
        ("Mzoli's", "gugulethu", ["restaurant"], ["food"], "ChIJmzoli000001"),
    ]
    for n, (name, area, categories, interests, google_id) in enumerate(rows):
        db_session.add(Place(city="cape-town", name=name, lat=-33.92 - n * 0.01, lng=18.42, area_id=area,
                             categories=categories, interests=interests, confidence=0.9, google_place_id=google_id))
    db_session.add(Place(city="durban", name="Durban Coffee", lat=-29.85, lng=31.02, categories=["cafe"], interests=["coffee"], confidence=0.9))
    db_session.commit()


def test_coffee_finds_cafes_in_the_city_without_calling_google(client, auth_headers, live, catalogue, outbound_http):
    resp = client.get(DISCOVER, params={"city": "cape-town", "q": "coffee"}, headers=auth_headers)

    assert resp.status_code == 200
    names = [p["name"] for p in resp.json()]
    assert set(names) == {"Truth Coffee Roasting", "Bootlegger Coffee Company"}  # not Durban's
    assert outbound_http.requests == []  # no Google call at all


def test_interest_words_find_places_by_interest(client, auth_headers, live, catalogue):
    names = [p["name"] for p in client.get(DISCOVER, params={"city": "cape-town", "q": "a good hike"}, headers=auth_headers).json()]
    assert names == ["Lion's Head"]


def test_results_carry_our_fields_only(client, auth_headers, live, catalogue):
    truth = next(p for p in client.get(DISCOVER, params={"q": "truth"}, headers=auth_headers).json())
    assert truth["address"] == "City Bowl, Cape Town"
    assert truth["google_place_id"] == "ChIJtruth0000001"
    assert "query_place_id=ChIJtruth0000001" in truth["maps_url"]
    assert truth["demo"] is False
    for google_field in ("rating", "user_rating_count", "photo_url", "opening_hours"):
        assert google_field not in truth


def test_an_area_narrows_the_search(client, auth_headers, live, catalogue):
    names = [p["name"] for p in client.get(DISCOVER, params={"q": "coffee", "area": "sea-point"}, headers=auth_headers).json()]
    assert names == ["Bootlegger Coffee Company"]


def test_guests_can_search(client, live, catalogue):
    assert client.get(DISCOVER, params={"q": "coffee"}, headers=guest_headers(client)).status_code == 200


def test_without_a_google_key_discover_searches_labelled_demo_places(client, auth_headers):
    results = client.get(DISCOVER, params={"city": "cape-town", "q": "coffee"}, headers=auth_headers).json()
    assert results and all(p["demo"] for p in results)
    assert results[0]["google_place_id"].startswith("mock_")


def test_no_search_route_left_asks_google_for_more_than_place_ids():
    import re
    from pathlib import Path

    source = Path("app/services/places.py").read_text()
    assert "searchText" not in source or "SEARCH_FIELD_MASK" not in source
    assert not re.search(r"def search_places\b", source)
