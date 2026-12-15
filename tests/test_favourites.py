"""Favorites keep only IDs and our own fields (#30)."""

import pytest

from app.models.favourite import Favourite
from app.models.place import Place
from tests.test_chats import guest_headers

FAVS = "/api/v1/me/favourites"


@pytest.fixture
def truth(db_session):
    place = Place(city="cape-town", name="Truth Coffee Roasting", lat=-33.93, lng=18.42, area_id="city-bowl",
                  categories=["coffee_shop"], interests=["coffee"], google_place_id="ChIJtruth0000001")
    no_google = Place(city="cape-town", name="Bootlegger Coffee", lat=-33.91, lng=18.39, area_id="sea-point",
                      categories=["cafe"], interests=["coffee"])
    db_session.add_all([place, no_google])
    db_session.commit()
    return place, no_google


def other_user(client, name="ana"):
    resp = client.post("/api/v1/auth/register", json={"email": f"{name}@example.com", "username": name, "password": "supersecret123"})
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_hearting_a_catalogue_place_shows_our_details_and_stores_ids_only(client, auth_headers, truth, db_session):
    place, _ = truth
    resp = client.post(FAVS, json={"place_id": place.id}, headers=auth_headers)

    assert resp.status_code == 201
    body = resp.json()
    assert (body["place_id"], body["google_place_id"], body["city"]) == (place.id, "ChIJtruth0000001", "cape-town")
    assert (body["name"], body["address"], body["area"]) == ("Truth Coffee Roasting", "City Bowl, Cape Town", "city-bowl")
    assert body["visited"] is False and body["note"] is None and body["unmatched"] is False
    assert "query_place_id=ChIJtruth0000001" in body["maps_url"]
    stored = {c.name for c in Favourite.__table__.columns}
    assert not stored & {"name", "rating", "user_rating_count", "address", "latitude", "longitude", "price_level", "types"}


def test_a_google_id_is_matched_to_the_catalogue(client, auth_headers, truth):
    place, _ = truth
    body = client.post(FAVS, json={"google_place_id": "ChIJtruth0000001", "name": "ignored"}, headers=auth_headers).json()
    assert body["place_id"] == place.id and body["name"] == "Truth Coffee Roasting"


def test_a_place_with_no_google_id_can_be_hearted(client, auth_headers, truth):
    _, no_google = truth
    body = client.post(FAVS, json={"place_id": no_google.id}, headers=auth_headers).json()
    assert (body["place_id"], body["google_place_id"], body["name"]) == (no_google.id, None, "Bootlegger Coffee")
    assert client.delete(f"{FAVS}/{no_google.id}", headers=auth_headers).status_code == 204


def test_demo_places_and_unmatched_google_ids_are_kept(client, auth_headers):
    demo = client.post(FAVS, json={"google_place_id": "mock_cape-town_1"}, headers=auth_headers).json()
    assert demo["demo"] is True and demo["name"] and demo["city"] == "cape-town" and demo["place_id"] is None

    unmatched = client.post(FAVS, json={"google_place_id": "ChIJelsewhere001"}, headers=auth_headers).json()
    assert unmatched["unmatched"] is True and unmatched["name"] is None  # the web fills it in from GET /places

    assert client.post(FAVS, json={"google_place_id": "mock_cape-town_999"}, headers=auth_headers).status_code == 404


def test_hearting_twice_keeps_one(client, auth_headers, truth):
    place, _ = truth
    first = client.post(FAVS, json={"place_id": place.id}, headers=auth_headers).json()
    again = client.post(FAVS, json={"google_place_id": "ChIJtruth0000001"}, headers=auth_headers).json()
    assert first["id"] == again["id"]
    assert len(client.get(FAVS, headers=auth_headers).json()) == 1


def test_bad_bodies_and_unknown_places_are_refused(client, auth_headers):
    assert client.post(FAVS, json={}, headers=auth_headers).status_code == 422
    assert client.post(FAVS, json={"google_place_id": "no spaces allowed"}, headers=auth_headers).status_code == 422
    assert client.post(FAVS, json={"place_id": 987654}, headers=auth_headers).status_code == 404


def test_a_note_and_been_here_are_kept(client, auth_headers, truth):
    place, _ = truth
    client.post(FAVS, json={"place_id": place.id}, headers=auth_headers)

    patched = client.patch(f"{FAVS}/{place.id}", json={"note": "  Try the flat white  ", "visited": True}, headers=auth_headers).json()
    assert (patched["note"], patched["visited"]) == ("Try the flat white", True)

    only_visited = client.patch(f"{FAVS}/ChIJtruth0000001", json={"visited": False}, headers=auth_headers).json()
    assert (only_visited["note"], only_visited["visited"]) == ("Try the flat white", False)  # the note stays

    cleared = client.patch(f"{FAVS}/{place.id}", json={"note": ""}, headers=auth_headers).json()
    assert cleared["note"] is None
    assert client.patch(f"{FAVS}/{place.id}", json={"note": "x" * 501}, headers=auth_headers).status_code == 422


def test_favourites_are_per_user(client, auth_headers, truth):
    place, _ = truth
    client.post(FAVS, json={"place_id": place.id}, headers=auth_headers)
    ana = other_user(client)

    assert client.get(FAVS, headers=ana).json() == []
    assert client.patch(f"{FAVS}/{place.id}", json={"visited": True}, headers=ana).status_code == 404
    assert client.delete(f"{FAVS}/{place.id}", headers=ana).status_code == 404
    assert len(client.get(FAVS, headers=auth_headers).json()) == 1


def test_newest_first(client, auth_headers, truth):
    place, no_google = truth
    client.post(FAVS, json={"place_id": place.id}, headers=auth_headers)
    client.post(FAVS, json={"place_id": no_google.id}, headers=auth_headers)
    assert [f["place_id"] for f in client.get(FAVS, headers=auth_headers).json()] == [no_google.id, place.id]


def test_guests_and_no_token_are_refused(client):
    assert client.get(FAVS).status_code == 401
    resp = client.post(FAVS, json={"google_place_id": "mock_cape-town_1"}, headers=guest_headers(client))
    assert resp.status_code == 401 and resp.json()["code"] == "account_required"


def test_the_old_hotspots_routes_still_work_as_an_alias(client, auth_headers, truth):
    old_body = {"google_place_id": "ChIJtruth0000001", "name": "Truth", "rating": 4.6, "types": "cafe"}
    assert client.post("/api/v1/hotspots/", json=old_body, headers=auth_headers).status_code == 201
    listed = client.get("/api/v1/hotspots/", headers=auth_headers).json()
    assert [(f["google_place_id"], f["name"]) for f in listed] == [("ChIJtruth0000001", "Truth Coffee Roasting")]
    assert client.delete("/api/v1/hotspots/ChIJtruth0000001", headers=auth_headers).status_code == 204
    assert client.get(FAVS, headers=auth_headers).json() == []
    assert client.delete("/api/v1/hotspots/ChIJtruth0000001", headers=auth_headers).status_code == 404


def test_a_favourite_shows_our_per_person_estimate(client, auth_headers, db_session):
    garden = Place(city="cape-town", name="Kirstenbosch National Botanical Garden", lat=-33.99, lng=18.43,
                   area_id="kirstenbosch", categories=["botanical_garden"], interests=["nature"])
    db_session.add(garden)
    db_session.commit()

    body = client.post(FAVS, json={"place_id": garden.id}, headers=auth_headers).json()

    assert (body["price_min"], body["price_max"], body["currency"]) == (110, 110, "ZAR")  # the sourced fee
