from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String

from app.core.database import Base


class PlaceNote(Base):
    """
    A curated note on a place, written by our team (#182), often as the answer
    to a question we couldn't answer. The evidence pack uses it for the next
    question about that place, labelled "Our team's notes".
    """

    __tablename__ = "place_notes"

    id = Column(Integer, primary_key=True)
    place_id = Column(Integer, ForeignKey("places.id", ondelete="CASCADE"), nullable=False, index=True)
    text = Column(String(500), nullable=False)
    author_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    question_id = Column(Integer, ForeignKey("unanswered_questions.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
