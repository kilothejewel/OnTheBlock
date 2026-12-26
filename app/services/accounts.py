"""
Deleting an account (#61): the user and everything that is theirs.

Removed: Plan feedback, chats (with their messages, Brief and Plan versions, planner traces
and unanswered questions), saved Plans (History), Favorites, refresh tokens and
today's Plan counts. City requests stay,
anonymised, as demand counts, and so do reports they made or resolved (#181),
so the moderation record and the count toward auto-hide survive. Guests have no account to delete; idle guests
are removed after OTB_GUEST_IDLE_DAYS (app/services/guests.py).

The deletes are explicit, not left to database cascades, so they also happen
on SQLite, where foreign keys aren't enforced.
"""

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models.chat import Chat, PlanTrace, UnansweredQuestion
from app.models.audit_log import AuditLog
from app.models.city_request import CityRequest
from app.models.favourite import Favourite
from app.models.feedback import PlanFeedback
from app.models.place_note import PlaceNote
from app.models.plan_quota import PlanQuotaUsage
from app.models.refresh_token import RefreshToken
from app.models.report import Report
from app.models.user import User


def delete_account(db: Session, user: User) -> None:
    chat_ids = select(Chat.id).where(Chat.user_id == user.id)
    question_ids = select(UnansweredQuestion.id).where(UnansweredQuestion.chat_id.in_(chat_ids))
    db.execute(update(PlaceNote).where(PlaceNote.question_id.in_(question_ids)).values(question_id=None))
    db.execute(update(PlaceNote).where(PlaceNote.author_id == user.id).values(author_id=None))
    db.execute(delete(UnansweredQuestion).where(UnansweredQuestion.chat_id.in_(chat_ids)))
    db.execute(delete(PlanTrace).where(PlanTrace.chat_id.in_(chat_ids)))
    db.execute(delete(PlanQuotaUsage).where(PlanQuotaUsage.user_id == user.id))
    db.execute(update(CityRequest).where(CityRequest.user_id == user.id).values(user_id=None))
    db.execute(update(AuditLog).where(AuditLog.actor_id == user.id).values(actor_id=None))
    db.execute(update(Report).where(Report.reporter_id == user.id).values(reporter_id=None))
    db.execute(update(Report).where(Report.moderator_id == user.id).values(moderator_id=None))
    db.execute(delete(Favourite).where(Favourite.user_id == user.id))
    db.execute(delete(PlanFeedback).where(PlanFeedback.user_id == user.id))
    db.execute(delete(RefreshToken).where(RefreshToken.user_id == user.id))
    db.delete(user)  # chats, their versions and messages, and saved Plans go with it (ORM cascades)
    db.commit()
