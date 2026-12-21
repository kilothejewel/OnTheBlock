"""The chat API (#100): create, read, and one message per turn streamed as Server-Sent Events."""

import json
from datetime import datetime, timezone

import pytest

import app.schemas.brief as brief_module
from app.models.chat import PlanVersion
from app.services import places as places_module

CHATS = "/api/v1/chats"


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(brief_module, "utc_now", lambda: datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc))


def events(resp):
    """The SSE body as [(event name, data dict)], skipping keep-alive comments."""
    out = []
    for block in resp.text.split("\n\n"):
        lines = [line for line in block.splitlines() if line and not line.startswith(":")]
        if not lines:
            continue
        name = next(line[len("event: "):] for line in lines if line.startswith("event: "))
        data = json.loads(next(line[len("data: "):] for line in lines if line.startswith("data: ")))
        out.append((name, data))
    return out


def send(client, headers, chat_id, **body):
    resp = client.post(f"{CHATS}/{chat_id}/messages", json=body, headers=headers)
    assert resp.status_code == 200, resp.text
    return events(resp)


def new_chat(client, headers, city="cape-town"):
    resp = client.post(CHATS, json={"city": city}, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def fill_brief(client, headers, chat_id):
    """Answer the questions with chips until the planner runs (the interests can settle day or night)."""
    for chip in ({"field": "budget_amount", "value": 1000}, {"field": "interests", "value": ["nature", "food"]},
                 {"field": "date", "value": "2026-12-05"}, {"field": "mode", "value": "day"}):
        stream = send(client, headers, chat_id, chip=chip)
        if any(name in ("plan.done", "error") for name, _ in stream):
            return stream
    raise AssertionError("the planner never ran")


def guest_headers(client):
    token = client.post("/api/v1/auth/guest").json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_a_new_chat_starts_collecting_with_just_the_city(client, auth_headers):
    chat = new_chat(client, auth_headers)
    assert chat["state"] == "collecting" and chat["brief"] == {"city": "cape-town"}
    assert client.get(f"{CHATS}/{chat['id']}", headers=auth_headers).json()["id"] == chat["id"]
    assert client.post(CHATS, json={"city": "atlantis"}, headers=auth_headers).status_code == 422


def test_end_to_end_demo_plan_streams_status_brief_stops_and_a_review_question(client, auth_headers):
    chat = new_chat(client, auth_headers)

    first = send(client, auth_headers, chat["id"], chip={"field": "budget_amount", "value": 1000})
    assert [name for name, _ in first] == ["brief", "message"]
    assert first[0][1]["brief"]["budget_amount"] == 1000 and first[1][1]["chips"]  # the next question, with chips

    stream = fill_brief(client, auth_headers, chat["id"])
    names = [name for name, _ in stream]
    assert names[0] == "brief" and "status" in names
    assert names.count("plan.stop") >= 2 and names[-2:] == ["plan.done", "message"]
    stops = [data["stop"] for name, data in stream if name == "plan.stop"]
    assert [s["index"] for s in stops] == list(range(1, len(stops) + 1))
    assert all(data["demo"] for _, data in stream)
    assert stops[0]["maps_url"].startswith("https://www.google.com/maps/search/") and stops[0]["why"]
    done = dict(stream)["plan.done"]
    assert done["currency"] == "ZAR" and done["plan_version_id"]
    assert dict(stream)["message"]["text"] == "Happy with this plan, or want to change something?"

    after = client.get(f"{CHATS}/{chat['id']}", headers=auth_headers).json()
    assert after["state"] == "reviewing" and len(after["plan_versions"]) == 1
    assert after["brief"]["interests"] and [m["role"] for m in after["messages"]][:2] == ["user", "assistant"]


def test_stored_plans_keep_ids_and_our_own_fields_only(client, auth_headers, db_session):
    chat = new_chat(client, auth_headers)
    fill_brief(client, auth_headers, chat["id"])
    [version] = db_session.query(PlanVersion).filter_by(chat_id=chat["id"]).all()
    stop = version.data["stops"][0]
    assert set(stop) <= {"slot_id", "slot_kind", "day", "start_time", "end_time", "catalogue_place_id", "google_place_id",
                         "title", "description", "cost_min", "cost_max", "cost_basis", "badges", "travel_to_next"}
    assert "rating" not in json.dumps(version.data)


def test_looks_good_confirms_and_a_guest_is_asked_to_sign_up(client):
    headers = guest_headers(client)
    chat = new_chat(client, headers)
    fill_brief(client, headers, chat["id"])
    [(name, data)] = send(client, headers, chat["id"], action={"action": "looks_good"})
    assert name == "message" and data["account_required"] is True
    assert client.get(f"{CHATS}/{chat['id']}", headers=headers).json()["state"] == "confirmed"


def test_typed_text_goes_through_understanding(client, auth_headers):
    chat = new_chat(client, auth_headers)
    stream = send(client, auth_headers, chat["id"], content="hello")
    assert stream[0] == ("status", {"type": "status", "text": "Understanding…", "demo": True})
    assert ("message", "Hi! Let's plan something good.") in [(n, d.get("text")) for n, d in stream]


def test_a_question_we_cant_answer_gets_an_honest_fallback(client, auth_headers):
    chat = new_chat(client, auth_headers)
    fill_brief(client, auth_headers, chat["id"])
    stream = send(client, auth_headers, chat["id"], content="Is stop 2 good for kids?")  # by number: the Demo plan's places can change
    fallback = dict(stream)["fallback"]
    assert fallback["level"] == 3 and "won't guess" in fallback["text"]


def test_another_users_chat_is_a_404(client, auth_headers):
    chat = new_chat(client, auth_headers)
    other = guest_headers(client)
    assert client.get(f"{CHATS}/{chat['id']}", headers=other).status_code == 404
    assert client.post(f"{CHATS}/{chat['id']}/messages", json={"content": "hi"}, headers=other).status_code == 404
    assert client.get(f"{CHATS}/no-such-chat", headers=auth_headers).status_code == 404


def test_no_token_is_a_401(client):
    assert client.post(CHATS, json={"city": "cape-town"}).status_code == 401
    assert client.post(f"{CHATS}/x/messages", json={"content": "hi"}).status_code == 401


def test_a_guest_can_make_a_plan(client):
    headers = guest_headers(client)
    chat = new_chat(client, headers)
    names = [name for name, _ in fill_brief(client, headers, chat["id"])]
    assert "plan.done" in names


def test_the_stream_is_not_buffered(client, auth_headers):
    chat = new_chat(client, auth_headers)
    resp = client.post(f"{CHATS}/{chat['id']}/messages", json={"content": "hi"}, headers=auth_headers)
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers["cache-control"] == "no-cache" and resp.headers["x-accel-buffering"] == "no"


def test_a_message_must_be_exactly_one_kind(client, auth_headers):
    chat = new_chat(client, auth_headers)
    url = f"{CHATS}/{chat['id']}/messages"
    assert client.post(url, json={}, headers=auth_headers).status_code == 422
    assert client.post(url, json={"content": "hi", "action": {"action": "looks_good"}}, headers=auth_headers).status_code == 422


def test_with_a_google_key_an_empty_catalogue_is_an_honest_error_never_demo_data(client, auth_headers, monkeypatch, outbound_http):
    monkeypatch.setattr(places_module.places_service, "api_key", "a-real-looking-key")
    chat = new_chat(client, auth_headers)
    stream = fill_brief(client, auth_headers, chat["id"])
    error = dict(stream)["error"]
    assert error["code"] == "no_places" and error["demo"] is False and "Cape Town" in error["message"]
    assert "plan.stop" not in dict(stream)
    assert client.get(f"{CHATS}/{chat['id']}", headers=auth_headers).json()["state"] == "collecting"
    assert outbound_http.requests == []  # nothing to check live, so no Google call


def test_the_openapi_schema_documents_every_event(client):
    schema = client.get("/api/v1/openapi.json").json()
    stream = schema["components"]["schemas"]["ChatEventStream"]
    refs = {item["$ref"].rsplit("/", 1)[-1] for item in stream["properties"]["event"]["oneOf"]}
    assert refs == {"StatusEvent", "BriefEvent", "MessageEvent", "StopEvent", "PlanChangeEvent", "PlanDoneEvent", "AnswerEvent", "FallbackEvent",
                    "ErrorEvent"}


def test_demo_pool_uses_real_areas_so_sourced_fees_apply():
    from app.core.cities import get_city
    from app.services.costs import estimate_stop
    from app.schemas.brief import Brief
    from app.services.planner import demo_pool
    pool = {p.name: p for p in demo_pool(Brief.model_construct(city="cape-town"))}
    garden = pool["Kirstenbosch National Botanical Garden"]
    assert garden.area_id == "kirstenbosch"
    cost = estimate_stop({"name": garden.name, "area": garden.area_id, "categories": garden.categories},
                         "activity", get_city("cape-town"))
    assert cost.basis == "fee_table" and cost.min == 110
    assert "nature" not in pool["Bo-Kaap"].interests and "history" in pool["Bo-Kaap"].interests


def test_demo_places_match_interests_by_their_types_too():
    """A Demo museum is found for "museums", not only for its broad category (art, history)."""
    from app.schemas.brief import Brief
    from app.services.planner import demo_pool
    pool = {p.name: p for p in demo_pool(Brief.model_construct(city="cape-town"))}
    assert "museums" in pool["Iziko South African Museum"].interests
    assert {"art", "museums"} <= set(pool["Zeitz MOCAA"].interests)
    assert "hiking" in pool["Lion's Head"].interests
    assert "markets" in pool["Mojo Market"].interests


def test_a_demo_museum_request_gets_a_priced_museum_stop(client):
    headers = guest_headers(client)
    chat = new_chat(client, headers)
    stream = send(client, headers, chat["id"],
                  content="Saturday day out in the City Bowl, R600 each for two of us, coffee and a museum, no car")
    stops = [data["stop"] for name, data in stream if name == "plan.stop"]
    done = dict(stream)["plan.done"]
    museum = next(s for s in stops if s["name"] in ("Iziko South African Museum", "Zeitz MOCAA"))
    assert museum["cost_basis"] == "fee_table" and museum["cost_min"] > 0
    assert not any("museums" in note for note in done["notes"])
    assert not {s["area"] for s in stops} & {"Sea Point", "Camps Bay"}  # kept to the City Bowl and its neighbours
