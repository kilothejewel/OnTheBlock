"""
City-aware places: Google Places API (New) parsing, demo data per city and
photos. Google is never called: either the service's _request is replaced with
a fake (live_google), or the shared HTTP client answers for Google (google).
"""


import httpx
import pytest

from app.services.places import parse_place, places_service

GOOGLE_PLACE = {
    "id": "ChIJabc123def456",
    "displayName": {"text": "Test Bistro"},
    "formattedAddress": "1 Long St, Cape Town",
    "location": {"latitude": -33.92, "longitude": 18.42},
    "rating": 4.6,
    "userRatingCount": 812,
    "priceLevel": "PRICE_LEVEL_MODERATE",
    "types": ["restaurant", "food"],
    "photos": [
        {
            "name": "places/ChIJabc123def456/photos/PHOTO1",
            "authorAttributions": [{"displayName": "Sam Lens", "uri": "https://maps.google.com/sam"}],
        }
    ],
}


@pytest.fixture
def live_google(monkeypatch):
    """Pretend a real key is set and answer requests from a fake Google."""
    calls = []

    async def fake_request(method, path, *, field_mask=None, json=None, params=None):
        calls.append((method, path, json))
        if path == "places/ChIJabc123def456":
            return {"photos": GOOGLE_PLACE["photos"]}
        if path.endswith("/media"):
            return {"photoUri": "https://lh3.googleusercontent.com/photo1"}
        raise AssertionError(f"unexpected request {path}")

    monkeypatch.setattr(places_service, "api_key", "test-key")
    monkeypatch.setattr(places_service, "_request", fake_request)
    monkeypatch.setattr(places_service, "_photo_urls", {})
    return calls


DETAILS_PHOTO = {
    "name": "places/ChIJxyz789uvw012/photos/PHOTO2",
    "authorAttributions": [{"displayName": "Thandi Snaps", "uri": "https://maps.google.com/thandi"}],
}


@pytest.fixture
def google(monkeypatch, outbound_http):
    """Pretend a real key is set, and let the shared HTTP client answer as Google would."""

    def respond(request):
        path = request.url.path
        if path == "/v1/places/ChIJabc123def456":
            return httpx.Response(200, json={"photos": GOOGLE_PLACE["photos"]})
        if path == "/v1/places/ChIJxyz789uvw012":
            return httpx.Response(200, json={"photos": [DETAILS_PHOTO]})
        if path.endswith("/media"):
            return httpx.Response(200, json={"photoUri": "https://lh3.googleusercontent.com/photo"})
        return httpx.Response(404, json={"error": {"message": "Not found"}})

    outbound_http.respond_with(respond)
    monkeypatch.setattr(places_service, "api_key", "test-key")
    monkeypatch.setattr(places_service, "_photo_urls", {})
    return outbound_http


def test_every_google_request_goes_through_the_shared_client(client, auth_headers, google, monkeypatch):
    clients_created = []
    create_client = httpx.AsyncClient.__init__

    def count_new_clients(self, *args, **kwargs):
        clients_created.append(self)
        create_client(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", count_new_clients)

    first = client.get("/api/v1/places/ChIJabc123def456/photo", headers=auth_headers)
    second = client.get("/api/v1/places/ChIJxyz789uvw012/photo", headers=auth_headers)

    assert first.json()["attribution"] == "Sam Lens"
    assert second.json()["attribution"] == "Thandi Snaps"
    assert [(request.method, request.url.path) for request in google.requests] == [
        ("GET", "/v1/places/ChIJabc123def456"),
        ("GET", "/v1/places/ChIJabc123def456/photos/PHOTO1/media"),
        ("GET", "/v1/places/ChIJxyz789uvw012"),
        ("GET", "/v1/places/ChIJxyz789uvw012/photos/PHOTO2/media"),
    ]
    assert all(request.url.host == "places.googleapis.com" for request in google.requests)
    assert all(request.headers["X-Goog-Api-Key"] == "test-key" for request in google.requests)
    assert clients_created == []  # no call opened a client of its own


@pytest.mark.parametrize("failure", [httpx.ConnectError("no route to host"), httpx.ReadTimeout("timed out")])
def test_google_being_unreachable_is_a_clear_502_for_a_photo(client, auth_headers, google, failure):
    def fail(request):
        raise failure

    google.respond_with(fail)

    resp = client.get("/api/v1/places/ChIJabc123def456/photo", headers=auth_headers)

    assert resp.status_code == 502
    assert str(failure) not in resp.text  # internals stay on the server


def test_google_refusing_a_request_is_a_clear_502_for_a_photo(client, auth_headers, google):
    google.respond_with(lambda request: httpx.Response(429, json={"error": {"message": "Quota exceeded"}}))

    resp = client.get("/api/v1/places/ChIJabc123def456/photo", headers=auth_headers)

    assert resp.status_code == 502
    assert "Quota" not in resp.text


def test_parse_place_maps_the_new_api_shape():
    place = parse_place(GOOGLE_PLACE)
    assert place == {
        "google_place_id": "ChIJabc123def456",
        "name": "Test Bistro",
        "rating": 4.6,
        "user_rating_count": 812,
        "address": "1 Long St, Cape Town",
        "latitude": -33.92,
        "longitude": 18.42,
        "price_level": 2,
        "types": "restaurant, food",
    }


def test_saved_itinerary_keeps_city_and_currency(client, auth_headers, seed_trip):
    trip_id = seed_trip(title="A day out in Tokyo", destination="Tokyo", budget="$", city="tokyo", currency="JPY",
                        items=[{"day": 1, "activity": "Explore", "estimated_cost": 1500}])
    saved = client.get(f"/api/v1/itineraries/{trip_id}", headers=auth_headers).json()
    assert saved["currency"] == "JPY"
    assert saved["city"] == "tokyo"


def test_photo_requires_login(client):
    assert client.get("/api/v1/places/ChIJabc123def456/photo").status_code == 401


def test_demo_places_have_no_photo(client, auth_headers):
    assert client.get("/api/v1/places/mock_tokyo_1/photo", headers=auth_headers).status_code == 404


def test_photo_comes_from_details_and_is_cached(client, auth_headers, live_google):
    first = client.get("/api/v1/places/ChIJabc123def456/photo", headers=auth_headers)
    assert first.status_code == 200
    assert first.json() == {
        "url": "https://lh3.googleusercontent.com/photo1",
        "attribution": "Sam Lens",
        "attribution_url": "https://maps.google.com/sam",
    }

    client.get("/api/v1/places/ChIJabc123def456/photo", headers=auth_headers)
    assert [path for _, path, _ in live_google] == [
        "places/ChIJabc123def456",
        "places/ChIJabc123def456/photos/PHOTO1/media",
    ]  # the second request is served from the cache
