"""
No silent Demo data (#42, ADR 0003): failures are honest errors.

The chat planner's own cases live in tests/test_chats.py: with a Google key an
empty catalogue is an honest error, and without keys every event says Demo.
The LLM chain falling back to the rules client is in tests/test_llm.py.
"""

from sqlalchemy.exc import OperationalError

from app.routers import itineraries as itineraries_router


def test_an_unreachable_database_is_a_readable_503(client, auth_headers, monkeypatch):
    def database_down(*args, **kwargs):
        raise OperationalError("SELECT 1", {}, Exception("could not connect to server"))

    monkeypatch.setattr(itineraries_router, "save_plan", database_down)

    resp = client.post("/api/v1/itineraries/", json={"plan_version_id": "any"}, headers=auth_headers)

    assert resp.status_code == 503
    assert resp.json()["code"] == "database_unavailable"
    assert "could not connect" not in resp.text  # internals stay on the server
