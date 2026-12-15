"""
Deleting an account (#61): the user and everything that is theirs.

Removed: chats (with their messages, Brief and Plan versions, planner traces
and unanswered questions), saved Plans (History), Favorites links (and a
saved place nobody else keeps), and today's Plan counts. City requests stay,
anonymised, as demand counts. Guests have no account to delete; idle guests
are removed after OTB_GUEST_IDLE_DAYS (app/services/guests.py).

The deletes are explicit, not left to database cascades, so they also happen
on SQLite, where foreign keys aren't enforced.
"""

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models.chat import Chat, PlanTrace, UnansweredQuestion
from app.models.city_request import CityRequest
from app.models.hotspot import Hotspot, user_hotspots
from app.models.plan_quota import PlanQuotaUsage
from app.models.user import User


def delete_account(db: Session, user: User) -> None:
    chat_ids = select(Chat.id).where(Chat.user_id == user.id)
    db.execute(delete(UnansweredQuestion).where(UnansweredQuestion.chat_id.in_(chat_ids)))
    db.execute(delete(PlanTrace).where(PlanTrace.chat_id.in_(chat_ids)))
    db.execute(delete(PlanQuotaUsage).where(PlanQuotaUsage.user_id == user.id))
    db.execute(update(CityRequest).where(CityRequest.user_id == user.id).values(user_id=None))
    saved = [h.id for h in user.saved_hotspots]
    db.delete(user)  # chats, their versions and messages, and saved Plans go with it (ORM cascades)
    db.flush()
    if saved:
        still_kept = select(user_hotspots.c.hotspot_id)
        db.execute(delete(Hotspot).where(Hotspot.id.in_(saved), Hotspot.id.not_in(still_kept)))
    db.commit()
