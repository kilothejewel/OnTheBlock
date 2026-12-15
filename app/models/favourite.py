from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint, false as sa_false
from sqlalchemy.orm import relationship

from app.core.database import Base


class Favourite(Base):
    """
    A place a user hearted (#30), keyed on our catalogue place, with the
    matched Google place ID beside it. Only IDs and our own fields are stored,
    never Google's (ADR 0002); names and Areas come from the catalogue.

    place_id is empty for a Demo place (mock_ ids) and for an old saved place
    whose Google ID matched no catalogue place: that one is kept, flagged
    `unmatched`, so nothing a user saved is lost.
    """

    __tablename__ = "favourites"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    place_id = Column(Integer, ForeignKey("places.id", ondelete="SET NULL"), nullable=True)
    google_place_id = Column(String(300), nullable=True)
    city = Column(String(40), nullable=True)
    note = Column(String(500), nullable=True)  # private to the user
    visited = Column(Boolean, nullable=False, default=False, server_default=sa_false())  # "Been here"
    unmatched = Column(Boolean, nullable=False, default=False, server_default=sa_false())
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    user = relationship("User", back_populates="favourites")

    __table_args__ = (
        UniqueConstraint("user_id", "place_id", name="uq_favourites_user_place"),
        UniqueConstraint("user_id", "google_place_id", name="uq_favourites_user_google_place"),
    )
