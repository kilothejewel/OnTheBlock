"""
The eval harness (#106): golden Briefs through the real planner, with hard checks.

    python -m evals.run                      # replay (default): recorded fixtures, no network, free
    python -m evals.run --mode record        # real Google + LLMs over the fixture catalogue; records LLM responses only
    python -m evals.run --mode live          # real everything against OTB_DATABASE_URL; reports only
    python -m evals.run --update-baseline    # after a deliberate change: commit evals/baseline.json with it

Replay runs each Brief through skeleton → retrieve → score → compose →
validate on an in-memory copy of evals/fixtures/<city>/catalogue.yaml, with
Google's live check answered from the fixture and compose answered by a
recorded LLM response when there is one (evals/fixtures/llm/), else the
rules client. It writes evals/report.md and exits 1 when the pass rate drops
below evals/baseline.json, so CI catches a planner that got worse.
"""

import argparse
import asyncio
import hashlib
import json
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

os.environ.setdefault("OTB_SECRET_KEY", "evals-only")
os.environ.setdefault("OTB_DATABASE_URL", "sqlite://")

import yaml  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures"
BASELINE = ROOT / "baseline.json"
REPORT = ROOT / "report.md"
EVAL_NOW = datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc)  # Briefs are written for this "today"


@dataclass
class Result:
    id: str
    note: str
    passed: bool
    checks: Dict[str, bool] = field(default_factory=dict)
    stops: List[str] = field(default_factory=list)
    total_max: int = 0
    issues: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    ms: float = 0
    error: Optional[str] = None


class Unlimited:
    def take(self, *args, **kwargs):
        return True


class FixturePlaces:
    """
    Google's live check, answered from the fixture (replay) or by Google itself (record). Google's answers
    are never written to disk: its terms don't let us store Places content (ADR 0002), so the fixture's
    hours and ratings are hand-written stand-ins, and only our own LLM responses are recorded.
    """

    def __init__(self, google: Dict[str, dict], record_with=None):
        self.google, self.record_with = google, record_with
        self.live, self.live_key, self.calls = True, "replay", 0

    async def _request(self, method, path, *, field_mask=None, json=None, params=None, api_key=None):
        self.calls += 1
        place_id = path.split("/")[-1]
        if self.record_with is not None:
            answer = await self.record_with._request(method, path, field_mask=field_mask, api_key=self.record_with.live_key)
            self.google[place_id] = answer
            return answer
        if place_id not in self.google:
            from app.services.places import PlacesError

            raise PlacesError(f"no fixture for {place_id}")
        return self.google[place_id]


class ReplayLLM:
    """Compose answered from a recorded response for the same prompt, else the rules client (reported)."""

    name = "replay"
    api_key = "replay"

    def __init__(self, directory: Path, record_with=None):
        from app.services.llm import RulesLLMClient

        self.directory, self.record_with, self.rules = directory, record_with, RulesLLMClient()
        self.hits = self.misses = 0

    @staticmethod
    def key(skeleton, candidates) -> str:
        blob = json.dumps([[s.model_dump() for s in skeleton], {k: [c.model_dump() for c in v] for k, v in candidates.items()}],
                          sort_keys=True, default=str)
        return hashlib.sha256(blob.encode()).hexdigest()[:24]

    def compose_model(self):
        return "replay"

    def intake_model(self):
        return "replay"

    async def compose_plan(self, skeleton, candidates, brief, **kwargs):
        from app.schemas.llm import ComposeResult

        path = self.directory / f"compose-{self.key(skeleton, candidates)}.json"
        if self.record_with is not None:
            result = await self.record_with.compose_plan(skeleton, candidates, brief)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(result.model_dump_json(indent=1), encoding="utf-8")
            return result
        if path.exists():
            self.hits += 1
            return ComposeResult.model_validate_json(path.read_text(encoding="utf-8"))
        self.misses += 1
        return await self.rules.compose_plan(skeleton, candidates, brief)

    async def extract_brief(self, history, brief, **kwargs):
        return await self.rules.extract_brief(history, brief, **kwargs)

    async def answer(self, question, place_name, evidence, **kwargs):
        return await self.rules.answer(question, place_name, evidence, **kwargs)


def load_catalogue(city: str) -> dict:
    return yaml.safe_load((FIXTURES / city / "catalogue.yaml").read_text(encoding="utf-8"))


