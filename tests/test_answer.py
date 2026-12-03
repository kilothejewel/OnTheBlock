"""Answers about places (#169): only from evidence, checked in code, or an honest "don't know"."""

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
import yaml

import app.schemas.brief as brief_module
from app.models.chat import Chat, ChatMessage, PlanVersion
from app.models.place import Place
from app.routers import chats as chats_router
from app.schemas.brief import Brief
from app.schemas.llm import AnswerResult, LLMMeta, PlaceRef
from app.services import places as places_module
from app.services.answer import PlaceInPlan, answer, evidence_for, links_for, resolve_place, verify
from app.services.costs import Cost
from app.services.llm import FakeLLMClient, LLMChain, RulesLLMClient
from app.services.retrieval import LiveDetails, PlaceCandidate

EVAL = yaml.safe_load((Path(__file__).resolve().parents[1] / "evals" / "answers" / "cpt-001.yaml").read_text(encoding="utf-8"))


class AllowAll:
    def take(self, *a, **k):
        return True


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(brief_module, "utc_now", lambda: datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc))


def brief():
    return Brief.model_validate({"city": "cape-town", "date": date(2026, 12, 5), "mode": "full_day"})


def eval_plan():
    """cpt-001's Stops as the router sees them, with their recorded live checks."""
    items, lives = [], []
    for i, s in enumerate(EVAL["plan"]["stops"]):
        place = PlaceCandidate(place_id=i + 1, google_place_id=f"ChIJ{i}", name=s["name"], lat=-33.93, lng=18.42,
                               area_id=s["area"], categories=s["categories"], interests=[], confidence=0.9, website=s.get("website"))
        cost = Cost(*s["cost"], "test") if s["cost"] else Cost(None, None, "unknown")
        items.append(PlaceInPlan(index=i, name=s["name"], place=place, cost=cost, start_time=s["start_time"]))
        live = s["live"]
        lives.append(LiveDetails(confirmed=True, rating=live["rating"], user_rating_count=live["user_rating_count"], phone=live["phone"],
                                 opening_hours={"weekdayDescriptions": live["hours"]}) if live else None)
    return items, lives


@pytest.mark.parametrize("case", EVAL["questions"], ids=[c["q"] for c in EVAL["questions"]])
async def test_recorded_questions_over_cpt_001_are_answered_from_evidence_or_declined(case):
    items, lives = eval_plan()
    item = resolve_place(items, None, case["q"])
    assert item is not None, "the question names one of the Plan's places"
    live = lives[item.index]
    evidence = evidence_for(item, brief(), live)

    result = await answer(case["q"], item, evidence, other_names=[s.name for s in items if s is not item],
                          links=links_for(item, live, "https://maps.example/x"), llm=LLMChain([RulesLLMClient()], quota=AllowAll()))

    assert result.rejected is None
    if case["expect"] == "answer":
        assert result.answerable and result.evidence
        for fact in case["has"]:
            assert fact in result.text, (fact, result.text)
    else:
        assert not result.answerable and "won't guess" in result.text and result.fallback.level == 3
        assert result.links  # a way to check: website, phone or Maps


async def test_a_made_up_price_is_rejected_by_the_verifier():
    items, lives = eval_plan()
    item = items[1]
    evidence = evidence_for(item, brief(), lives[1])
    cost_id = next(e.id for e in evidence if e.topic == "cost")
    draft = AnswerResult(answer="Mains are about R420 each.", evidence_ids=[cost_id], answerable=True, meta=LLMMeta(provider="gemini"))
    chain = LLMChain([FakeLLMClient("gemini", answers=[draft])], quota=AllowAll())

    result = await answer("How much is dinner?", item, evidence, links=[{"label": "Google Maps", "url": "https://m"}], llm=chain)

    assert result.rejected and "420" in result.rejected
    assert not result.answerable and "won't guess" in result.text and "R420" not in result.text


def test_the_verifier_checks_citations_numbers_and_other_places():
    items, lives = eval_plan()
    evidence = evidence_for(items[0], brief(), lives[0])
    hours = next(e for e in evidence if e.topic == "hours" and "Opening" in e.text)

    def result(text, ids, answerable=True):
        return AnswerResult(answer=text, evidence_ids=ids, answerable=answerable, meta=LLMMeta(provider="x"))

    assert verify(result("It closes at 7:00 PM every day.", [hours.id]), evidence, ["Kloof Street House"]) is None
    assert verify(result("It closes at 9:00 PM.", [hours.id]), evidence, []) is not None
    assert verify(result("It closes at 7:00 PM.", []), evidence, []) == "answerable but cites no evidence"
    assert "another place" in verify(result("Go to Kloof Street House after, it closes 7:00 PM.", [hours.id]), evidence, ["Kloof Street House"])
    assert verify(result("I don't know that.", [], answerable=False), evidence, []) is None


