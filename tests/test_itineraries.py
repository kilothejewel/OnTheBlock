"""
Itinerary tests (the v1 form planner, until #118 retires it).

`/itineraries/generate` fans out to Google Places and then the free-tier LLM
chain. Google is mocked; with no Gemini or Groq key the rules client writes
the Plan, so the real grounding runs with no network calls.
"""

import asyncio

import pytest

from app.schemas.itinerary import ItineraryGenerate
from app.services import itinerary as itinerary_module

CANDIDATE = {
    "google_place_id": "place_abc",
    "name": "Test Diner",
    "rating": 4.5,
    "address": "1 Test St, Testville",
    "price_level": 2,
    "latitude": 40.7128,
    "longitude": -74.0060,
}


@pytest.fixture
def mock_itinerary_backends(monkeypatch):
    # A real-looking Google key: with keys set the planner never uses Demo data.
    monkeypatch.setattr(itinerary_module.places_service, "api_key", "test-key")

    async def fake_search_places_for_slot(city, category, budget, max_results=5):
        return [CANDIDATE]

    monkeypatch.setattr(itinerary_module.places_service, "search_places_for_slot", fake_search_places_for_slot)


def test_generate_itinerary_is_grounded_in_candidates(client, auth_headers, mock_itinerary_backends):
    resp = client.post("/api/v1/itineraries/generate", json={"city": "miami", "budget": "$$", "duration_days": 1}, headers=auth_headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["items"], data

    # Every Stop is a place we offered, with its details from Google, never "[Unverified]".
    first = data["items"][0]
    assert first["google_place_id"] == "place_abc" and first["verified"] is True
    assert first["address"] == CANDIDATE["address"]
    assert (first["latitude"], first["longitude"]) == (CANDIDATE["latitude"], CANDIDATE["longitude"])
    assert all(not (item["location"] or "").startswith("[Unverified]") for item in data["items"])
    assert first["description"].startswith("Start the day with breakfast at Test Diner")


def test_cross_day_candidates_do_not_repeat(monkeypatch):
    """Places featured on day 1 must be excluded from day 2's candidate lists."""
    monkeypatch.setattr(itinerary_module.places_service, "api_key", "test-key")
    pool = [{"google_place_id": f"p{i}", "name": f"Place {i}", "rating": 4.0, "address": f"{i} St", "price_level": 2} for i in range(40)]

    async def fake_search(city, category, budget, max_results=5):
        return pool[:max_results]

    monkeypatch.setattr(itinerary_module.places_service, "search_places_for_slot", fake_search)
    captured = {}

    async def capture(params, city, candidates_by_day):
        captured.update(candidates_by_day)
        return {}

    monkeypatch.setattr(itinerary_module.itinerary_service, "_plan_from_chain", capture)
    asyncio.run(itinerary_module.itinerary_service.generate_itinerary(ItineraryGenerate(city="miami", budget="$$", duration_days=2)))

    day1_ids = {c["google_place_id"] for slot in captured["day_1"].values() for c in slot}
    day2_ids = {c["google_place_id"] for slot in captured["day_2"].values() for c in slot}
    assert day1_ids and day2_ids and day1_ids.isdisjoint(day2_ids)
    for day_key in ("day_1", "day_2"):
        slot_ids = [c["google_place_id"] for slot in captured[day_key].values() for c in slot]
        assert len(slot_ids) == len(set(slot_ids)), f"{day_key} has a repeated venue"


def test_generate_itinerary_requires_auth(client):
    resp = client.post(
        "/api/v1/itineraries/generate",
        json={"city": "miami", "budget": "$$", "duration_days": 1},
    )
    assert resp.status_code == 401


def test_save_list_get_delete_itinerary(client, auth_headers):
    payload = {
        "title": "Weekend Trip",
        "destination": "Testville",
        "budget": "$$",
        "duration_days": 2,
        "items": [{"day": 1, "activity": "Explore", "google_place_id": None}],
    }

    created = client.post("/api/v1/itineraries/", json=payload, headers=auth_headers)
    assert created.status_code == 201
    itinerary_id = created.json()["id"]

    listed = client.get("/api/v1/itineraries/", headers=auth_headers)
    assert listed.status_code == 200
    assert [i["id"] for i in listed.json()] == [itinerary_id]

    fetched = client.get(f"/api/v1/itineraries/{itinerary_id}", headers=auth_headers)
    assert fetched.status_code == 200
    assert fetched.json()["title"] == "Weekend Trip"

    deleted = client.delete(f"/api/v1/itineraries/{itinerary_id}", headers=auth_headers)
    assert deleted.status_code == 204
    assert client.get("/api/v1/itineraries/", headers=auth_headers).json() == []


def test_itinerary_access_is_per_user(client, auth_headers):
    payload = {
        "title": "Private Trip",
        "destination": "Testville",
        "budget": "$",
        "duration_days": 1,
        "items": [{"day": 1, "activity": "Explore", "google_place_id": None}],
    }
    itinerary_id = client.post(
        "/api/v1/itineraries/", json=payload, headers=auth_headers
    ).json()["id"]

    other_token = client.post(
        "/api/v1/auth/register",
        json={"email": "bob@example.com", "username": "bob", "password": "supersecret123"},
    ).json()["access_token"]
    other_headers = {"Authorization": f"Bearer {other_token}"}

    assert client.get(
        f"/api/v1/itineraries/{itinerary_id}", headers=other_headers
    ).status_code == 404
