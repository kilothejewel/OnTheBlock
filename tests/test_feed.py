"""The Discover feed (#190): ranked, mixed tiles a page at a time, never hidden places, never Google."""

from datetime import datetime, timedelta

import pytest

from app.models.favourite import Favourite
from app.models.place import Place
from app.models.user import User
from app.services import feed as feed_module
from app.services import places as places_module
from app.services.feed import Ranked, mix

FEED = "/api/v1/cities/cape-town/feed"


@pytest.fixture(autouse=True)
def fresh_lists():
    feed_module.lists.clear()
    yield
    feed_module.lists.clear()


@pytest.fixture
def live(monkeypatch):
    """A Google key is set, so the feed reads the catalogue: it must still not call Google."""
    monkeypatch.setattr(places_module.places_service, "api_key", "real-key")


def add(db, name, interests, confidence=0.5, **fields):
    place = Place(city=fields.pop("city", "cape-town"), name=name, lat=-33.92, lng=18.42, categories=["x"],
                  interests=interests, confidence=confidence, **fields)
    db.add(place)
    db.commit()
    return place


@pytest.fixture
def catalogue(db_session):
    for n in range(12):
        add(db_session, f"Cafe {n:02}", ["coffee"], confidence=0.9 - n * 0.01, area_id="city-bowl")
    for n in range(6):
        add(db_session, f"Bar {n:02}", ["bars"], confidence=0.5 - n * 0.01)
    for n in range(4):
        add(db_session, f"Trail {n:02}", ["hiking"], confidence=0.4 - n * 0.01)
    add(db_session, "Durban Cafe", ["coffee"], city="durban")
    add(db_session, "No interests", [])
    return db_session


def pages(client, params=None):
    seen, cursor = [], None
    for _ in range(50):
        body = client.get(FEED, params={**(params or {}), "limit": 5, **({"cursor": cursor} if cursor else {})}).json()
        seen += body["tiles"]
        cursor = body["next_cursor"]
        if cursor is None:
            return seen
    raise AssertionError("the feed never ended")


def test_paging_with_the_cursor_shows_every_place_once(client, live, catalogue, outbound_http):
    names = [t["name"] for t in pages(client)]

    assert len(names) == len(set(names)) == 22  # 12 cafes, 6 bars, 4 trails; not Durban's, not one with no Interests
    assert outbound_http.requests == []


def test_the_same_cursor_gives_the_same_page(client, live, catalogue):
    first = client.get(FEED, params={"limit": 5}).json()
    again = [client.get(FEED, params={"limit": 5, "cursor": first["next_cursor"]}).json()["tiles"] for _ in range(2)]
    assert again[0] == again[1]


def test_one_category_doesnt_fill_the_screen(client, live, catalogue):
    categories = [t["category"] for t in client.get(FEED, params={"limit": 9}).json()["tiles"]]
    assert categories[0] == "coffee"  # the best place leads
    assert not any(categories[i] == categories[i + 1] == categories[i + 2] for i in range(len(categories) - 2))


def test_hidden_places_never_appear(client, live, catalogue):
    hidden = add(catalogue, "Hidden Cafe", ["coffee"], confidence=0.99, hidden=True)
    assert hidden.name not in {t["name"] for t in pages(client)}


def test_a_place_hidden_mid_scroll_drops_out_of_later_pages(client, live, catalogue):
    first = client.get(FEED, params={"limit": 5}).json()
    later = catalogue.query(Place).filter(Place.name == "Trail 03").one()
    later.hidden = True
    catalogue.commit()
    rest, cursor = [], first["next_cursor"]
    while cursor:
        body = client.get(FEED, params={"limit": 5, "cursor": cursor}).json()
        rest += [t["name"] for t in body["tiles"]]
        cursor = body["next_cursor"]
    assert "Trail 03" not in rest


def test_featured_places_lead_on_a_tall_tile(client, live, catalogue):
    add(catalogue, "Featured Trail", ["hiking"], confidence=0.1, featured=True)
    first = client.get(FEED, params={"limit": 3}).json()["tiles"][0]
    assert (first["name"], first["featured"]) == ("Featured Trail", True)


def test_places_hearted_in_the_last_two_weeks_rank_higher(client, live, catalogue):
    loved = catalogue.query(Place).filter(Place.name == "Cafe 11").one()
    old = catalogue.query(Place).filter(Place.name == "Cafe 10").one()
    for n in range(3):
        user = User(email=f"fan{n}@example.com", username=f"fan{n}", hashed_password="x")
        catalogue.add(user)
        catalogue.flush()
        catalogue.add(Favourite(user_id=user.id, place_id=loved.id, created_at=datetime.utcnow() - timedelta(days=2)))
        catalogue.add(Favourite(user_id=user.id, place_id=old.id, created_at=datetime.utcnow() - timedelta(days=30)))
    catalogue.commit()

    coffee = [t["name"] for t in client.get(FEED, params={"category": "coffee"}).json()["tiles"]]
    assert coffee[0] == "Cafe 11"
    assert coffee.index("Cafe 10") > coffee.index("Cafe 09")  # its hearts are too old to count


def test_a_category_chip_narrows_the_feed(client, live, catalogue):
    body = client.get(FEED, params={"category": "outdoors"}).json()
    assert [t["name"] for t in body["tiles"]] == ["Trail 00", "Trail 01", "Trail 02", "Trail 03"]
    assert body["next_cursor"] is None
    assert [c["key"] for c in body["categories"]][:3] == ["food", "coffee", "drinks"]


def test_tiles_carry_our_fields_only(client, live, catalogue):
    tile = client.get(FEED, params={"category": "coffee", "limit": 1}).json()["tiles"][0]
    assert (tile["name"], tile["address"], tile["demo"], tile["cover_url"]) == ("Cafe 00", "City Bowl, Cape Town", False, None)
    for google_field in ("rating", "user_rating_count", "photo_url", "opening_hours"):
        assert google_field not in tile


@pytest.mark.parametrize("params, code", [
    ({"cursor": "not-a-cursor"}, 422),
    ({"category": "spaceships"}, 422),
    ({"limit": 0}, 422),
])
def test_bad_requests_are_refused(client, live, catalogue, params, code):
    assert client.get(FEED, params=params).status_code == code


def test_a_city_we_dont_plan_in_is_not_found(client):
    assert client.get("/api/v1/cities/atlantis/feed").status_code == 404


def test_without_a_google_key_the_feed_shows_labelled_demo_places(client):
    body = client.get(FEED, params={"limit": 60}).json()
    assert body["demo"] is True and body["tiles"] and all(t["demo"] for t in body["tiles"])
    by_name = {t["name"]: t["category"] for t in body["tiles"]}
    assert by_name["Truth Coffee Roasting"] == "coffee"
    assert by_name["Iziko South African Museum"] == "culture"
    assert body["next_cursor"] is None


def test_mix_keeps_the_best_first_and_breaks_up_long_runs():
    ranked = [Ranked(i, "coffee", 10 - i) for i in range(4)] + [Ranked(9, "bars", 1)]
    assert [r.key for r in mix(ranked)] == [0, 1, 9, 2, 3]  # coffee runs out of rivals, so it may repeat