def test_evidence_has_ids_sources_and_no_live_facts_without_a_live_check():
    items, lives = eval_plan()
    with_live = evidence_for(items[0], brief(), lives[0])
    without = evidence_for(items[0], brief(), None)
    assert [e.id for e in with_live] == [f"e{n}" for n in range(1, len(with_live) + 1)]
    assert {e.label for e in with_live} >= {"Our places list", "Our Area notes", "Cost estimate", "Google Maps (today)"}
    assert all(e.label != "Google Maps (today)" for e in without)


@pytest.mark.parametrize("ref, question, expected", [
    (PlaceRef(stop=2), "is it pricey?", "Kloof Street House"),
    (PlaceRef(stop=-1), "open late?", "Tjing Tjing Rooftop Bar"),
    (PlaceRef(name="kloof st house"), "", "Kloof Street House"),
    (None, "is kirstenbosch good for a picnic?", "Kirstenbosch National Botanical Garden"),
    (None, "is it open late?", None),
])
def test_which_place_a_question_is_about(ref, question, expected):
    items, _ = eval_plan()
    found = resolve_place(items, ref, question)
    assert (found.name if found else None) == expected


# ---------------------------------------------------------------- through the chat API


@pytest.fixture
def plan_in_chat(client, db_session, monkeypatch):
    """A guest's chat in review with a stored cpt-001 Plan of real catalogue places, Google live."""
    monkeypatch.setattr(places_module.places_service, "api_key", "a-real-looking-key")
    token = client.post("/api/v1/auth/guest").json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    chat_id = client.post("/api/v1/chats", json={"city": "cape-town"}, headers=headers).json()["id"]
    stops = []
    for s in EVAL["plan"]["stops"]:
        place = Place(city="cape-town", name=s["name"], lat=-33.93, lng=18.42, area_id=s["area"], categories=s["categories"],
                      interests=[], confidence=0.9, website=s.get("website"), google_place_id=f"ChIJ{s['area']}{len(stops)}")
        db_session.add(place)
        db_session.flush()
        stops.append({"slot_id": f"s{len(stops) + 1}", "slot_kind": "activity", "start_time": s["start_time"], "title": s["name"],
                      "description": "", "catalogue_place_id": place.id, "google_place_id": place.google_place_id,
                      "cost_min": (s["cost"] or [None, None])[0], "cost_max": (s["cost"] or [None, None])[1], "cost_basis": "test"})
    db_session.add(PlanVersion(chat_id=chat_id, brief_version=1, data={"intro": "cpt-001", "stops": stops, "notes": []}))
    chat = db_session.get(Chat, chat_id)
    chat.state = "reviewing"
    db_session.commit()
    return chat_id, headers


class CountingLive:
    calls = 0

    def __init__(self, db, pool="users", limit=None, **kwargs):
        pass

    async def check(self, candidate):
        CountingLive.calls += 1
        return LiveDetails(confirmed=True, rating=4.8, user_rating_count=41250, opening_hours={"weekdayDescriptions": ["Saturday: 8:00 AM – 7:00 PM"]})


def events(resp):
    out = []
    for block in resp.text.split("\n\n"):
        lines = [x for x in block.splitlines() if x and not x.startswith(":")]
        if lines:
            out.append((next(x[7:] for x in lines if x.startswith("event: ")), json.loads(next(x[6:] for x in lines if x.startswith("data: ")))))
    return out


def test_a_question_streams_an_answer_with_sources_and_stores_it(client, db_session, plan_in_chat, monkeypatch):
    chat_id, headers = plan_in_chat
    CountingLive.calls = 0
    monkeypatch.setattr(chats_router, "LiveChecks", CountingLive)

    stream = events(client.post(f"/api/v1/chats/{chat_id}/messages", json={"content": "What time does Kirstenbosch close?"}, headers=headers))

    answer_event = dict(stream)["answer"]
    assert answer_event["place"] == "Kirstenbosch National Botanical Garden" and answer_event["answerable"] is True
    assert "7:00 PM" in answer_event["text"]
    assert {"label": "Google Maps (today)", "url": None} in answer_event["sources"]
    db_session.expire_all()
    stored = db_session.query(ChatMessage).filter_by(chat_id=chat_id, kind="answer").one()
    assert stored.meta["live"] is True and stored.meta["evidence_ids"]
    assert "41250" not in json.dumps(stored.meta) and "7:00 PM" not in json.dumps(stored.meta)  # no live Google fields kept


def test_live_checks_for_questions_stop_at_the_guest_cap(client, plan_in_chat, monkeypatch):
    chat_id, headers = plan_in_chat
    CountingLive.calls = 0
    monkeypatch.setattr(chats_router, "LiveChecks", CountingLive)
    kinds = []
    for _ in range(5):
        stream = events(client.post(f"/api/v1/chats/{chat_id}/messages", json={"content": "What time does Kirstenbosch close?"}, headers=headers))
        kinds.append("answer" if "answer" in dict(stream) else dict(stream)["fallback"]["level"])
    assert CountingLive.calls == 3  # OTB_ANSWER_LIVE_CHECKS_PER_CHAT_GUEST
    assert kinds == ["answer", "answer", "answer", 3, 3]  # past the cap, no live hours: an honest "won't guess"
