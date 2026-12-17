"""
Chat abuse limits (#116), per user: a guest counts as a user too, and also
has the per-IP guest caps (#125).

- A typed message is at most MAX_TYPED_CHARS long (the schema refuses more).
- A chat takes at most MESSAGES_PER_CHAT messages from its user.
- A user sends at most MESSAGES_PER_USER_PER_DAY messages per UTC day, over all their chats.
- After OFF_TOPIC_STRIKES off-topic messages in a row, the next messages are read by
  the rules only (no LLM) until one is on topic again.

A refused message is a 429 with {code, message, retryable: false}; the
message says when the user can send again.
"""

from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core.cities import CITIES
from app.core.config import settings
from app.models.chat import Chat, ChatMessage
from app.models.user import User
from app.schemas import brief as brief_module

CHAT_FULL = "chat_full"
DAILY_LIMIT = "daily_message_limit"


def _day_start(now: datetime) -> datetime:
    """Midnight UTC today, naive like the stored timestamps."""
    return now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)


def _reset_time(now: datetime, city: str) -> str:
    """When the UTC day turns over, on the city's clock: "02:00 tomorrow", or "02:00 today" just after local midnight."""
    zone = ZoneInfo(CITIES[city].timezone if city in CITIES else "UTC")
    reset = (_day_start(now).replace(tzinfo=timezone.utc) + timedelta(days=1)).astimezone(zone)
    day = "today" if reset.date() == now.astimezone(zone).date() else "tomorrow"
    return f"{reset.strftime('%H:%M')} {day}"


def refusal(db: Session, chat: Chat, actor: User) -> Optional[Tuple[str, str]]:
    """(code, message) when this message is over a limit, else None. Counts only the user's own messages."""
    in_chat = db.query(ChatMessage).filter_by(chat_id=chat.id, role="user").count()
    if in_chat >= settings.MESSAGES_PER_CHAT:
        return CHAT_FULL, (f"This chat has reached its limit of {settings.MESSAGES_PER_CHAT} messages. "
                           "Start over to plan something new.")
    now = brief_module.utc_now()
    today = (db.query(ChatMessage).join(Chat, Chat.id == ChatMessage.chat_id)
             .filter(Chat.user_id == actor.id, ChatMessage.role == "user", ChatMessage.created_at >= _day_start(now))
             .count())
    if today >= settings.MESSAGES_PER_USER_PER_DAY:
        return DAILY_LIMIT, (f"You've sent {settings.MESSAGES_PER_USER_PER_DAY} messages today, the daily limit. "
                             f"You can send more after {_reset_time(now, chat.city)}.")
    return None


def off_topic_strikes(db: Session, chat: Chat) -> int:
    """How many of this chat's latest user messages in a row were off topic."""
    strikes = 0
    rows = (db.query(ChatMessage).filter_by(chat_id=chat.id, role="user")
            .order_by(ChatMessage.id.desc()).limit(settings.OFF_TOPIC_STRIKES))
    for row in rows:
        if not (row.meta or {}).get("off_topic"):
            break
        strikes += 1
    return strikes


def rules_only(db: Session, chat: Chat) -> bool:
    """True when the next message skips the LLM: the last few were all off topic."""
    return off_topic_strikes(db, chat) >= settings.OFF_TOPIC_STRIKES
