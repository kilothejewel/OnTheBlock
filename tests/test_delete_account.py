"""Deleting an account (#61)."""

from app.models.chat import Chat, ChatMessage, PlanTrace, PlanVersion, UnansweredQuestion
from app.models.city_request import CityRequest
from app.models.hotspot import Hotspot, user_hotspots
from app.models.itinerary import Itinerary
from app.models.plan_quota import PlanQuotaUsage
from app.models.user import User
from tests.test_user_limits import rate_limits_on  # noqa: F401  (a fixture)
from tests.test_chats import fill_brief, fixed_today, guest_headers, new_chat  # noqa: F401  (fixed_today is autouse)

ME = "/api/v1/auth/me"
PLACE = {"google_place_id": "ChIJdeletetest01", "name": "Test Cafe"}


def register(client, name):
    resp = client.post("/api/v1/auth/register", json={"email": f"{name}@example.com", "username": name, "password": "supersecret123"})
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def delete(client, headers, password="supersecret123"):
    return client.request("DELETE", ME, json={"password": password}, headers=headers)


def test_deleting_removes_the_user_and_everything_theirs(client, auth_headers, db_session):
    chat = new_chat(client, auth_headers)
    fill_brief(client, auth_headers, chat["id"])
    version = db_session.query(PlanVersion).filter_by(chat_id=chat["id"]).first()
    assert client.post("/api/v1/itineraries/", json={"plan_version_id": version.id}, headers=auth_headers).status_code == 201
    assert client.post("/api/v1/hotspots/", json=PLACE, headers=auth_headers).status_code == 201
    client.post("/api/v1/city-requests", json={"text": "Gqeberha please"}, headers=auth_headers)
    user_id = db_session.query(User).filter_by(username="tester").one().id
    db_session.add(UnansweredQuestion(chat_id=chat["id"], question="kids?", reason="no_evidence", level=3))
    db_session.commit()

    resp = delete(client, auth_headers)

    assert resp.status_code == 204
    db_session.expire_all()
    assert db_session.get(User, user_id) is None
    assert db_session.query(Chat).filter_by(user_id=user_id).count() == 0
    for model in (ChatMessage, PlanVersion, PlanTrace, UnansweredQuestion):
        assert db_session.query(model).filter_by(chat_id=chat["id"]).count() == 0, model.__name__
    assert db_session.query(Itinerary).filter_by(user_id=user_id).count() == 0
    assert db_session.query(PlanQuotaUsage).filter_by(user_id=user_id).count() == 0
    assert db_session.execute(user_hotspots.select().where(user_hotspots.c.user_id == user_id)).all() == []
    assert db_session.query(Hotspot).filter_by(google_place_id=PLACE["google_place_id"]).count() == 0
    assert all(r.user_id is None for r in db_session.query(CityRequest))  # kept as anonymous demand
    # the token no longer works
    assert client.get(ME, headers=auth_headers).status_code == 401


def test_another_users_data_and_shared_saved_places_stay(client, auth_headers, db_session):
    other = register(client, "other")
    client.post("/api/v1/hotspots/", json=PLACE, headers=auth_headers)
    client.post("/api/v1/hotspots/", json=PLACE, headers=other)
    other_chat = new_chat(client, other)

    assert delete(client, auth_headers).status_code == 204

    assert db_session.get(Chat, other_chat["id"]) is not None
    assert [h["google_place_id"] for h in client.get("/api/v1/hotspots/", headers=other).json()] == [PLACE["google_place_id"]]


def test_a_wrong_password_deletes_nothing_and_does_not_sign_out(client, auth_headers):
    resp = delete(client, auth_headers, password="not-my-password")
    assert resp.status_code == 403
    assert client.get(ME, headers=auth_headers).status_code == 200


def test_guests_have_no_account_to_delete(client):
    resp = delete(client, guest_headers(client), password="anything")
    assert resp.status_code == 401 and resp.json()["code"] == "account_required"


def test_no_token_is_refused(client):
    assert client.request("DELETE", ME, json={"password": "x"}).status_code in (401, 403)


def test_password_tries_are_rate_limited(client, auth_headers, rate_limits_on):
    for _ in range(5):
        assert delete(client, auth_headers, password="guess").status_code == 403
    assert delete(client, auth_headers, password="guess").status_code == 429
