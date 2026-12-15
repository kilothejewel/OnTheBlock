from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String

from app.core.database import Base


class RefreshToken(Base):
    """
    One refresh token of an account's session (#50). Only its SHA-256 digest
    is kept. Each sign-in starts a family; every refresh adds a successor to
    it, and reusing a spent token after the grace window revokes the family.
    """

    __tablename__ = "refresh_tokens"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    family_id = Column(String(36), nullable=False, index=True)
    token_hash = Column(String(64), nullable=False, unique=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)  # set when rotated
    revoked_at = Column(DateTime, nullable=True)  # set on logout or reuse
