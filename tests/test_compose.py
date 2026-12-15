"""Compose (#98): the model picks by key from each Slot's top five and writes the copy; code keeps it honest."""

import json
from datetime import date, datetime, timezone

import pytest

import app.schemas.brief as brief_module
from app.schemas.brief import Brief
from app.schemas.llm import ComposedStop, ComposeResult, LLMMeta
from app.services import llm as llm_module
from app.services.compose import compose, compose_one
from app.services.llm import COMPOSE_SYSTEM, FakeLLMClient, LLMChain, RulesLLMClient, _compose_prompt, compose_schema
from app.services.retrieval import GuideSnippet, PlaceCandidate
from app.services.scoring import Parts, Scored
from app.services.skeleton import Slot

TODAY = date(2026, 12, 3)
WIKI = GuideSnippet(text="The cableway runs to the top of Table Mountain, with views over the whole city bowl.",
                    source_title="Cape Town – Wikivoyage", url="https://en.wikivoyage.org/wiki/Cape_Town")


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(brief_module, "utc_now", lambda: datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc))


class AllowAll:
    def take(self, *args, **kwargs):
        return True


def brief():
    return Brief.model_validate({"city": "cape-town", "date": TODAY, "mode": "full_day", "interests": [{"interest": "nature", "weight": 1.0}]})


def slot(kind, interest=None, hour=9):
    start = datetime(2026, 12, 3, hour, 0)
    return Slot(kind, interest, start, start.replace(hour=hour + 2), outdoor=interest == "nature", required=True)


def scored(place_id, name, categories=("park",), snippets=(), score=1.0):
    place = PlaceCandidate(place_id=place_id, google_place_id=f"ChIJ{place_id}", name=name, lat=-33.92, lng=18.42,
                           area_id=None, categories=list(categories), interests=["nature"], confidence=0.9,
                           guide_snippets=list(snippets))
    return Scored(place, score, Parts(interest=score))


SLOTS = [slot("activity", "nature", 9), slot("lunch", None, 12)]
RANKED = {
    0: [scored(1, "Table Mountain", ("mountain",), snippets=[WIKI], score=2.0), scored(2, "Kirstenbosch", score=1.5)],
    1: [scored(3, "Kloof Street House", ("restaurant",), score=1.2), scored(4, "Jason Bakery", ("bakery",), score=1.0)],
}


def chain(*answers):
    return LLMChain([FakeLLMClient("gemini", compose=list(answers))], quota=AllowAll())


def answer(stops, title="Mountains, then lunch"):
    return ComposeResult(title=title, stops=[ComposedStop(**s) for s in stops], meta=LLMMeta(provider="x"))


async def test_the_models_picks_become_stops_with_code_owned_times_and_costs():
    plan = await compose(SLOTS, RANKED, brief(), llm=chain(answer([
        {"slot_id": "s1", "candidate_key": "s1c2", "title": "Kirstenbosch", "why": "Gardens on the mountain's flank."},
        {"slot_id": "s2", "candidate_key": "s2c1", "title": "Kloof Street House", "why": "A long lunch.", "tip": "Book the garden."},
    ])))

    assert plan.title == "Mountains, then lunch" and plan.meta.provider == "gemini"
    assert [s.place.name for s in plan.stops] == ["Kirstenbosch", "Kloof Street House"]
    assert [s.copy_by for s in plan.stops] == ["llm", "llm"]
    assert plan.stops[1].tip == "Book the garden."
    assert plan.stops[0].slot.start.hour == 9 and plan.stops[1].cost.basis
    assert [a.candidate.name for a in plan.stops[0].alternatives] == ["Table Mountain"]
    [leg] = plan.legs  # one leg between the two Stops (#97), leaving when the first Slot ends
    assert leg.mode in ("walk", "e_hailing") and leg.minutes >= 1


