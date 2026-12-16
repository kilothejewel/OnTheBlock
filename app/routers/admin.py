"""
The admin portal's API (#115, #176). Every route here is checked on the
server with require_role: users and guests get 403. Moderators can read the
status and city demand; admins can also see and change roles and read the
audit log. Every admin write leaves an audit_log row. Rate limits are
tighter than the rest of the API.
"""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rate_limit import limiter
from app.core.security import effective_role, require_admin, require_moderator
from app.models.city_request import CityRequest
from app.models.user import User
from app.schemas.admin import AdminUser, AuditEntry, CityDemand, RoleChange
from app.services import admin_stats, audit, breaker
from app.services.capacity import plans_today
from app.services.quota import quota

router = APIRouter(prefix="/admin", tags=["admin"])

READ_LIMIT = "30/minute"
WRITE_LIMIT = "10/minute"


def _admin_user(user: User) -> AdminUser:
    return AdminUser(id=user.id, username=user.username, email=user.email, role=effective_role(user), created_at=user.created_at)


@router.get("/status")
@limiter.limit(READ_LIMIT)
def admin_status(request: Request, response: Response, actor: User = Depends(require_moderator)) -> Dict[str, Any]:
    """Today's Plans against the cap, quota used per resource, and the circuit breakers. No user data."""
    return {"plans": plans_today(), "quota": quota.report(), "breakers": breaker.report()}


@router.get("/stats")
@limiter.limit(READ_LIMIT)
def dashboard_stats(request: Request, response: Response, db: Session = Depends(get_db), actor: User = Depends(require_moderator)) -> Dict[str, Any]:
    """The dashboard (#177): Plans today and this month, errors, LLM fallback rate, new users and guests, quota use."""
    return admin_stats.stats(db)


@router.get("/city-requests", response_model=List[CityDemand])
@limiter.limit(READ_LIMIT)
def city_demand(request: Request, response: Response, db: Session = Depends(get_db), actor: User = Depends(require_moderator)) -> List[CityDemand]:
    """Requested cities, most asked for first."""
    city = func.lower(func.trim(CityRequest.text))
    rows = (
        db.query(
            city.label("city"),
            func.count(CityRequest.id).label("requests"),
            func.count(func.distinct(CityRequest.user_id)).label("people"),
            func.max(CityRequest.created_at).label("latest"),
        )
        .group_by(city)
        .order_by(func.count(CityRequest.id).desc(), city)
        .limit(100)
        .all()
    )
    return [CityDemand(city=r.city, requests=r.requests, people=r.people, latest=r.latest) for r in rows]


@router.get("/users", response_model=List[AdminUser])
@limiter.limit(READ_LIMIT)
def find_users(
    request: Request,
    response: Response,
    q: Optional[str] = Query(None, max_length=100, description="Part of a username or email"),
    db: Session = Depends(get_db),
    actor: User = Depends(require_admin),
) -> List[AdminUser]:
    """Accounts (not guests), newest first, at most 50."""
    query = db.query(User).filter(User.is_guest.is_(False))
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.filter(or_(func.lower(User.username).like(like), func.lower(User.email).like(like)))
    return [_admin_user(u) for u in query.order_by(User.id.desc()).limit(50).all()]


@router.patch("/users/{user_id}/role", response_model=AdminUser)
@limiter.limit(WRITE_LIMIT)
def change_role(
    request: Request,
    response: Response,
    user_id: int,
    body: RoleChange,
    db: Session = Depends(get_db),
    actor: User = Depends(require_admin),
) -> AdminUser:
    """Give an account a role. Admins can't change their own, so the last admin can't lock everyone out."""
    target = db.get(User, user_id)
    if target is None or target.is_guest:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such account")
    if target.id == actor.id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="You can't change your own role")
    before = target.role
    if before != body.role:
        target.role = body.role
        audit.record(db, actor, "user.role", "user", target.id, {"role": before}, {"role": body.role})
        db.commit()
        db.refresh(target)
    return _admin_user(target)


@router.get("/audit", response_model=List[AuditEntry])
@limiter.limit(READ_LIMIT)
def audit_log(
    request: Request,
    response: Response,
    limit: int = Query(50, ge=1, le=200),
    before_id: Optional[int] = Query(None, ge=1),
    db: Session = Depends(get_db),
    actor: User = Depends(require_admin),
) -> List[AuditEntry]:
    """The newest admin writes first."""
    rows = audit.recent(db, limit=limit, before_id=before_id)
    names = {u.id: u.username for u in db.query(User).filter(User.id.in_({r.actor_id for r in rows if r.actor_id})).all()}
    return [
        AuditEntry(
            id=r.id, actor_id=r.actor_id, actor=names.get(r.actor_id), action=r.action, target_type=r.target_type,
            target_id=r.target_id, before=r.before, after=r.after, created_at=r.created_at,
        )
        for r in rows
    ]
