"""The typed Plan contract: old saved Plans still load, and OpenAPI shows the Stop and the save body (#101)."""

import pytest

from app.models.itinerary import Itinerary
from app.models.user import User

def test_plans_saved_before_stops_were_typed_still_load(client, auth_headers, db_session):
    user = db_session.query(User).filter_by(username="tester").one()
    db_session.add(Itinerary(
        user_id=user.id,
        title="Old Plan",
        destination="Tokyo",
        budget="$$",
        duration_days=1,
        items=[
            {"day": 1, "activity": "Ramen", "estimated_cost": 12.75, "location": "Ichiran", "rating": 4.4},
            {"day": 1, "activity": "Walk", "estimated_cost": "free", "price_level": "PRICE_LEVEL_MODERATE"},
            {"day": 2, "description": "No activity key"},
        ],
    ))
    db_session.commit()

    resp = client.get("/api/v1/itineraries/", headers=auth_headers)

    assert resp.status_code == 200, resp.text
    items = resp.json()[0]["items"]
    assert [item["estimated_cost"] for item in items] == [13, 0, 0]
    assert items[0]["rating"] == 4.4  # unknown keys from old Plans come back as they were
    assert items[1]["price_level"] is None
    assert items[2]["activity"] == ""


def test_openapi_shows_the_stop_and_a_typed_generate_response(client):
    schema = client.get("/api/v1/openapi.json").json()

    stop = schema["components"]["schemas"]["Stop"]
    assert {"day", "activity", "estimated_cost", "google_place_id", "verified", "category"} <= set(stop["properties"])
    assert stop["properties"]["estimated_cost"]["minimum"] == 0

    generated = schema["paths"]["/api/v1/itineraries/generate"]["post"]["responses"]["200"]
    assert generated["content"]["application/json"]["schema"] == {"$ref": "#/components/schemas/GeneratedItinerary"}

    save = schema["paths"]["/api/v1/itineraries/"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    assert save == {"$ref": "#/components/schemas/PlanSave"}
    assert set(schema["components"]["schemas"]["PlanSave"]["properties"]) == {"plan_version_id", "title"}