async def test_a_key_outside_the_enum_is_retried_once_then_that_slot_gets_the_template(outbound_http, monkeypatch):
    """Through a real provider: the bad Slot costs one repair call, then the rules template fills it."""
    import httpx

    from app.services.llm import GroqLLMClient

    bad = {"title": "t", "stops": {
        "s1": {"choice": "s1c1", "title": "Table Mountain", "why": "Up the cableway for the views.", "tip": None, "source_refs": ["g1"]},
        "s2": {"choice": "s9c9", "title": "Made Up", "why": "Not offered.", "tip": None},
    }}
    outbound_http.respond_with(lambda r: httpx.Response(200, json={
        "choices": [{"message": {"content": json.dumps(bad)}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}))

    plan = await compose(SLOTS, RANKED, brief(), llm=LLMChain([GroqLLMClient(api_key="qk")], quota=AllowAll()))

    assert len(outbound_http.requests) == 2  # the first answer and one repair try
    assert "was invalid" in json.loads(outbound_http.requests[1].content)["messages"][1]["content"]
    assert [(s.place.name, s.copy_by) for s in plan.stops] == [("Table Mountain", "llm"), ("Kloof Street House", "rules")]
    assert plan.template_slots == [1]
    assert plan.stops[1].why == "Stop for lunch at Kloof Street House."


async def test_a_used_snippet_puts_its_source_link_on_the_stop():
    plan = await compose(SLOTS, RANKED, brief(), llm=chain(answer([
        {"slot_id": "s1", "candidate_key": "s1c1", "title": "Table Mountain", "why": "Ride the cableway up.", "source_refs": ["g1"]},
        {"slot_id": "s2", "candidate_key": "s2c1", "title": "Kloof Street House", "why": "Lunch."},
    ])))
    [source] = plan.stops[0].sources
    assert (source.url, source.licence) == (WIKI.url, "CC BY-SA 4.0")
    assert plan.stops[1].sources == []


async def test_a_place_picked_twice_keeps_the_first_slot_and_the_second_gets_its_next_best():
    ranked = {0: RANKED[0], 1: [RANKED[0][0], *RANKED[1]]}  # Table Mountain offered for both
    plan = await compose(SLOTS, ranked, brief(), llm=chain(answer([
        {"slot_id": "s1", "candidate_key": "s1c1", "title": "Table Mountain", "why": "Views."},
        {"slot_id": "s2", "candidate_key": "s2c1", "title": "Table Mountain", "why": "Again."},
    ])))
    assert [s.place.name for s in plan.stops] == ["Table Mountain", "Kloof Street House"]
    assert plan.stops[1].copy_by == "rules"


async def test_a_slot_with_no_candidates_is_left_for_the_validator():
    plan = await compose(SLOTS, {0: RANKED[0], 1: []}, brief(), llm=LLMChain([RulesLLMClient()], quota=AllowAll()))
    assert [s.slot_index for s in plan.stops] == [0] and plan.empty_slots == [1]
    assert plan.meta.provider == "rules" and plan.stops[0].copy_by == "rules"


async def test_compose_one_swaps_in_the_best_place_not_excluded():
    stop = await compose_one(3, SLOTS[0], RANKED[0], brief(), exclude={1}, llm=LLMChain([RulesLLMClient()], quota=AllowAll()))
    assert stop.slot_index == 3 and stop.place.name == "Kirstenbosch"
    assert await compose_one(3, SLOTS[0], RANKED[0], brief(), exclude={1, 2}) is None


async def test_the_model_never_sees_ratings_hours_addresses_scores_or_ids():
    fake = FakeLLMClient("gemini", compose=[answer([{"slot_id": "s1", "candidate_key": "s1c1", "title": "x", "why": "y"},
                                                    {"slot_id": "s2", "candidate_key": "s2c1", "title": "x", "why": "y"}])])
    seen = {}
    original = fake.compose_plan

    async def spy(skeleton, candidates, brief_dict, **kwargs):
        seen["prompt"] = _compose_prompt(skeleton, candidates, brief_dict)
        return await original(skeleton, candidates, brief_dict, **kwargs)

    fake.compose_plan = spy
    await compose(SLOTS, RANKED, brief(), llm=LLMChain([fake], quota=AllowAll()))
    payload = json.loads(seen["prompt"])
    candidate = payload["slots"][0]["candidates"][0]
    assert set(candidate) <= {"key", "name", "category", "area", "snippets", "note"}
    assert "ChIJ" not in seen["prompt"] and "score" not in seen["prompt"] and "rating" not in seen["prompt"]
    assert candidate["snippets"] == [{"key": "g1", "text": WIKI.text}]


def test_prompt_and_schema_snapshot():
    from app.schemas.llm import Candidate, SkeletonSlot, Snippet

    skeleton = [SkeletonSlot(slot_id="s1", kind="activity", start="09:00", interest="nature")]
    offered = {"s1": [Candidate(key="s1c1", name="Table Mountain", category="mountain", snippets=[Snippet(key="g1", text="Cableway.")]),
                      Candidate(key="s1c2", name="Kirstenbosch")]}
    schema = compose_schema(skeleton, offered)
    assert schema == {
        "type": "object", "additionalProperties": False, "required": ["title", "stops"],
        "properties": {
            "title": {"type": "string", "description": "the Plan's title, at most 80 characters"},
            "stops": {"type": "object", "additionalProperties": False, "required": ["s1"], "properties": {"s1": {
                "type": "object", "additionalProperties": False, "required": ["choice", "title", "why", "tip", "source_refs"],
                "properties": {
                    "choice": {"type": "string", "enum": ["s1c1", "s1c2"]},
                    "title": {"type": "string", "description": "the place's name, at most 60 characters"},
                    "why": {"type": "string", "description": "one sentence tied to the Brief"},
                    "tip": {"anyOf": [{"type": "string", "description": "at most 120 characters"}, {"type": "null"}]},
                    "source_refs": {"type": "array", "items": {"type": "string", "enum": ["g1"]}},
                },
            }}},
        },
    }
    assert json.loads(_compose_prompt(skeleton, offered, {"city": "cape-town", "email": "x@y.z"})) == {
        "brief": {"city": "cape-town"},
        "slots": [{"slot_id": "s1", "kind": "activity", "start": "09:00", "interest": "nature", "candidates": [
            {"key": "s1c1", "name": "Table Mountain", "category": "mountain", "snippets": [{"key": "g1", "text": "Cableway."}]},
            {"key": "s1c2", "name": "Kirstenbosch", "snippets": []},
        ]}],
    }
    for rule in ("South African English", "Never state prices, opening hours, ratings", "never generic"):
        assert rule in COMPOSE_SYSTEM


def test_a_slot_without_snippets_has_no_source_refs_field():
    from app.schemas.llm import Candidate, SkeletonSlot

    schema = compose_schema([SkeletonSlot(slot_id="s1", kind="lunch", start="12:00")], {"s1": [Candidate(key="s1c1", name="A")]})
    assert "source_refs" not in schema["properties"]["stops"]["properties"]["s1"]["properties"]


def test_the_old_unverified_path_is_gone():
    from app.services import itinerary

    assert not hasattr(itinerary.ItineraryService, "_validate_and_enrich_items")
    assert "[Unverified]" not in open(itinerary.__file__, encoding="utf-8").read()
    assert not hasattr(llm_module, "AsyncOpenAI")


def test_template_copy_does_not_repeat_an_area_already_in_the_name():
    from app.schemas.llm import Candidate, SkeletonSlot
    from app.services.llm import template_stop
    stop = template_stop(SkeletonSlot(slot_id="s2", kind="activity", start="10:00", interest="history"),
                         Candidate(key="s2c1", name="Bo-Kaap", area="Bo-Kaap"))
    assert "Bo-Kaap in Bo-Kaap" not in stop.why and stop.why.startswith("Bo-Kaap")
    other = template_stop(SkeletonSlot(slot_id="s2", kind="activity", start="10:00", interest="history"),
                          Candidate(key="s2c1", name="Slave Lodge", area="City Bowl"))
    assert "Slave Lodge in City Bowl" in other.why
    garden = template_stop(SkeletonSlot(slot_id="s2", kind="activity", start="10:00", interest="nature"),
                           Candidate(key="s2c1", name="Kirstenbosch National Botanical Garden", area="Kirstenbosch and Table Mountain"))
    assert "Table Mountain" not in garden.why
