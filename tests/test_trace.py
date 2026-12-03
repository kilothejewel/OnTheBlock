"""The planner trace (#105): exactly one record per generation, quota counts that match, nothing private."""

import json
from datetime import datetime, timedelta, timezone

import pytest

import app.schemas.brief as brief_module
from app.models.chat import PlanTrace, PlanVersion
from app.models.place import Place
from app.models.quota import QuotaUsage
from app.routers import chats as chats_router
from app.services import places as places_module
from app.services.areas import areas_for
from app.services.trace import Trace, purge_old
from tests.test_chats import fill_brief, new_chat, send

CITY_BOWL = next(a for a in areas_for("cape-town") if a.slug == "city-bowl")
ALWAYS_OPEN = {"periods": [{"open": {"day": 0, "hour": 0, "minute": 0}}]}


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(brief_module, "utc_now", lambda: datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc))


def traces(db, chat_id):
    db.expire_all()
    return db.query(PlanTrace).filter_by(chat_id=chat_id).all()


def test_a_demo_plan_writes_one_trace_linked_to_its_version(client, auth_headers, db_session):
    chat = new_chat(client, auth_headers)
    stream = fill_brief(client, auth_headers, chat["id"])

    [trace] = traces(db_session, chat["id"])
    done = dict(stream)["plan.done"]
    assert done["trace_id"] == trace.id
    assert db_session.get(PlanVersion, done["plan_version_id"]).trace_id == trace.id
    data = trace.data
    assert (trace.outcome, trace.kind, data["demo"]) == ("ok", "plan", True)
    assert data["slots"] and len(data["candidates_per_slot"]) == len(data["slots"])
    assert data["chosen_ids"] and len(data["score_parts_of_chosen"]) == data["stops"]
    assert {"retrieve", "compose", "validate", "total", "intake"} <= set(data["latency_ms"])
    assert data["llm"]["compose"]["provider"] == "rules"
    assert set(data["brief"]) <= {"city", "date", "mode", "area", "interests", "budget_amount", "budget_basis", "party_size",
                                  "start_time", "end_time", "transport", "pace"}


def test_no_places_and_a_change_that_cant_be_met_each_write_one_trace(client, auth_headers, db_session, monkeypatch):
    chat = new_chat(client, auth_headers)
    fill_brief(client, auth_headers, chat["id"])
    send(client, auth_headers, chat["id"], action={"action": "swap_stop", "stop": 9})  # there's no Stop 9
    assert [(t.kind, t.outcome) for t in sorted(traces(db_session, chat["id"]), key=lambda t: t.created_at)] == [
        ("plan", "ok"), ("change", "cant_change")]

    monkeypatch.setattr(places_module.places_service, "api_key", "a-real-looking-key")
    other = new_chat(client, auth_headers)
    fill_brief(client, auth_headers, other["id"])
    assert [t.outcome for t in traces(db_session, other["id"])] == ["no_places"]


def test_an_error_mid_plan_still_writes_exactly_one_trace(client, auth_headers, db_session, monkeypatch):
    async def broken(*args, trace=None, **kwargs):
        trace.data["slots"] = [{"kind": "lunch"}]
        raise RuntimeError("boom")

    monkeypatch.setattr(chats_router, "make_plan", broken)
    chat = new_chat(client, auth_headers)
    stream = fill_brief(client, auth_headers, chat["id"])
    assert dict(stream)["error"]["code"] == "server_error"
    [trace] = traces(db_session, chat["id"])
    assert trace.outcome == "error" and trace.data["slots"] == [{"kind": "lunch"}]


def _catalogue(db):
    rows = [("Truth Coffee", ["coffee", "food"], ["coffee_shop"]), ("Jason Bakery", ["coffee", "food"], ["bakery"]),
            ("Company's Garden", ["nature"], ["park"]), ("Green Point Park", ["nature"], ["park"]),
            ("Kloof Street House", ["food"], ["restaurant"]), ("Mama Africa", ["food"], ["restaurant"]),
            ("Bree Street Eatery", ["food"], ["restaurant"]), ("The Test Kitchen", ["food"], ["restaurant"])]
    places = []
    for n, (name, interests, categories) in enumerate(rows):
        place = Place(city="cape-town", name=name, lat=CITY_BOWL.lat + n * 0.001, lng=CITY_BOWL.lng, area_id="city-bowl",
                      categories=categories, interests=interests, confidence=0.9, google_place_id=f"ChIJtest{n}")
        db.add(place)
        places.append(place)
    db.commit()
    return {p.google_place_id: p for p in places}


def test_trace_quota_counts_match_quota_usage(client, auth_headers, db_session, monkeypatch):
    places = _catalogue(db_session)
    service = places_module.places_service
    monkeypatch.setattr(service, "api_key", "a-real-looking-key")

    async def details(method, path, *, field_mask=None, json=None, params=None, api_key=None):
        place = places[path.split("/")[-1]]
        return {"id": place.google_place_id, "displayName": {"text": place.name},
                "location": {"latitude": place.lat, "longitude": place.lng}, "businessStatus": "OPERATIONAL",
                "rating": 4.5, "userRatingCount": 300, "regularOpeningHours": ALWAYS_OPEN}

    monkeypatch.setattr(service, "_request", details)
    chat = new_chat(client, auth_headers)
    stream = fill_brief(client, auth_headers, chat["id"])
    assert "plan.done" in dict(stream), stream

    [trace] = traces(db_session, chat["id"])
    calls = trace.data["google_calls"]["details_enterprise"]
    used = db_session.query(QuotaUsage).filter_by(resource="google.details_enterprise", period="day", pool="all").one().used
    assert calls == used > 0
    assert trace.data["confirmed_stops"] == trace.data["stops"]
    assert "live_check" in trace.data["latency_ms"]


def test_traces_hold_no_keys_or_emails(client, auth_headers, db_session, monkeypatch):
    monkeypatch.setattr(places_module.places_service, "api_key", "AIzaSECRETKEY123")
    chat = new_chat(client, auth_headers)
    fill_brief(client, auth_headers, chat["id"])
    [trace] = traces(db_session, chat["id"])
    text = json.dumps(trace.data)
    assert "AIzaSECRETKEY123" not in text and "tester@example.com" not in text and "tester" not in text


def test_finish_writes_once_and_old_traces_are_purged(db_session):
    trace = Trace(None, "cape-town")
    trace.finish(db_session, "ok")
    trace.finish(db_session, "error")
    assert db_session.query(PlanTrace).filter_by(id=trace.id).one().outcome == "ok"

    old = PlanTrace(id="old", chat_id=None, city="cape-town", kind="plan", outcome="ok", total_ms=1, data={},
                    created_at=datetime.utcnow() - timedelta(days=31))
    db_session.add(old)
    db_session.commit()
    assert purge_old(db_session) == 1
    db_session.commit()
    assert db_session.get(PlanTrace, "old") is None and db_session.get(PlanTrace, trace.id) is not None