def _place_rows(city: str, fixture: dict):
    """Places for the fixture catalogue, spread a little around each Area's centre so legs aren't all zero."""
    from app.models.place import Place
    from app.services.areas import areas_for

    centres = {a.slug: (a.lat, a.lng) for a in areas_for(city)}
    rows, google, costs = [], {}, {}
    hours = fixture["hours"]
    for n, entry in enumerate(fixture["places"]):
        name, area, categories, interests, cost, hours_key, rating, reviews = entry[:8]
        status = entry[8] if len(entry) > 8 else "OPERATIONAL"
        lat, lng = centres[area]
        lat, lng = lat + ((n % 5) - 2) * 0.0015, lng + ((n % 3) - 1) * 0.0015
        place_id = f"ChIJeval{city.replace('-', '')}{n:03d}"
        rows.append(Place(id=n + 1, city=city, name=name, lat=lat, lng=lng, area_id=area, categories=list(categories),
                          interests=list(interests), confidence=0.95, google_place_id=place_id))
        google.setdefault(place_id, {
            "id": place_id, "displayName": {"text": name}, "location": {"latitude": lat, "longitude": lng},
            "businessStatus": status, "rating": rating, "userRatingCount": reviews, "regularOpeningHours": hours[hours_key],
        })
        costs[name] = tuple(cost) if cost is not None else None
    return rows, google, costs


def _cost_file(city: str, fixture: dict):
    from app.services.costs import _CostFile

    sourced = {"source_url": "https://github.com/kilothejewel/OnTheBlock/tree/main/evals/fixtures", "checked_on": "2026-12-03"}
    return _CostFile.model_validate({
        "city": city, "currency": "ZAR", "fees": [], "price_level_bands": {}, "category_bands": {}, "defaults": {},
        "e_hailing": {**sourced, **fixture["e_hailing"]}, "parking": {**sourced, **fixture.get("parking", {})},
    })


def check(case: dict, validated, brief, catalogue_ids: set, area_of: Dict[int, str]) -> Dict[str, bool]:
    from app.core.cities import get_city
    from app.services.areas import areas_for
    from app.services.legs import is_night
    from app.services.validate import PRIORITY, totals

    expect = case.get("expect") or {}
    plan = validated.plan
    stops = plan.stops
    low, high, unknown = totals(plan)
    budget = brief.budget_per_person()
    city = get_city(brief.city)
    safe = {a.slug for a in areas_for(brief.city) if a.night_safe}
    names = [s.place.name for s in stops]
    checks = {
        "has_stops": len(stops) >= expect.get("min_stops", 2),
        "from_catalogue": all(s.place.place_id in catalogue_ids for s in stops),
        "no_duplicates": len({s.place.place_id for s in stops}) == len(stops),
        "no_blocking_issues": not [i for i in validated.issues if i.code in PRIORITY],
        "open": all(s.live is None or s.live.reason != "closed" for s in stops),
        "night_safe": all(not is_night(city, s.slot.start) or s.place.area_id in safe for s in stops),
        "within_budget": budget is None or high <= budget,
    }
    if "max_total_zar" in expect:
        checks["max_total"] = high <= expect["max_total_zar"]
    if expect.get("free_only"):
        checks["free_only"] = all(s.cost.known and s.cost.max == 0 for s in stops) and all(leg.mode != "e_hailing" for leg in plan.legs)
    if "must_have_interest" in expect:
        checks["must_have_interest"] = any(expect["must_have_interest"] in s.place.interests for s in stops)
    if "forbid_area" in expect:
        checks["forbid_area"] = all(area_of.get(s.place.place_id) != expect["forbid_area"] for s in stops)
    if "must_include" in expect:
        checks["must_include"] = expect["must_include"] in names
    return checks


