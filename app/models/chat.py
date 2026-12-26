import uuid
from datetime import datetime

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship

from app.core.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class Chat(Base):
    """One planning conversation (#100): its messages, Brief versions and Plan versions."""

    __tablename__ = "chats"

    id = Column(String(36), primary_key=True, default=_uuid)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    city = Column(String(40), nullable=False)
    # Where the conversation is (#168): collecting, planning, reviewing, refining or confirmed.
    state = Column(String(12), nullable=False, default="collecting", server_default="collecting")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = relationship("User", back_populates="chats")
    messages = relationship("ChatMessage", back_populates="chat", cascade="all, delete-orphan", order_by="ChatMessage.id")
    briefs = relationship("BriefVersion", back_populates="chat", cascade="all, delete-orphan", order_by="BriefVersion.version")
    plan_versions = relationship("PlanVersion", back_populates="chat", cascade="all, delete-orphan", order_by="PlanVersion.created_at")


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True)
    chat_id = Column(String(36), ForeignKey("chats.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(10), nullable=False)  # "user" or "assistant"
    content = Column(Text, nullable=False)  # at most 2,000 characters (schemas/chat.py)
    kind = Column(String(12), nullable=False, default="text", server_default="text")  # "text", "answer" (#169), "fallback" (#170), "chip" (a tapped chip or action, #173)
    meta = Column(JSON, nullable=True)  # for answers: evidence ids and source labels; never live Google fields
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    chat = relationship("Chat", back_populates="messages")


class BriefVersion(Base):
    """The chat's Brief (schemas/brief.py) after each change; the highest version is current."""

    __tablename__ = "briefs"

    id = Column(Integer, primary_key=True)
    chat_id = Column(String(36), ForeignKey("chats.id", ondelete="CASCADE"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    data = Column(JSON, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    chat = relationship("Chat", back_populates="briefs")

    __table_args__ = (UniqueConstraint("chat_id", "version", name="uq_briefs_chat_version"),)


class PlanVersion(Base):
    """
    One generated Plan in a chat. `data` holds place IDs and our own fields
    only (schemas/chat.py PlanVersionData, ADR 0002): never Google's names,
    addresses, ratings, hours or photos.
    """

    __tablename__ = "plan_versions"

    id = Column(String(36), primary_key=True, default=_uuid)
    chat_id = Column(String(36), ForeignKey("chats.id", ondelete="CASCADE"), nullable=False, index=True)
    brief_version = Column(Integer, nullable=False)
    data = Column(JSON, nullable=False)
    trace_id = Column(String(64), nullable=True)  # the planner trace (#105)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    chat = relationship("Chat", back_populates="plan_versions")


class UnansweredQuestion(Base):
    """A question we couldn't fully answer (#170): for the admin portal. Redacted text, no user details."""

    __tablename__ = "unanswered_questions"

    id = Column(Integer, primary_key=True)
    chat_id = Column(String(36), ForeignKey("chats.id", ondelete="CASCADE"), nullable=False, index=True)
    place_id = Column(Integer, nullable=True)  # places.id when it's about a catalogue place
    place_name = Column(String(300), nullable=True)
    question = Column(String(300), nullable=False)  # after redaction
    reason = Column(String(40), nullable=False)  # partial, no_evidence, rejected, system_trouble
    level = Column(Integer, nullable=False)
    status = Column(String(10), nullable=False, default="open", server_default="open", index=True)  # open, answered, dismissed (#182)
    resolved_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class PlanTrace(Base):
    """One record per Plan generation or change (#105), kept 30 days: what happened, how long, what it cost in quota."""

    __tablename__ = "plan_traces"

    id = Column(String(32), primary_key=True)  # the trace_id
    chat_id = Column(String(36), ForeignKey("chats.id", ondelete="CASCADE"), nullable=True, index=True)
    city = Column(String(40), nullable=False)
    kind = Column(String(12), nullable=False)  # "plan" or "change"
    outcome = Column(String(24), nullable=False)  # ok, no_places, cant_change, error, cancelled
    total_ms = Column(Integer, nullable=False, default=0)
    data = Column(JSON, nullable=False)  # the full record; no keys, no user details
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
