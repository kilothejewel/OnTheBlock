"""Changes to a shown Plan (#102): only what was asked changes, and Undo restores a version exactly."""

import json
from datetime import datetime, timezone

import pytest

import app.schemas.brief as brief_module
from app.models.chat import PlanVersion
from app.schemas.chat import StoredStop
from app.schemas.llm import ChangeRequest
from app.services import compose as compose_module
from app.services.costs import UNKNOWN, Cost
from app.services.refine import which_stops

CHATS = "/api/v1/chats"
PRICES = {
    "Kirstenbosch National Botanical Garden": (0, 0), "Bo-Kaap": (0, 0), "Zeitz MOCAA": (200, 250),
    "Truth Coffee Roasting": (60, 90), "Jason Bakery": (50, 80),
    "Mzoli's Place": (100, 150), "Kloof Street House": (250, 350), "Jonkershuis at Groot Constantia": (900, 1200),
}


@pytest.fixture(autouse=True)
def fixed(monkeypatch):
    monkeypatch.setattr(brief_module, "utc_now", lambda: datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc))

    def fake_estimate(fields, kind, city):
        band = PRICES.get(fields["name"])
        return Cost(band[0], band[1], "test") if band else UNKNOWN

    monkeypatch.setattr(compose_module, "estimate_stop", fake_estimate)


def events(resp):
    out = []
    for block in resp.text.split("\n\n"):
        lines = [x for x in block.splitlines() if x and not x.startswith(":")]
        if lines:
            name = next(x[7:] for x in lines if x.startswith("event: "))
            out.append((name, json.loads(next(x[6:] for x in lines if x.startswith("data: ")))))
    return out


def send(client, headers, chat_id, **body):
    resp = client.post(f"{CHATS}/{chat_id}/messages", json=body, headers=headers)
    assert resp.status_code == 200, resp.text
    return events(resp)


def planned(client, headers, budget=1500, interests=("food", "art")):
    chat = client.post(CHATS, json={"city": "cape-town"}, headers=headers).json()
    for chip in ({"field": "budget_amount", "value": budget}, {"field": "interests", "value": list(interests)},
                 {"field": "date", "value": "2026-12-05"}, {"field": "mode", "value": "day"}):
        stream = send(client, headers, chat["id"], chip=chip)
        if any(n == "plan.done" for n, _ in stream):
            return chat["id"], stream
    raise AssertionError("no plan")


def stops_of(stream):
    return [d["stop"]["name"] for n, d in stream if n == "plan.stop"]


def latest(db_session, chat_id):
    db_session.expire_all()
    return db_session.query(PlanVersion).filter_by(chat_id=chat_id).order_by(PlanVersion.created_at.desc()).first()


def test_swapping_a_stop_changes_exactly_that_one(client, auth_headers):
    chat_id, first = planned(client, auth_headers)
    before = stops_of(first)
    lunch = next(i for i, (n, d) in enumerate([x for x in first if x[0] == "plan.stop"]) if d["stop"]["slot_kind"] == "lunch") + 1

    stream = send(client, auth_headers, chat_id, action={"action": "swap_stop", "stop": lunch})

    after = stops_of(stream)
    assert len(after) == len(before)
    changed = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
    assert changed == [lunch - 1]
    change = dict(stream)["plan.change"]
    assert change["summary"] == f"Swapped {before[lunch - 1]} for {after[lunch - 1]}."
    assert [n for n, _ in stream][-2:] == ["message", "message"]  # the summary, then "Happy with this plan…?"


def test_typed_swap_the_lunch_finds_the_lunch_stop(client, auth_headers):
    chat_id, first = planned(client, auth_headers)
    before = stops_of(first)
    stream = send(client, auth_headers, chat_id, content="swap the lunch please")
    after = stops_of(stream)
    kinds = [d["stop"]["slot_kind"] for n, d in first if n == "plan.stop"]
    assert [i for i, (a, b) in enumerate(zip(before, after)) if a != b] == [kinds.index("lunch")]


def test_cheaper_lowers_the_budget_and_the_upper_total(client, auth_headers):
    chat_id, first = planned(client, auth_headers, budget=1500)
    before = dict(first)["plan.done"]["total_max"]

    stream = send(client, auth_headers, chat_id, action={"action": "cheaper"})

    assert dict(stream)["brief"]["brief"]["budget_amount"] == 1120  # 1,500 less 25%, to the nearest R10
    assert dict(stream)["plan.done"]["total_max"] < before
    assert dict(stream)["plan.change"]["summary"].startswith("Budget now R1,120 per person.")


def test_a_change_that_cant_be_met_says_so_and_keeps_the_plan(client, auth_headers, db_session):
    chat_id, first = planned(client, auth_headers, budget=200, interests=("nature",))
    kept = latest(db_session, chat_id).id
    stream = send(client, auth_headers, chat_id, action={"action": "swap_stop", "stop": 9})  # there's no Stop 9
    names = [n for n, _ in stream]
    assert "plan.done" not in names and names[-1] == "message"
    assert "Which stop" in dict(stream)["message"]["text"]
    assert latest(db_session, chat_id).id == kept
    assert client.get(f"{CHATS}/{chat_id}", headers=auth_headers).json()["state"] == "reviewing"


def test_undo_restores_the_previous_version_byte_for_byte(client, auth_headers, db_session):
    chat_id, _ = planned(client, auth_headers)
    original = latest(db_session, chat_id)
    original_data = json.dumps(original.data, sort_keys=True)
    stream = send(client, auth_headers, chat_id, action={"action": "swap_stop", "stop": 1})
    assert dict(stream)["plan.change"]["previous_version_id"] == original.id

    resp = client.post(f"{CHATS}/{chat_id}/revert", json={"version_id": original.id}, headers=auth_headers)

    assert resp.status_code == 201
    restored = latest(db_session, chat_id)
    assert restored.id != original.id and json.dumps(restored.data, sort_keys=True) == original_data
    assert client.get(f"{CHATS}/{chat_id}", headers=auth_headers).json()["state"] == "reviewing"


def test_undo_is_only_for_your_own_chat_and_versions(client, auth_headers):
    chat_id, _ = planned(client, auth_headers)
    other = {"Authorization": f"Bearer {client.post('/api/v1/auth/guest').json()['access_token']}"}
    assert client.post(f"{CHATS}/{chat_id}/revert", json={"version_id": "x"}, headers=other).status_code == 404
    assert client.post(f"{CHATS}/{chat_id}/revert", json={"version_id": "nope"}, headers=auth_headers).status_code == 404


def _stored(kind, title):
    return StoredStop(slot_id="s1", slot_kind=kind, start_time="09:00", title=title)


@pytest.mark.parametrize("change, expected", [
    (ChangeRequest(kind="swap", stops=[2]), [1]),
    (ChangeRequest(kind="swap", stops=[-1]), [2]),
    (ChangeRequest(kind="swap", detail="swap the club"), [2]),
    (ChangeRequest(kind="remove", detail="drop lunch"), [1]),
    (ChangeRequest(kind="swap", detail="not keen on Kirstenbosch"), [0]),
    (ChangeRequest(kind="swap", detail="something else"), []),
])
def test_which_stops_a_change_means(change, expected):
    stops = [_stored("activity", "Kirstenbosch"), _stored("lunch", "Kloof Street House"), _stored("nightlife", "The Gin Bar")]
    assert which_stops(change, stops, [s.title for s in stops]) == expected