async def run_case(case: dict, city: str, fixture: dict, mode: str, llm_dir: Path, record=None) -> Result:
    import app.schemas.brief as brief_module
    from app.core.database import Base
    from app.models.chat import Chat
    from app.models.user import User
    from app.schemas.brief import Brief
    from app.services import compose as compose_module
    from app.services import legs as legs_module
    from app.services import scoring as scoring_module
    from app.services.costs import UNKNOWN, Cost
    from app.services.llm import LLMChain
    from app.services.planner import make_plan
    from app.services.retrieval import LiveChecks

    started = time.perf_counter()
    saved = (brief_module.utc_now, compose_module.estimate_stop, scoring_module.estimate_stop, legs_module.COSTS)
    brief_module.utc_now = lambda: EVAL_NOW
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    rows, google, costs = _place_rows(city, fixture)
    db.add_all(rows)
    user = User(username="eval", email="eval@example.invalid", hashed_password="x")
    db.add(user)
    db.flush()
    chat = Chat(user_id=user.id, city=city, state="planning")
    db.add(chat)
    db.commit()

    def fixture_cost(fields, kind, city_obj):
        band = costs.get(fields["name"])
        return Cost(int(band[0]), int(band[1]), "eval_fixture") if band else UNKNOWN

    compose_module.estimate_stop = fixture_cost  # what Stops cost (compose, validate, refine)
    scoring_module.estimate_stop = fixture_cost  # and price fit when ranking (#94)
    legs_module.COSTS = {**legs_module.COSTS, city: _cost_file(city, fixture)}

    places = FixturePlaces(google, record_with=record.get("places") if record else None)
    llm = LLMChain([ReplayLLM(llm_dir, record_with=record.get("llm") if record else None)], quota=Unlimited())
    try:
        brief = Brief.model_validate({"city": city, **case["brief"]})

        async def emit(event):
            return None

        result = await make_plan(db, chat.id, brief, 1, emit=emit, live=LiveChecks(db, pool="eval", places=places, quota=Unlimited()),
                                 llm=llm, demo=False)
        validated = result.validated
        area_of = {r.id: r.area_id for r in rows}
        checks = check(case, validated, brief, {r.id for r in rows}, area_of)
        from app.services.validate import totals

        _, high, _ = totals(validated.plan)
        return Result(id=case["id"], note=case.get("note", ""), passed=all(checks.values()), checks=checks,
                      stops=[s.place.name for s in validated.plan.stops], total_max=high,
                      issues=[i.code for i in validated.issues], notes=validated.notes,
                      ms=round((time.perf_counter() - started) * 1000, 1))
    except Exception as exc:  # a crash is a failed case, never a crashed run
        return Result(id=case["id"], note=case.get("note", ""), passed=False, error=f"{type(exc).__name__}: {exc}",
                      ms=round((time.perf_counter() - started) * 1000, 1))
    finally:
        db.close()
        engine.dispose()
        brief_module.utc_now, compose_module.estimate_stop, scoring_module.estimate_stop, legs_module.COSTS = saved


def report(results: List[Result], mode: str, baseline: Optional[dict]) -> str:
    passed = sum(r.passed for r in results)
    rate = passed / len(results) if results else 0.0
    lines = [f"# Eval report ({mode})", "",
             f"**{passed} of {len(results)} Briefs passed ({rate:.0%})**"
             + (f"; baseline {baseline['pass_rate']:.0%}" if baseline else ""), "",
             "| Brief | Result | Stops | Max total | Failed checks |", "|---|---|---|---|---|"]
    for r in results:
        failed = ", ".join(k for k, v in r.checks.items() if not v) or (r.error or "")
        lines.append(f"| {r.id}: {r.note} | {'✅' if r.passed else '❌'} | {' → '.join(r.stops) or '—'} | R{r.total_max} | {failed} |")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--mode", choices=["replay", "record", "live"], default="replay")
    parser.add_argument("--briefs", default=str(ROOT / "briefs"))
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args(argv)

    if args.mode == "live":
        print("live mode runs the deployed planner against OTB_DATABASE_URL; use the chat API with real keys instead. "
              "It's reported only, never gating, and not wired up for CI.")
        return 0

    record = None
    if args.mode == "record":
        from app.services.llm import llm as real_llm
        from app.services.places import places_service

        if not places_service.live:
            print("record mode needs OTB_GOOGLE_PLACES_API_KEY (and LLM keys for compose)", file=sys.stderr)
            return 2
        record = {"places": places_service, "llm": real_llm}

    results: List[Result] = []
    for path in sorted(Path(args.briefs).glob("*.yaml")):
        spec = yaml.safe_load(path.read_text(encoding="utf-8"))
        city = spec["city"]
        fixture = load_catalogue(city)
        for case in spec["briefs"]:
            results.append(asyncio.run(run_case(case, city, fixture, args.mode, FIXTURES / "llm", record)))

    baseline = json.loads(BASELINE.read_text()) if BASELINE.exists() else None
    REPORT.write_text(report(results, args.mode, baseline), encoding="utf-8")
    passed = sum(r.passed for r in results)
    rate = passed / len(results) if results else 0.0
    print(REPORT.read_text(encoding="utf-8"))
    for r in results:
        if not r.passed:
            print(f"FAILED {r.id}: {r.error or [k for k, v in r.checks.items() if not v]} stops={r.stops} issues={r.issues}")

    if args.update_baseline:
        BASELINE.write_text(json.dumps({"pass_rate": round(rate, 4), "passed": passed, "total": len(results),
                                        "passing": sorted(r.id for r in results if r.passed)}, indent=2) + "\n")
        print(f"baseline updated: {passed}/{len(results)}")
        return 0
    if baseline and rate + 1e-9 < baseline["pass_rate"]:
        newly = sorted(set(baseline.get("passing", [])) - {r.id for r in results if r.passed})
        print(f"pass rate {rate:.0%} is below the baseline {baseline['pass_rate']:.0%}; newly failing: {', '.join(newly)}", file=sys.stderr)
        return 1
    return 0



if __name__ == "__main__":
    sys.exit(main())
