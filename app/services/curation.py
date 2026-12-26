"""
Admin: unanswered questions and feedback (#182).

Questions come from the fallback ladder (#170); feedback from the thumbs on
Stops and Plans (#109). Both can be filtered by city and place. "Answer as a
note" turns an answer into a curated note on the place (PlaceNote), which the
evidence pack uses for the next question about it (app/services/answer.py).
"""

from datetime import datetime, timedelta
from typing import List, Optional

from sqlalchemy.orm import Session

from app.models.chat import Chat, PlanVersion, UnansweredQuestion
from app.models.feedback import PlanFeedback
from app.models.place import Place
from app.models.place_note import PlaceNote
from app.models.user import User
from app.services import audit


class NotFound(Exception):
    pass


class NoPlace(Exception):
    """The question isn't about a catalogue place, so there's nothing to attach a note to."""


def questions(db: Session, *, status: str = "open", city: Optional[str] = None, place_id: Optional[int] = None,
              limit: int = 100) -> List[tuple]:
    """(question, city) pairs, newest first."""
    q = db.query(UnansweredQuestion, Chat.city).join(Chat, Chat.id == UnansweredQuestion.chat_id).filter(
        UnansweredQuestion.status == status)
    if city:
        q = q.filter(Chat.city == city)
    if place_id is not None:
        q = q.filter(UnansweredQuestion.place_id == place_id)
    return q.order_by(UnansweredQuestion.created_at.desc(), UnansweredQuestion.id.desc()).limit(limit).all()


def _question(db: Session, question_id: int) -> UnansweredQuestion:
    row = db.get(UnansweredQuestion, question_id)
    if row is None:
        raise NotFound(question_id)
    return row


def add_note(db: Session, actor: User, place_id: int, text: str, question: Optional[UnansweredQuestion] = None) -> PlaceNote:
    if db.get(Place, place_id) is None:
        raise NotFound(place_id)
    note = PlaceNote(place_id=place_id, text=text.strip(), author_id=actor.id, question_id=question.id if question else None)
    db.add(note)
    db.flush()
    audit.record(db, actor, "place_note.add", "place", str(place_id), None, {"note_id": note.id, "text": note.text})
    return note


def answer_as_note(db: Session, actor: User, question_id: int, text: str) -> PlaceNote:
    """Save the answer as a note on the question's place and close the question. Commits."""
    question = _question(db, question_id)
    if question.place_id is None:
        raise NoPlace(question_id)
    note = add_note(db, actor, question.place_id, text, question)
    question.status, question.resolved_at = "answered", datetime.utcnow()
    db.commit()
    db.refresh(note)
    return note


def dismiss(db: Session, actor: User, question_id: int) -> UnansweredQuestion:
    question = _question(db, question_id)
    question.status, question.resolved_at = "dismissed", datetime.utcnow()
    audit.record(db, actor, "question.dismiss", "question", str(question.id), None, None)
    db.commit()
    return question


def notes(db: Session, place_id: int) -> List[PlaceNote]:
    return db.query(PlaceNote).filter_by(place_id=place_id).order_by(PlaceNote.id.desc()).all()


def delete_note(db: Session, actor: User, note_id: int) -> None:
    note = db.get(PlaceNote, note_id)
    if note is None:
        raise NotFound(note_id)
    audit.record(db, actor, "place_note.delete", "place", str(note.place_id), {"note_id": note.id, "text": note.text}, None)
    db.delete(note)
    db.commit()


def feedback(db: Session, *, city: Optional[str] = None, place_id: Optional[int] = None, rating: Optional[str] = None,
             reason: Optional[str] = None, days: int = 30, limit: int = 200) -> List[tuple]:
    """(feedback, stop title) pairs, newest first. The reason filter runs in Python: reasons is a JSON list."""
    q = db.query(PlanFeedback, PlanVersion.data).join(PlanVersion, PlanVersion.id == PlanFeedback.plan_version_id).filter(
        PlanFeedback.updated_at >= datetime.utcnow() - timedelta(days=days))
    if city:
        q = q.filter(PlanFeedback.city == city)
    if place_id is not None:
        q = q.filter(PlanFeedback.catalogue_place_id == place_id)
    if rating:
        q = q.filter(PlanFeedback.rating == rating)
    rows = q.order_by(PlanFeedback.updated_at.desc(), PlanFeedback.id.desc()).limit(limit * 3 if reason else limit).all()
    out = []
    for row, data in rows:
        if reason and reason not in (row.reasons or []):
            continue
        stops = (data or {}).get("stops", [])
        title = stops[row.stop_index - 1].get("title") if 0 < row.stop_index <= len(stops) else None
        out.append((row, title))
    return out[:limit]


def place_names(db: Session, ids) -> dict:
    ids = {i for i in ids if i}
    return {p.id: p.name for p in db.query(Place).filter(Place.id.in_(ids)).all()} if ids else {}
