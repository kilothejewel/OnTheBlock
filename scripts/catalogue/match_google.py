"""
Give catalogue places their Google place IDs, for free (#120).

    python -m scripts.catalogue.match_google --city cape-town [--limit 1000] [--report report.json]

Runs in a GitHub Action (.github/workflows/google-matching.yml) with the
otb-matching key, after the catalogue job (#119), never on the API host.

For each place without an ID (or matched more than 12 months ago) it asks
Text Search (New) for IDs only: field mask `places.id`, which is the Text
Search Essentials (IDs Only) SKU, free with no monthly cap. Anything wider
would leave the free SKU, so the mask is a constant and a test pins it.

- textQuery: "name, Area, city"; locationRestriction: a 100 m box around the
  catalogue point; includedType + strictTypeFiltering when the place's own
  category is a Google type of its Interest.
- Exactly one result: stored (Google's terms allow storing place IDs).
  None or several: left unmatched and retried after 30 days. An unmatched
  place is never a planner candidate.
- Each call takes "google.text_ids" from the quota guard (#121); when it's
  refused the run stops cleanly and the next run carries on.
- The live check (#93) verifies each match later for free (name and
  location) and unlinks a wrong one.
"""

import argparse
import json
import logging
import math
import os
import sys
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import or_  # noqa: E402

from app.core.cities import CITIES  # noqa: E402
from app.models.place import Place  # noqa: E402
from app.services.areas import areas_for  # noqa: E402
from app.services.interests import INTERESTS  # noqa: E402

log = logging.getLogger("catalogue.match_google")

SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
FIELD_MASK = "places.id"  # IDs Only: the free SKU. Never widen it.
QUOTA_RESOURCE = "google.text_ids"
BOX_M = 100  # half the side of the search box around the catalogue point
REMATCH_AFTER = timedelta(days=365)
RETRY_UNMATCHED_AFTER = timedelta(days=30)

# search(body) -> the place IDs Google returned for one Text Search request.
Search = Callable[[Dict], List[str]]


@dataclass
class Report:
    city: str
    tried: int = 0
    matched: int = 0
    ambiguous: int = 0  # several results: unmatched on purpose
    no_result: int = 0
    errors: int = 0
    stopped_by_quota: bool = False
    by_interest: Dict[str, Dict[str, int]] = field(default_factory=dict)  # interest -> {"tried", "matched"}

    def count(self, interests: List[str], matched: bool) -> None:
        for interest in interests or ["(none)"]:
            row = self.by_interest.setdefault(interest, {"tried": 0, "matched": 0})
            row["tried"] += 1
            row["matched"] += int(matched)

    def to_dict(self) -> Dict:
        out = asdict(self)
        out["match_rate"] = round(self.matched / self.tried, 3) if self.tried else None
        return out


def box(lat: float, lng: float, half_m: float = BOX_M) -> Dict:
    """A locationRestriction rectangle of +-half_m metres around a point."""
    dlat = half_m / 111_320
    dlng = half_m / (111_320 * max(math.cos(math.radians(lat)), 0.01))
    return {"rectangle": {
        "low": {"latitude": lat - dlat, "longitude": lng - dlng},
        "high": {"latitude": lat + dlat, "longitude": lng + dlng},
    }}


def google_type(place: Place) -> Optional[str]:
    """The place's own category when it's a Google type of one of its Interests (else no type filter)."""
    allowed = {t for key in place.interests or [] if key in INTERESTS for t in INTERESTS[key].included_types}
    return next((c for c in place.categories or [] if c in allowed), None)


def request_body(place: Place) -> Dict:
    city = CITIES[place.city]
    area = next((a.name for a in areas_for(place.city) if a.slug == place.area_id), None)
    body = {
        "textQuery": ", ".join(part for part in (place.name, area, city.name) if part),
        "locationRestriction": box(place.lat, place.lng),
        "regionCode": city.country_code,
        "languageCode": "en",
        "pageSize": 2,  # two is enough to tell "exactly one" from "several"
    }
    kind = google_type(place)
    if kind:
        body["includedType"] = kind
        body["strictTypeFiltering"] = True
    return body


def due(session, city: str, now: datetime, limit: int) -> List[Place]:
    """Places to try now: never matched (and not waiting to retry), or matched over a year ago."""
    today = now.date()
    return (
        session.query(Place)
        .filter(Place.city == city)
        .filter(or_(
            (Place.google_place_id.is_(None)) & (or_(Place.skip_until.is_(None), Place.skip_until <= today)),
            (Place.google_place_id.isnot(None)) & (Place.google_matched_at < now - REMATCH_AFTER),
        ))
        .order_by(Place.id)
        .limit(limit)
        .all()
    )


def run(session, city: str, search: Search, quota, limit: int = 1000, now: Optional[datetime] = None) -> Report:
    now = now or datetime.utcnow()
    report = Report(city=city)
    for place in due(session, city, now, limit):
        if not quota.take(QUOTA_RESOURCE):
            report.stopped_by_quota = True
            log.info("quota guard said stop; the next run carries on")
            break
        report.tried += 1
        try:
            ids = search(request_body(place))
        except Exception as exc:  # one bad request shouldn't stop the run
            report.errors += 1
            log.warning("search failed for place %s: %s", place.id, exc)
            continue
        if len(ids) == 1:
            place.google_place_id = ids[0]
            place.google_matched_at = now
            place.skip_until = None
            report.matched += 1
        else:
            place.skip_until = (now + RETRY_UNMATCHED_AFTER).date()
            if place.google_matched_at and place.google_place_id:
                # A stale match that no longer resolves cleanly: unlink it.
                place.google_place_id = None
                place.google_matched_at = None
            if ids:
                report.ambiguous += 1
            else:
                report.no_result += 1
        report.count(place.interests, len(ids) == 1)
        session.commit()
    return report


def http_search(api_key: str) -> Search:
    import httpx

    client = httpx.Client(timeout=15)

    def search(body: Dict) -> List[str]:
        response = client.post(
            SEARCH_URL, json=body,
            headers={"X-Goog-Api-Key": api_key, "X-Goog-FieldMask": FIELD_MASK, "Content-Type": "application/json"},
        )
        response.raise_for_status()
        return [p["id"] for p in response.json().get("places", []) if p.get("id")]

    return search


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Match catalogue places to Google place IDs (IDs Only, free).")
    parser.add_argument("--city", required=True, choices=sorted(CITIES))
    parser.add_argument("--limit", type=int, default=1000, help="Most places to try this run")
    parser.add_argument("--report", default=None, help="Write the report as JSON to this file")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    api_key = os.environ.get("OTB_GOOGLE_MATCHING_KEY")
    if not api_key:
        log.error("OTB_GOOGLE_MATCHING_KEY isn't set (the otb-matching key, #44)")
        return 2

    from app.core.database import SessionLocal
    from app.services.quota import quota

    session = SessionLocal()
    try:
        report = run(session, args.city, http_search(api_key), quota, limit=args.limit)
    finally:
        session.close()
    text = json.dumps(report.to_dict(), indent=2)
    print(text)
    if args.report:
        Path(args.report).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
