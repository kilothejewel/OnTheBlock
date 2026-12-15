"""
History (Trips): listing, opening and deleting saved Plans, per user.

Saving is by Plan version id (tests/test_save_plan.py, #101); the form
planner that generated Plans here is retired (#118).
"""


def test_list_get_delete_itinerary(client, auth_headers, seed_trip):
    itinerary_id = seed_trip(title="Weekend Trip", duration_days=2)

    listed = client.get("/api/v1/itineraries/", headers=auth_headers)
    assert listed.status_code == 200
    assert [i["id"] for i in listed.json()] == [itinerary_id]

    fetched = client.get(f"/api/v1/itineraries/{itinerary_id}", headers=auth_headers)
    assert fetched.status_code == 200
    assert fetched.json()["title"] == "Weekend Trip"

    deleted = client.delete(f"/api/v1/itineraries/{itinerary_id}", headers=auth_headers)
    assert deleted.status_code == 204
    assert client.get("/api/v1/itineraries/", headers=auth_headers).json() == []


def test_itinerary_access_is_per_user(client, auth_headers, seed_trip):
    itinerary_id = seed_trip(title="Private Trip")

    other_token = client.post(
        "/api/v1/auth/register",
        json={"email": "bob@example.com", "username": "bob", "password": "supersecret123"},
    ).json()["access_token"]
    other_headers = {"Authorization": f"Bearer {other_token}"}

    assert client.get(
        f"/api/v1/itineraries/{itinerary_id}", headers=other_headers
    ).status_code == 404
