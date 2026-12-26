"""In-app feedback on Stops and Plans (#109)."""

import pytest

from app.models.chat import PlanVersion
from app.models.feedback import PlanFeedback
from app.models.place import Place
from app.models.user import User
from app.services import feedback as service

API = "/api/v1"


def guest(client):
    return {"Authorization": f"Bearer {client.post(f'{API}/auth/guest').json()['access_token']}"}


@pytest.fixture
def sent(monkeypatch, db_session):
    """Messages the webhook would get; the background task runs on the test database."""
    from sqlalchemy.orm import sessionmaker

    messages = []
    monkeypatch.setattr(service, "send", messages.append)
    monkeypatch.setattr(service, "session_factory", sessionmaker(bind=db_session.get_bind()))
    return messages


def plan_for(client, db, headers):
    chat_id = client.post(f"{API}/chats", json={"city": "cape-town"}, headers=headers).json()["id"]
    place = Place(city="cape-town", name="Truth Coffee Roasting", lat=-33.927, lng=18.422, area_id="city-bowl",
                  categories=["cafe"], interests=["coffee"], confidence=0.9)
    db.add(place)
    db.flush()
    stops = [
        {"slot_id": "s1", "slot_kind": "breakfast", "start_time": "09:00", "title": "Coffee at Truth", "catalogue_place_id": place.id},
        {"slot_id": "s2", "slot_kind": "activity", "start_time": "11:00", "title": "Bo-Kaap walk"},
    ]
    version = PlanVersion(chat_id=chat_id, brief_version=1, data={"intro": "", "stops": stops, "notes": []}, trace_id="t123")
    db.add(version)
    db.commit()
    return version.id, place.id


def give(client, headers, **body):
    return client.post(f"{API}/feedback", headers=headers, json=body)


def test_a_guest_can_rate_a_stop(client, db_session):
    me = guest(client)
    pv, place_id = plan_for(client, db_session, me)
    resp = give(client, me, plan_version_id=pv, stop=1, rating="up")
    assert resp.status_code == 200, resp.text
    assert resp.json()["rating"] == "up" and resp.json()["stop"] == 1
    row = db_session.query(PlanFeedback).one()
    assert (row.slot_id, row.catalogue_place_id, row.city, row.trace_id) == ("s1", place_id, "cape-town", "t123")


def test_one_feedback_per_stop_per_plan(client, db_session):
    me = guest(client)
    pv, _ = plan_for(client, db_session, me)
    give(client, me, plan_version_id=pv, stop=1, rating="up")
    resp = give(client, me, plan_version_id=pv, stop=1, rating="down", reasons=["too_expensive", "too_far"], note=" Pricey ")
    assert resp.json()["reasons"] == ["too_expensive", "too_far"] and resp.json()["note"] == "Pricey"
    give(client, me, plan_version_id=pv, rating="up")  # the whole Plan is separate
    rows = db_session.query(PlanFeedback).order_by(PlanFeedback.stop_index).all()
    assert [(r.stop_index, r.rating) for r in rows] == [(0, "up"), (1, "down")]


def test_a_thumbs_up_drops_reasons(client, db_session):
    me = guest(client)
    pv, _ = plan_for(client, db_session, me)
    give(client, me, plan_version_id=pv, stop=2, rating="down", reasons=["closed"], note="Shut")
    body = give(client, me, plan_version_id=pv, stop=2, rating="up", reasons=["closed"], note="x").json()
    assert body["reasons"] == [] and body["note"] is None


def test_only_your_own_plans_and_real_stops(client, db_session):
    me = guest(client)
    pv, _ = plan_for(client, db_session, me)
    assert give(client, guest(client), plan_version_id=pv, stop=1, rating="up").status_code == 404
    assert give(client, me, plan_version_id=pv, stop=3, rating="up").status_code == 404
    assert give(client, me, plan_version_id="nope", rating="up").status_code == 404
    assert give(client, {}, plan_version_id=pv, rating="up").status_code == 401
    assert give(client, me, plan_version_id=pv, stop=1, rating="down", reasons=["boring"]).status_code == 422
    assert give(client, me, plan_version_id=pv, stop=1, rating="down", note="x" * 201).status_code == 422


