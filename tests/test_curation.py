"""Admin: unanswered questions and feedback (#182)."""

from app.models.audit_log import AuditLog
from app.models.chat import Chat, PlanVersion, UnansweredQuestion
from app.models.feedback import PlanFeedback
from app.models.place import Place
from app.models.place_note import PlaceNote
from app.services.answer import PlaceInPlan, evidence_for
from app.services.llm import rules_answer
from tests.test_admin import account, set_role
from tests.test_answer import brief, events, fixed_today, plan_in_chat  # noqa: F401 (fixtures)

API = "/api/v1"


def moderator(client, db):
    headers = account(client, "mod")
    set_role(db, "mod", "moderator")
    return headers


def ask(client, chat_id, headers, text):
    return dict(events(client.post(f"{API}/chats/{chat_id}/messages", json={"content": text}, headers=headers)))


class NoLiveFacts:
    def __init__(self, *a, **k):
        pass

    async def check(self, candidate):
        from app.services.retrieval import LiveDetails

        return LiveDetails(confirmed=False)


def test_a_note_added_by_the_team_is_used_in_the_next_answer(client, db_session, plan_in_chat, monkeypatch):
    from app.routers import chats as chats_router

    monkeypatch.setattr(chats_router, "LiveChecks", NoLiveFacts)
    chat_id, headers = plan_in_chat
    first = ask(client, chat_id, headers, "Is Kirstenbosch good for kids?")
    assert "fallback" in first
    question = db_session.query(UnansweredQuestion).one()
    assert question.status == "open" and question.place_id is not None

    mod = moderator(client, db_session)
    listed = client.get(f"{API}/admin/questions", params={"city": "cape-town"}, headers=mod).json()
    assert [q["id"] for q in listed] == [question.id]
    note = client.post(f"{API}/admin/questions/{question.id}/note", headers=mod,
                       json={"text": "Kids love the treetop walkway and the big lawns."})
    assert note.status_code == 200, note.text

    second = ask(client, chat_id, headers, "Is Kirstenbosch good for kids?")
    assert "answer" in second, second
    assert "treetop walkway" in second["answer"]["text"]
    assert {"label": "Our team's notes", "url": None} in second["answer"]["sources"]
    db_session.expire_all()
    assert db_session.get(UnansweredQuestion, question.id).status == "answered"
    assert client.get(f"{API}/admin/questions", headers=mod).json() == []  # open only by default
    assert db_session.query(AuditLog).filter_by(action="place_note.add").count() == 1


def test_notes_only_answer_questions_they_speak_to():
    from app.schemas.llm import Evidence

    notes = [Evidence(id="e1", topic="note", label="Our team's notes", text="Kids love the treetop walkway.")]
    assert rules_answer("Is it good for children or kids?", "Kirstenbosch", notes).answerable is True
    assert rules_answer("Do they have vegan food?", "Kirstenbosch", notes).answerable is False


def test_the_evidence_pack_carries_team_notes():
    item = PlaceInPlan(index=0, name="Truth Coffee", place=None, notes=["Cash only at the coffee cart."])
    pack = evidence_for(item, brief())
    assert [(e.topic, e.label, e.text) for e in pack] == [("note", "Our team's notes", "Cash only at the coffee cart.")]


def seed_question(client, db, *, place=True, city="cape-town"):
    chat_id = client.post(f"{API}/chats", json={"city": city}, headers={
        "Authorization": f"Bearer {client.post(f'{API}/auth/guest').json()['access_token']}"}).json()["id"]
    place_id = None
    if place:
        row = Place(city=city, name="Truth Coffee", lat=-33.9, lng=18.4, area_id="city-bowl", categories=["cafe"],
                    interests=[], confidence=0.9)
        db.add(row)
        db.flush()
        place_id = row.id
    q = UnansweredQuestion(chat_id=chat_id, place_id=place_id, place_name="Truth Coffee" if place else "Somewhere",
                           question="Is there wifi?", reason="no_evidence", level=3)
    db.add(q)
    db.commit()
    return q, chat_id


