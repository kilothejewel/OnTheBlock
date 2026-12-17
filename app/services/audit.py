"""
The audit log (#176). Every admin write calls `record` in the same
transaction as the change, so the change and its row commit together.
"""

from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.user import User


def record(
    db: Session,
    actor: Optional[User],
    action: str,
    target_type: str,
    target_id: Any = None,
    before: Optional[Dict[str, Any]] = None,
    after: Optional[Dict[str, Any]] = None,
) -> AuditLog:
    """Add an audit row for this write; the caller commits."""
    row = AuditLog(
        actor_id=actor.id if actor is not None else None,
        action=action,
        target_type=target_type,
        target_id=None if target_id is None else str(target_id),
        before=before,
        after=after,
    )
    db.add(row)
    return row


def recent(db: Session, limit: int = 50, before_id: Optional[int] = None) -> list[AuditLog]:
    """Newest first; pass the last id seen as before_id for the next page."""
    query = db.query(AuditLog)
    if before_id is not None:
        query = query.filter(AuditLog.id < before_id)
    return query.order_by(AuditLog.id.desc()).limit(limit).all()
