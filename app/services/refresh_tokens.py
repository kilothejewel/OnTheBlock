"""
Refresh tokens (#50): an opaque random string, stored only as its SHA-256
digest (a high-entropy secret needs no slow hash, and a fast one can be
looked up by index).

Each sign-in starts a family. Refreshing spends the token and adds a
successor to the family. A token spent less than REFRESH_REUSE_GRACE_SECONDS
ago still works once more (a response lost on a phone, two tabs at once);
spent before that, it's taken as stolen and the whole family is revoked.
"""

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.refresh_token import RefreshToken
from app.models.user import User


class RefreshRefused(Exception):
    """Unknown, expired, revoked or reused: every case reads the same to the client."""


def _digest(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def issue(db: Session, user: User, family_id: Optional[str] = None, now: Optional[datetime] = None) -> str:
    """A new refresh token for the user, in a new family unless one is given. Not committed."""
    now = now or datetime.utcnow()
    raw = secrets.token_urlsafe(32)
    db.add(RefreshToken(
        user_id=user.id, family_id=family_id or str(uuid.uuid4()), token_hash=_digest(raw),
        created_at=now, expires_at=now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    ))
    return raw


def rotate(db: Session, raw: str, now: Optional[datetime] = None) -> Tuple[User, str]:
    """Spend a refresh token: (its user, a successor). Commits. Raises RefreshRefused."""
    now = now or datetime.utcnow()
    row = db.query(RefreshToken).filter(RefreshToken.token_hash == _digest(raw)).with_for_update().first()
    if row is None or row.revoked_at is not None or row.expires_at <= now:
        db.rollback()
        raise RefreshRefused()
    if row.used_at is not None and now - row.used_at > timedelta(seconds=settings.REFRESH_REUSE_GRACE_SECONDS):
        revoke_family(db, row.family_id, now)
        db.commit()
        raise RefreshRefused()
    user = db.get(User, row.user_id)
    if user is None or user.is_guest:
        db.rollback()
        raise RefreshRefused()
    if row.used_at is None:
        row.used_at = now
    successor = issue(db, user, family_id=row.family_id, now=now)
    db.commit()
    return user, successor


def revoke_family(db: Session, family_id: str, now: Optional[datetime] = None) -> None:
    db.query(RefreshToken).filter(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None)).update(
        {RefreshToken.revoked_at: now or datetime.utcnow()}, synchronize_session=False
    )


def log_out(db: Session, raw: str) -> None:
    """Revoke the token's family; an unknown token is fine (logging out twice is not an error)."""
    row = db.query(RefreshToken).filter(RefreshToken.token_hash == _digest(raw)).first()
    if row is not None:
        revoke_family(db, row.family_id)
        db.commit()