def test_questions_filter_by_city_and_place_and_can_be_dismissed(client, db_session):
    q, _ = seed_question(client, db_session)
    other, _ = seed_question(client, db_session, place=False)
    mod = moderator(client, db_session)
    assert {r["id"] for r in client.get(f"{API}/admin/questions", headers=mod).json()} == {q.id, other.id}
    assert [r["id"] for r in client.get(f"{API}/admin/questions", params={"place_id": q.place_id}, headers=mod).json()] == [q.id]
    assert client.get(f"{API}/admin/questions", params={"city": "johannesburg"}, headers=mod).json() == []

    no_place = client.post(f"{API}/admin/questions/{other.id}/note", json={"text": "Free wifi."}, headers=mod)
    assert no_place.status_code == 422
    assert client.post(f"{API}/admin/questions/{other.id}/dismiss", headers=mod).json()["status"] == "dismissed"
    assert [r["id"] for r in client.get(f"{API}/admin/questions", params={"status": "dismissed"}, headers=mod).json()] == [other.id]


def test_place_notes_can_be_listed_added_and_removed(client, db_session):
    q, _ = seed_question(client, db_session)
    mod = moderator(client, db_session)
    added = client.post(f"{API}/admin/places/{q.place_id}/notes", json={"text": "Cash only at the cart."}, headers=mod).json()
    assert [n["text"] for n in client.get(f"{API}/admin/places/{q.place_id}/notes", headers=mod).json()] == ["Cash only at the cart."]
    assert client.delete(f"{API}/admin/notes/{added['id']}", headers=mod).status_code == 204
    assert client.get(f"{API}/admin/places/{q.place_id}/notes", headers=mod).json() == []
    assert client.post(f"{API}/admin/places/99999/notes", json={"text": "Nope."}, headers=mod).status_code == 404


def test_feedback_lists_with_place_names_and_filters(client, db_session):
    q, chat_id = seed_question(client, db_session)
    user_id = db_session.get(Chat, chat_id).user_id
    version = PlanVersion(chat_id=chat_id, brief_version=1, trace_id="t1", data={"intro": "", "notes": [], "stops": [
        {"slot_id": "s1", "slot_kind": "breakfast", "start_time": "09:00", "title": "Coffee at Truth", "catalogue_place_id": q.place_id}]})
    db_session.add(version)
    db_session.flush()
    db_session.add_all([
        PlanFeedback(plan_version_id=version.id, user_id=user_id, stop_index=1, catalogue_place_id=q.place_id, city="cape-town",
                     rating="down", reasons=["too_expensive"], note="R90 for a flat white", trace_id="t1"),
        PlanFeedback(plan_version_id=version.id, user_id=user_id, stop_index=0, city="cape-town", rating="up", reasons=[]),
    ])
    db_session.commit()
    mod = moderator(client, db_session)

    rows = client.get(f"{API}/admin/feedback", headers=mod).json()
    assert len(rows) == 2
    down = client.get(f"{API}/admin/feedback", params={"reason": "too_expensive"}, headers=mod).json()
    assert [(r["place_name"], r["stop_title"], r["note"], r["trace_id"]) for r in down] == [
        ("Truth Coffee", "Coffee at Truth", "R90 for a flat white", "t1")]
    assert [r["stop"] for r in client.get(f"{API}/admin/feedback", params={"rating": "up"}, headers=mod).json()] == [None]
    assert len(client.get(f"{API}/admin/feedback", params={"place_id": q.place_id}, headers=mod).json()) == 1
    assert client.get(f"{API}/admin/feedback", params={"city": "durban"}, headers=mod).json() == []


def test_notes_outlive_the_chat_they_came_from(client, db_session):
    q, chat_id = seed_question(client, db_session)
    mod = moderator(client, db_session)
    client.post(f"{API}/admin/questions/{q.id}/note", json={"text": "Free wifi, ask for the code."}, headers=mod)
    from app.services.guests import remove_idle_guests
    from datetime import datetime, timedelta

    removed = remove_idle_guests(db_session, now=datetime.utcnow() + timedelta(days=400))
    assert removed >= 1
    db_session.expire_all()
    note = db_session.query(PlaceNote).one()
    assert note.text == "Free wifi, ask for the code." and note.question_id is None
