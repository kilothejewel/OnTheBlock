"""Matching catalogue places to Google place IDs with the free IDs-only search (#120)."""

import ast
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from app.models.place import Place
from scripts.catalogue import match_google
from scripts.catalogue.match_google import FIELD_MASK, box, request_body, run

NOW = datetime(2026, 12, 3, 8, 0)


class Quota:
    def __init__(self, allow=10_000):
        self.left, self.taken = allow, []

    def take(self, resource, n=1, pool="users"):
        self.taken.append(resource)
        if self.left <= 0:
            return False
        self.left -= 1
        return True


def add(db, name, **fields):
    place = Place(city=fields.pop("city", "cape-town"), name=name, lat=fields.pop("lat", -33.9249), lng=fields.pop("lng", 18.4241),
                  categories=fields.pop("categories", ["park"]), interests=fields.pop("interests", ["nature"]), **fields)
    db.add(place)
    db.commit()
    return place


def answers(mapping):
    """A fake search: place name (start of textQuery) -> list of IDs; records each request body."""
    sent = []

    def search(body):
        sent.append(body)
        name = body["textQuery"].split(",")[0]
        result = mapping[name]
        if isinstance(result, Exception):
            raise result
        return result

    return search, sent


def test_one_result_is_stored_and_zero_or_several_stay_unmatched(db_session):
    one = add(db_session, "Kirstenbosch")
    none = add(db_session, "Nowhere Park")
    two = add(db_session, "Company's Garden")
    search, _ = answers({"Kirstenbosch": ["ChIJkirst"], "Nowhere Park": [], "Company's Garden": ["ChIJa", "ChIJb"]})

    report = run(db_session, "cape-town", search, Quota(), now=NOW)

    assert (one.google_place_id, one.google_matched_at) == ("ChIJkirst", NOW)
    assert none.google_place_id is None and two.google_place_id is None
    assert none.skip_until == date(2027, 1, 2) and two.skip_until == date(2027, 1, 2)  # retried after 30 days
    assert (report.tried, report.matched, report.no_result, report.ambiguous) == (3, 1, 1, 1)
    assert report.by_interest["nature"] == {"tried": 3, "matched": 1}
    assert report.to_dict()["match_rate"] == 0.333


def test_the_field_mask_is_ids_only():
    # Anything wider than places.id leaves the free Text Search Essentials (IDs Only) SKU.
    assert FIELD_MASK == "places.id"
    source = Path(match_google.__file__).read_text(encoding="utf-8")
    masks = [node.value for node in ast.walk(ast.parse(source))
             if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith("places.")]
    assert masks == ["places.id"]


def test_the_request_is_a_100m_box_named_with_its_area_and_city(db_session):
    place = add(db_session, "Truth Coffee", categories=["cafe"], interests=["coffee"], area_id="city-bowl")

    body = request_body(place)

    assert body["textQuery"] == "Truth Coffee, City Bowl, Cape Town"
    rect = body["locationRestriction"]["rectangle"]
    assert rect == box(place.lat, place.lng)["rectangle"]
    height_m = (rect["high"]["latitude"] - rect["low"]["latitude"]) * 111_320
    assert height_m == pytest.approx(200, abs=1)
    assert (body["includedType"], body["strictTypeFiltering"]) == ("cafe", True)


def test_no_type_filter_when_the_category_isnt_a_google_type(db_session):
    place = add(db_session, "Some Trail", categories=["recreational_trail_or_path"], interests=["hiking"])
    body = request_body(place)
    assert "includedType" not in body and "strictTypeFiltering" not in body


def test_recent_matches_and_places_waiting_to_retry_are_skipped(db_session):
    add(db_session, "Matched", google_place_id="ChIJok", google_matched_at=NOW - timedelta(days=30))
    add(db_session, "Waiting", skip_until=date(2026, 12, 20))
    add(db_session, "Elsewhere", city="durban", lat=-29.86, lng=31.02)
    search, sent = answers({})

    report = run(db_session, "cape-town", search, Quota(), now=NOW)

    assert sent == [] and report.tried == 0


def test_a_match_older_than_a_year_is_checked_again_and_unlinked_if_unclear(db_session):
    stale = add(db_session, "Old Bar", categories=["bar"], interests=["bars"],
                google_place_id="ChIJold", google_matched_at=NOW - timedelta(days=400))
    search, _ = answers({"Old Bar": ["ChIJx", "ChIJy"]})

    run(db_session, "cape-town", search, Quota(), now=NOW)

    assert stale.google_place_id is None and stale.skip_until == date(2027, 1, 2)


def test_the_quota_guard_stops_the_run_cleanly(db_session):
    for n in range(5):
        add(db_session, f"Park {n}")
    search, sent = answers({f"Park {n}": [f"ChIJ{n}"] for n in range(5)})
    quota = Quota(allow=2)

    report = run(db_session, "cape-town", search, quota, now=NOW)

    assert len(sent) == 2 and report.matched == 2 and report.stopped_by_quota
    assert set(quota.taken) == {"google.text_ids"}
    # the next run carries on with the rest
    report = run(db_session, "cape-town", search, Quota(), now=NOW)
    assert report.matched == 3


def test_one_failed_request_doesnt_stop_the_run(db_session):
    add(db_session, "Broken")
    fine = add(db_session, "Fine")
    search, _ = answers({"Broken": RuntimeError("503"), "Fine": ["ChIJfine"]})

    report = run(db_session, "cape-town", search, Quota(), now=NOW)

    assert report.errors == 1 and fine.google_place_id == "ChIJfine"


def test_main_needs_the_matching_key(monkeypatch):
    monkeypatch.delenv("OTB_GOOGLE_MATCHING_KEY", raising=False)
    assert match_google.main(["--city", "cape-town"]) == 2
