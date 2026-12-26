"""A place's own page (#186): our fields with no Google call; hours and rating only on a tap."""

import pytest

from app.models.place import Place
from app.services import places as places_module
from app.services.places import places_service
from tests.test_chats import guest_headers

PLACES = "/api/v1/places"

GOOGLE_NOW = {
    "displayName": {"text": "Truth Coffee Roasting"},
    "location": {"latitude": -33.927, "longitude": 18.422},
    "businessStatus": "OPERATIONAL",
    "rating": 4.6,
    "userRatingCount": 8123,
    "regularOpeningHours": {"openNow": True, "weekdayDescriptions": ["Monday: 7:00 AM – 6:00 PM", "Tuesday: 7:00 AM – 6:00 PM"]},
    "nationalPhoneNumber": "021 200 0440",
    "googleMapsUri": "https://maps.google.com/?cid=1",
}


@pytest.fixture
def truth(db_session):
    place = Place(city="cape-town", name="Truth Coffee Roasting", lat=-33.927, lng=18.422, area_id="city-bowl",
                  categories=["coffee_shop", "cafe"], interests=["coffee", "food"], confidence=0.9,
                  google_place_id="ChIJtruth0000001", website="https://truth.coffee")
    db_session.add(place)
    db_session.commit()
    return place


@pytest.fixture
def google(monkeypatch):
    """A real key is set, and a fake Google answers the live check."""
    calls = []

    async def fake_request(method, path, *, field_mask=None, json=None, params=None, api_key=None):
        calls.append(path)
        return GOOGLE_NOW

    monkeypatch.setattr(places_service, "api_key", "test-key")
    monkeypatch.setattr(places_service, "live_key", "test-key")
    monkeypatch.setattr(places_service, "_request", fake_request)
    return calls


def test_the_page_shows_our_fields_and_estimate_without_calling_google(client, truth, google, outbound_http):
    body = client.get(f"{PLACES}/{truth.id}").json()

    assert (body["name"], body["address"], body["area_name"], body["category"]) == (
        "Truth Coffee Roasting", "City Bowl, Cape Town", "City Bowl", "coffee")
    assert body["currency"] == "ZAR"
    assert (body["price_min"], body["price_max"]) == (None, None)  # nothing sourced for it: never a guess
    assert body["website"] == "https://truth.coffee"
    assert body["cover_url"] is None and body["demo"] is False
    for google_field in ("rating", "user_rating_count", "opening_hours", "hours", "photo_url"):
        assert google_field not in body
    assert google == [] and outbound_http.requests == []  # no Google call to open a page


def test_the_estimate_comes_from_the_cost_model(client, db_session):
    garden = Place(city="cape-town", name="Kirstenbosch National Botanical Garden", lat=-33.988, lng=18.432,
                   area_id="kirstenbosch", categories=["botanical_garden"], interests=["nature"], confidence=0.9)
    db_session.add(garden)
    db_session.commit()
    body = client.get(f"{PLACES}/{garden.id}").json()
    assert (body["price_min"], body["price_max"], body["price_basis"]) == (110, 110, "fee_table")


def test_anyone_can_open_a_place_link(client, truth):
    assert client.get(f"{PLACES}/{truth.id}").status_code == 200  # no account, no guest


def test_hidden_and_unknown_places_are_not_found(client, truth, db_session):
    truth.hidden = True
    db_session.commit()
    for key in (str(truth.id), "999999", "mock_atlantis_1", "ChIJnotours"):
        assert client.get(f"{PLACES}/{key}").status_code == 404


def test_a_demo_place_opens_labelled_as_demo(client):
    body = client.get(f"{PLACES}/mock_cape-town_1").json()
    assert (body["name"], body["demo"], body["category"]) == ("Truth Coffee Roasting", True, "coffee")
    assert body["key"] == "mock_cape-town_1" and body["place_id"] is None


def test_a_tap_asks_google_once_for_hours_and_rating(client, truth, google):
    body = client.get(f"{PLACES}/{truth.id}/live", headers=guest_headers(client)).json()

    assert body["confirmed"] is True
    assert (body["rating"], body["user_rating_count"], body["open_now"]) == (4.6, 8123, True)
    assert body["hours"][0] == "Monday: 7:00 AM – 6:00 PM"
    assert google == [f"places/{truth.google_place_id}"]


def test_nothing_from_the_live_check_is_stored(client, truth, google, db_session):
    client.get(f"{PLACES}/{truth.id}/live", headers=guest_headers(client))
    db_session.refresh(truth)
    assert truth.name == "Truth Coffee Roasting" and truth.website == "https://truth.coffee"
    assert client.get(f"{PLACES}/{truth.id}").json().get("rating") is None


def test_the_live_check_needs_a_guest_or_account(client, truth, google):
    assert client.get(f"{PLACES}/{truth.id}/live").status_code == 401
    assert google == []


def test_a_place_without_a_google_match_is_not_checked(client, truth, google, db_session):
    truth.google_place_id = None
    db_session.commit()
    body = client.get(f"{PLACES}/{truth.id}/live", headers=guest_headers(client)).json()
    assert (body["confirmed"], body["reason"]) == (False, "not_matched")
    assert google == []


def test_without_a_google_key_the_live_check_says_so(client, truth):
    assert not places_module.places_service.live
    body = client.get(f"{PLACES}/{truth.id}/live", headers=guest_headers(client)).json()
    assert (body["confirmed"], body["reason"]) == (False, "no_key")


def test_a_demo_place_is_never_checked_live(client, google):
    body = client.get(f"{PLACES}/mock_cape-town_1/live", headers=guest_headers(client)).json()
    assert (body["confirmed"], body["reason"]) == (False, "no_key")
    assert google == []
