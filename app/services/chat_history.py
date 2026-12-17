"""
History of chats (#173): a person's past chats, newest activity first, each
with a summary of its latest Plan. Guests see their own, kept while they keep
coming back (OTB_GUEST_IDLE_DAYS); an account keeps them.
"""

import base64
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, exists, or_
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.chat import BriefVersion, Chat, ChatMessage, PlanVersion
from app.models.user import User

TITLE_CHARS = 80


class BadCursor(ValueError):
    pass


def encode_cursor(chat: Chat) -> str:
    return base64.urlsafe_b64encode(f"{chat.updated_at.isoformat()}|{chat.id}".encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> Tuple[datetime, str]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        stamp, chat_id = raw.split("|", 1)
        return datetime.fromisoformat(stamp), chat_id
    except Exception as exc:  # anything malformed is the caller's mistake
        raise BadCursor("That cursor isn't valid.") from exc


def list_chats(db: Session, actor: User, cursor: Optional[str] = None, limit: int = 20) -> Dict[str, Any]:
    """A page of the actor's chats that have at least one message from them."""
    rows = db.query(Chat).filter(
        Chat.user_id == actor.id,
        exists().where(and_(ChatMessage.chat_id == Chat.id, ChatMessage.role == "user")),
    )
    if cursor:
        stamp, chat_id = decode_cursor(cursor)
        rows = rows.filter(or_(Chat.updated_at < stamp, and_(Chat.updated_at == stamp, Chat.id < chat_id)))
    page = rows.order_by(Chat.updated_at.desc(), Chat.id.desc()).limit(limit + 1).all()
    more = len(page) > limit
    page = page[:limit]
    expires_at = None
    if actor.is_guest:
        expires_at = (actor.last_seen_at or actor.created_at or datetime.utcnow()) + timedelta(days=settings.GUEST_IDLE_DAYS)
    return {
        "items": [summary(db, chat) for chat in page],
        "next_cursor": encode_cursor(page[-1]) if more and page else None,
        "expires_at": expires_at,
    }


def summary(db: Session, chat: Chat) -> Dict[str, Any]:
    first = (
        db.query(ChatMessage.content)
        .filter(ChatMessage.chat_id == chat.id, ChatMessage.role == "user", ChatMessage.kind == "text")
        .order_by(ChatMessage.id).first()
    )
    title = " ".join((first[0] if first else "").split())
    if len(title) > TITLE_CHARS:
        title = title[: TITLE_CHARS - 1].rstrip() + "…"
    latest = db.query(PlanVersion).filter_by(chat_id=chat.id).order_by(PlanVersion.created_at.desc()).first()
    return {
        "id": chat.id, "city": chat.city, "state": chat.state, "title": title,
        "created_at": chat.created_at, "updated_at": chat.updated_at,
        "plan": _plan_summary(db, chat, latest) if latest else None,
    }


def _plan_summary(db: Session, chat: Chat, version: PlanVersion) -> Dict[str, Any]:
    brief_row = db.query(BriefVersion).filter_by(chat_id=chat.id, version=version.brief_version).first()
    brief = brief_row.data if brief_row else {}
    stops: List[Dict[str, Any]] = (version.data or {}).get("stops") or []
    return {
        "id": version.id,
        "date": brief.get("date"),
        "mode": brief.get("mode"),
        "party_size": brief.get("party_size"),
        "budget_amount": brief.get("budget_amount"),
        "budget_basis": brief.get("budget_basis"),
        "interests": [i.get("interest") for i in brief.get("interests") or [] if isinstance(i, dict) and i.get("interest")],
        "stops": len(stops),
        "cover_place_id": next((s.get("google_place_id") for s in stops if s.get("google_place_id")), None),
        "cover_kind": stops[0].get("slot_kind") if stops else None,
        "stop_titles": [s.get("title") for s in stops[:3] if s.get("title")],
        "total_min": (version.data or {}).get("total_min"),
        "total_max": (version.data or {}).get("total_max"),
        "created_at": version.created_at,
    }