def test_unsafe_feedback_alerts_the_team_once(client, db_session, sent):
    me = guest(client)
    pv, _ = plan_for(client, db_session, me)
    give(client, me, plan_version_id=pv, stop=1, rating="down", reasons=["unsafe"], note="Dark alley at night")
    assert len(sent) == 1
    assert "Unsafe feedback in cape-town" in sent[0]
    assert "Stop 1: Truth Coffee Roasting" in sent[0] and "Dark alley at night" in sent[0] and "trace t123" in sent[0]
    db_session.expire_all()
    assert db_session.query(PlanFeedback).one().notified_at is not None
    give(client, me, plan_version_id=pv, stop=1, rating="down", reasons=["unsafe", "closed"])
    assert len(sent) == 1  # already sent


def test_other_reasons_send_nothing(client, db_session, sent):
    me = guest(client)
    pv, _ = plan_for(client, db_session, me)
    give(client, me, plan_version_id=pv, stop=1, rating="down", reasons=["not_my_vibe"])
    assert sent == []


def test_the_webhook_gets_the_message(monkeypatch):
    posted = []

    class Ok:
        def raise_for_status(self):
            return None

    monkeypatch.setattr(service.settings, "FEEDBACK_WEBHOOK_URL", "https://hooks.example.com/x")
    monkeypatch.setattr(service.httpx, "post", lambda url, json, timeout: posted.append((url, json)) or Ok())
    service.send("hello")
    assert posted == [("https://hooks.example.com/x", {"text": "hello"})]


def test_without_a_webhook_it_is_logged(monkeypatch, caplog):
    monkeypatch.setattr(service.settings, "FEEDBACK_WEBHOOK_URL", "")
    service.send("Unsafe feedback in cape-town")
    assert "Unsafe feedback in cape-town" in caplog.text


def test_withdraw_and_list(client, db_session):
    me = guest(client)
    pv, _ = plan_for(client, db_session, me)
    give(client, me, plan_version_id=pv, stop=1, rating="up")
    give(client, me, plan_version_id=pv, stop=2, rating="down", reasons=["too_far"])
    listed = client.get(f"{API}/feedback", params={"plan_version_id": pv}, headers=me).json()
    assert [(f["stop"], f["rating"]) for f in listed] == [(1, "up"), (2, "down")]
    assert client.delete(f"{API}/feedback", params={"plan_version_id": pv, "stop": 1}, headers=me).status_code == 204
    assert [f["stop"] for f in client.get(f"{API}/feedback", params={"plan_version_id": pv}, headers=me).json()] == [2]


def test_feedback_follows_a_guest_who_signs_in(client, db_session):
    client.post(f"{API}/auth/register", json={"email": "ann@example.com", "username": "ann", "password": "supersecret123"})
    me = guest(client)
    pv, _ = plan_for(client, db_session, me)
    give(client, me, plan_version_id=pv, stop=1, rating="up")
    resp = client.post(f"{API}/auth/login", headers=me, json={"identifier": "ann", "password": "supersecret123"})
    assert resp.status_code == 200, resp.text
    db_session.expire_all()
    ann = db_session.query(User).filter_by(username="ann").one()
    assert db_session.query(PlanFeedback).one().user_id == ann.id


def test_deleting_an_account_removes_its_feedback(client, db_session):
    token = client.post(f"{API}/auth/register", json={"email": "ann@example.com", "username": "ann", "password": "supersecret123"}).json()["access_token"]
    me = {"Authorization": f"Bearer {token}"}
    pv, _ = plan_for(client, db_session, me)
    give(client, me, plan_version_id=pv, stop=1, rating="up")
    assert client.request("DELETE", f"{API}/auth/me", headers=me, json={"password": "supersecret123"}).status_code == 204
    db_session.expire_all()
    assert db_session.query(PlanFeedback).count() == 0
