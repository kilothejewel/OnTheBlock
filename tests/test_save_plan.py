"""
Saving a Plan to History by its Plan version id (#101).

The server copies the Plan from its own plan_versions row: the client never
sends Stops, so nobody can save made-up places or oversized data.
"""

from app.models.chat import PlanVersion
from app.models.itinerary import Itinerary
from tests.test_chats import CHATS, fill_brief, fixed_today, guest_headers, new_chat, send  # noqa: F401 (fixed_today: autouse)

SAVE = "/api/v1/itineraries/"


def other_headers(client):
    token = client.post("/api/v1/auth/register", json={
        "email": "bob@example.com", "username": "bob", "password": "supersecret123"}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def planned(client, headers):
    """A chat with one Plan on screen; returns (chat id, plan.done event)."""
    chat = new_chat(client, headers)
    stream = fill_brief(client, headers, chat["id"])
    return chat["id"], dict(stream)["plan.done"]


def test_saving_a_plan_version_copies_the_servers_own_plan(client, auth_headers, db_session):
    _, done = planned(client, auth_headers)
    resp = client.post(SAVE, json={"plan_version_id": done["plan_version_id"]}, headers=auth_headers)
    assert resp.status_code == 201
    saved = resp.json()
    version = db_session.get(PlanVersion, done["plan_version_id"])
    stops = version.data["stops"]
    assert saved["title"] == done["title"] and saved["city"] == "cape-town" and saved["currency"] == "ZAR"
    assert saved["destination"] == "Cape Town" and saved["duration_days"] == 1
    assert [i["activity"] for i in saved["items"]] == [s["title"] for s in stops]
    assert [i["time"] for i in saved["items"]] == [s["start_time"] for s in stops]
    assert [i["cost_max"] for i in saved["items"]] == [s["cost_max"] for s in stops]
    row = db_session.get(Itinerary, saved["id"])
    assert row.plan_version_id == done["plan_version_id"]
    assert [t["id"] for t in client.get(SAVE, headers=auth_headers).json()] == [saved["id"]]


def test_a_title_can_be_given_and_is_limited(client, auth_headers):
    _, done = planned(client, auth_headers)
    ok = client.post(SAVE, json={"plan_version_id": done["plan_version_id"], "title": "Sunday with Gran"}, headers=auth_headers)
    assert ok.status_code == 201 and ok.json()["title"] == "Sunday with Gran"
    _, done = planned(client, auth_headers)
    long = client.post(SAVE, json={"plan_version_id": done["plan_version_id"], "title": "x" * 81}, headers=auth_headers)
    assert long.status_code == 422


def test_saving_twice_returns_the_same_trip(client, auth_headers):
    _, done = planned(client, auth_headers)
    first = client.post(SAVE, json={"plan_version_id": done["plan_version_id"]}, headers=auth_headers)
    again = client.post(SAVE, json={"plan_version_id": done["plan_version_id"]}, headers=auth_headers)
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]
    assert len(client.get(SAVE, headers=auth_headers).json()) == 1


def test_another_users_plan_version_is_a_404(client, auth_headers):
    _, done = planned(client, auth_headers)
    resp = client.post(SAVE, json={"plan_version_id": done["plan_version_id"]}, headers=other_headers(client))
    assert resp.status_code == 404
    assert client.post(SAVE, json={"plan_version_id": "no-such-version"}, headers=auth_headers).status_code == 404


def test_posting_items_directly_is_rejected(client, auth_headers):
    old = {"title": "Fake", "destination": "Anywhere", "budget": "$$", "items": [{"day": 1, "activity": "Made up"}]}
    resp = client.post(SAVE, json=old, headers=auth_headers)
    assert resp.status_code == 410 and "plan_version_id" in resp.json()["detail"]
    _, done = planned(client, auth_headers)
    sneaky = client.post(SAVE, json={"plan_version_id": done["plan_version_id"], "items": []}, headers=auth_headers)
    assert sneaky.status_code == 410
    extra = client.post(SAVE, json={"plan_version_id": done["plan_version_id"], "rating": 5}, headers=auth_headers)
    assert extra.status_code == 422
    assert client.get(SAVE, headers=auth_headers).json() == []


def test_a_guest_gets_account_required(client):
    headers = guest_headers(client)
    _, done = planned(client, headers)
    resp = client.post(SAVE, json={"plan_version_id": done["plan_version_id"]}, headers=headers)
    assert resp.status_code == 401 and resp.json()["code"] == "account_required"


def test_looks_good_saves_an_accounts_plan_to_history(client, auth_headers):
    chat_id, done = planned(client, auth_headers)
    [(name, data)] = send(client, auth_headers, chat_id, action={"action": "looks_good"})
    assert name == "message" and data["text"].startswith("Saved to History")
    [trip] = client.get(SAVE, headers=auth_headers).json()
    assert trip["title"] == done["title"]
    # confirming again doesn't save a second copy
    send(client, auth_headers, chat_id, action={"action": "looks_good"})
    assert len(client.get(SAVE, headers=auth_headers).json()) == 1
    assert client.get(f"{CHATS}/{chat_id}", headers=auth_headers).json()["state"] == "confirmed"


def test_a_guests_looks_good_saves_nothing(client):
    headers = guest_headers(client)
    chat_id, _ = planned(client, headers)
    [(_, data)] = send(client, headers, chat_id, action={"action": "looks_good"})
    assert data["account_required"] is True
