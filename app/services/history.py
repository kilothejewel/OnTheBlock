"""
Saving a chat's Plan to History (#101).

The server copies the Plan from its own `plan_versions` row, after checking
the chat belongs to the user: the client sends only the Plan version's id
(and an optional title), never Stops. Saving the same Plan version again
returns the Trip already saved.

What's copied is ours (ADR 0002): place IDs, our copy, times and rand
ranges. Never Google's names, ratings or addresses.
"""

from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.cities import get_city
from app.models.chat import BriefVersion, Chat, PlanVersion
from app.models.itinerary import Itinerary
from app.models.user import User
from app.services.llm import template_title

SYMBOLS = {"ZAR": "R", "USD": "$", "GBP": "£", "JPY": "¥"}


class PlanNotFound(Exception):
    """No such Plan version, or it belongs to someone else's chat (both read as 404)."""


def _owned_version(db: Session, user: User, plan_version_id: str) -> Tuple[PlanVersion, Chat]:
    found = (
        db.query(PlanVersion, Chat)
        .join(Chat, Chat.id == PlanVersion.chat_id)
        .filter(PlanVersion.id == plan_version_id, Chat.user_id == user.id)
        .first()
    )
    if found is None:
        raise PlanNotFound(plan_version_id)
    return found


def _brief(db: Session, version: PlanVersion) -> Dict[str, Any]:
    row = db.query(BriefVersion).filter_by(chat_id=version.chat_id, version=version.brief_version).first()
    return dict(row.data) if row else {}


def _budget_label(brief: Dict[str, Any], currency: str) -> str:
    """ "R750 pp" for the History card; Trips from the old form planner keep "$$"."""
    amount = brief.get("budget_amount")
    if not isinstance(amount, int) or amount <= 0:
        return "No budget set"
    party = max(1, int(brief.get("party_size") or 1))
    per_person = amount // party if brief.get("budget_basis") == "total" else amount
    return f"{SYMBOLS.get(currency, '')}{per_person:,} pp"


def _items(stops: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    items = []
    for stop in stops:
        items.append({
            "day": stop.get("day", 1),
            "time": stop.get("start_time"),
            "activity": stop.get("title", ""),
            "description": stop.get("description") or None,
            "google_place_id": stop.get("google_place_id"),
            "category": stop.get("slot_kind"),
            "cost_min": stop.get("cost_min"),
            "cost_max": stop.get("cost_max"),
            "cost_basis": stop.get("cost_basis"),
            "estimated_cost": stop.get("cost_max") or 0,
            "verified": False,  # a saved Plan isn't re-checked; the Trip page fetches live details
        })
    return items


def save_plan(db: Session, user: User, plan_version_id: str, title: Optional[str] = None) -> Tuple[Itinerary, bool]:
    """The Trip for this Plan version, saving it first if needed; True when it was just created."""
    version, chat = _owned_version(db, user, plan_version_id)
    existing = db.query(Itinerary).filter_by(user_id=user.id, plan_version_id=version.id).first()
    if existing is not None:
        return existing, False
    brief = _brief(db, version)
    city = get_city(chat.city)
    data = version.data or {}
    trip = Itinerary(
        user_id=user.id,
        title=(title or data.get("intro") or template_title(brief or {"city": chat.city}))[:200],
        destination=city.name,
        budget=_budget_label(brief, city.currency),
        duration_days=1,
        city=city.slug,
        currency=city.currency,
        items=_items(data.get("stops", [])),
        plan_version_id=version.id,
        mode=brief.get("mode"),
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)
    return trip, True


def latest_version_id(db: Session, chat: Chat) -> Optional[str]:
    version = db.query(PlanVersion).filter_by(chat_id=chat.id).order_by(PlanVersion.created_at.desc()).first()
    return version.id if version else None
