"""
The admin portal's API (#115, #176). Every route here is checked on the
server with require_role: users and guests get 403. Moderators can read the
status and city demand; admins can also see and change roles and read the
audit log. Every admin write leaves an audit_log row. Rate limits are
tighter than the rest of the API.
"""

from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rate_limit import limiter
from app.core.security import effective_role, require_admin, require_moderator
from app.models.chat import Chat
from app.models.city_request import CityRequest
from app.models.user import User
from app.schemas.admin import AdminUser, AuditEntry, CityDemand, RoleChange
from app.schemas.curation import FeedbackRow, NoteIn, NoteOut, UnansweredOut
from app.schemas.report import ModeratedUser, ModerationNote, QueueItem, QueueReport, ReportAction, ReportActionResult
from app.services import admin_stats, audit, breaker, curation, moderation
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


# Moderation (#181): moderators and admins.


@router.get("/reports", response_model=List[QueueItem])
@limiter.limit(READ_LIMIT)
def report_queue(
    request: Request,
    response: Response,
    status_: Literal["open", "actioned", "dismissed"] = Query("open", alias="status"),
    db: Session = Depends(get_db),
    actor: User = Depends(require_moderator),
) -> List[QueueItem]:
    """Reported items, most reported first, with their latest 20 reports each."""
    items = moderation.queue(db, status=status_)
    ids = {r.reporter_id for i in items for r in i.reports if r.reporter_id}
    names = {u.id: u.username for u in db.query(User).filter(User.id.in_(ids)).all()} if ids else {}
    return [
        QueueItem(
            target_type=i.target_type, target_id=i.target_id, label=i.label, hidden=i.hidden, exists=i.exists,
            open_reports=i.open_reports, reasons=i.reasons, latest=i.latest,
            reports=[
                QueueReport(id=r.id, reporter_id=r.reporter_id, reporter=names.get(r.reporter_id), reason=r.reason,
                            details=r.details, created_at=r.created_at)
                for r in i.reports
            ],
        )
        for i in items
    ]


@router.post("/reports/resolve", response_model=ReportActionResult)
@limiter.limit(WRITE_LIMIT)
def resolve_reports(
    request: Request,
    response: Response,
    body: ReportAction,
    db: Session = Depends(get_db),
    actor: User = Depends(require_moderator),
) -> ReportActionResult:
    """Hide, unhide, delete or dismiss an item, closing its open reports."""
    if body.target_type not in moderation.TARGETS:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Unknown item type")
    try:
        closed = moderation.resolve(db, actor, body.target_type, body.target_id, body.action)
    except moderation.TargetNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="That item no longer exists; dismiss its reports instead")
    except moderation.ActionNotAllowed as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return ReportActionResult(target_type=body.target_type, target_id=body.target_id, action=body.action, reports_closed=closed)


def _moderated(user: User) -> ModeratedUser:
    return ModeratedUser(id=user.id, username=user.username, warnings=user.warnings or 0, banned=user.banned_at is not None,
                         ban_reason=user.ban_reason, banned_at=user.banned_at)


def _account_to_moderate(db: Session, actor: User, user_id: int) -> User:
    target = db.get(User, user_id)
    if target is None or target.is_guest:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such account")
    if not moderation.can_act_on(actor, target):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can't moderate this account")
    return target


@router.get("/users/{user_id}/moderation", response_model=ModeratedUser)
@limiter.limit(READ_LIMIT)
def moderation_status(request: Request, response: Response, user_id: int, db: Session = Depends(get_db),
                      actor: User = Depends(require_moderator)) -> ModeratedUser:
    target = db.get(User, user_id)
    if target is None or target.is_guest:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such account")
    return _moderated(target)


@router.post("/users/{user_id}/warn", response_model=ModeratedUser)
@limiter.limit(WRITE_LIMIT)
def warn_user(request: Request, response: Response, user_id: int, body: ModerationNote, db: Session = Depends(get_db),
              actor: User = Depends(require_moderator)) -> ModeratedUser:
    return _moderated(moderation.warn(db, actor, _account_to_moderate(db, actor, user_id), body.reason.strip()))


@router.post("/users/{user_id}/ban", response_model=ModeratedUser)
@limiter.limit(WRITE_LIMIT)
def ban_user(request: Request, response: Response, user_id: int, body: ModerationNote, db: Session = Depends(get_db),
             actor: User = Depends(require_moderator)) -> ModeratedUser:
    """A banned account can still sign in, see its own data and delete itself, but can't post, report or upload."""
    return _moderated(moderation.ban(db, actor, _account_to_moderate(db, actor, user_id), body.reason.strip()))


@router.delete("/users/{user_id}/ban", response_model=ModeratedUser)
@limiter.limit(WRITE_LIMIT)
def unban_user(request: Request, response: Response, user_id: int, db: Session = Depends(get_db),
               actor: User = Depends(require_moderator)) -> ModeratedUser:
    return _moderated(moderation.unban(db, actor, _account_to_moderate(db, actor, user_id)))


# Unanswered questions and feedback (#182) ------------------------------------

def _question_out(row, city: str) -> UnansweredOut:
    return UnansweredOut(id=row.id, city=city, place_id=row.place_id, place_name=row.place_name, question=row.question,
                         reason=row.reason, status=row.status, created_at=row.created_at)


def _note_out(note) -> NoteOut:
    return NoteOut(id=note.id, place_id=note.place_id, text=note.text, author_id=note.author_id,
                   question_id=note.question_id, created_at=note.created_at)


@router.get("/questions", response_model=List[UnansweredOut])
@limiter.limit(READ_LIMIT)
def unanswered_questions(
    request: Request,
    response: Response,
    status_: Literal["open", "answered", "dismissed"] = Query("open", alias="status"),
    city: Optional[str] = Query(None, max_length=40),
    place_id: Optional[int] = None,
    db: Session = Depends(get_db),
    actor: User = Depends(require_moderator),
) -> List[UnansweredOut]:
    """Questions we couldn't fully answer (#170), newest first."""
    return [_question_out(q, c) for q, c in curation.questions(db, status=status_, city=city, place_id=place_id)]


@router.post("/questions/{question_id}/note", response_model=NoteOut)
@limiter.limit(WRITE_LIMIT)
def answer_question_as_note(request: Request, response: Response, question_id: int, body: NoteIn,
                            db: Session = Depends(get_db), actor: User = Depends(require_moderator)) -> NoteOut:
    """Answer as a note: it goes on the place and is used in the next answer about it."""
    try:
        return _note_out(curation.answer_as_note(db, actor, question_id, body.text))
    except curation.NotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such question")
    except curation.NoPlace:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="This question isn't about a place in our list, so a note can't be added. Dismiss it instead.")


@router.post("/questions/{question_id}/dismiss", response_model=UnansweredOut)
@limiter.limit(WRITE_LIMIT)
def dismiss_question(request: Request, response: Response, question_id: int, db: Session = Depends(get_db),
                     actor: User = Depends(require_moderator)) -> UnansweredOut:
    try:
        row = curation.dismiss(db, actor, question_id)
    except curation.NotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such question")
    return _question_out(row, db.get(Chat, row.chat_id).city)


@router.get("/places/{place_id}/notes", response_model=List[NoteOut])
@limiter.limit(READ_LIMIT)
def place_notes(request: Request, response: Response, place_id: int, db: Session = Depends(get_db),
                actor: User = Depends(require_moderator)) -> List[NoteOut]:
    return [_note_out(n) for n in curation.notes(db, place_id)]


@router.post("/places/{place_id}/notes", response_model=NoteOut)
@limiter.limit(WRITE_LIMIT)
def add_place_note(request: Request, response: Response, place_id: int, body: NoteIn, db: Session = Depends(get_db),
                   actor: User = Depends(require_moderator)) -> NoteOut:
    try:
        note = curation.add_note(db, actor, place_id, body.text)
    except curation.NotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such place")
    db.commit()
    db.refresh(note)
    return _note_out(note)


@router.delete("/notes/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit(WRITE_LIMIT)
def delete_place_note(request: Request, response: Response, note_id: int, db: Session = Depends(get_db),
                      actor: User = Depends(require_moderator)) -> None:
    try:
        curation.delete_note(db, actor, note_id)
    except curation.NotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such note")


@router.get("/feedback", response_model=List[FeedbackRow])
@limiter.limit(READ_LIMIT)
def plan_feedback(
    request: Request,
    response: Response,
    city: Optional[str] = Query(None, max_length=40),
    place_id: Optional[int] = None,
    rating: Optional[Literal["up", "down"]] = None,
    reason: Optional[Literal["closed", "too_expensive", "unsafe", "not_my_vibe", "too_far", "other"]] = None,
    days: int = Query(30, ge=1, le=365),
    db: Session = Depends(get_db),
    actor: User = Depends(require_moderator),
) -> List[FeedbackRow]:
    """Plan and Stop feedback (#109), newest first."""
    rows = curation.feedback(db, city=city, place_id=place_id, rating=rating, reason=reason, days=days)
    names = curation.place_names(db, (r.catalogue_place_id for r, _ in rows))
    return [
        FeedbackRow(id=r.id, city=r.city, plan_version_id=r.plan_version_id, stop=r.stop_index or None, stop_title=title,
                    place_id=r.catalogue_place_id, place_name=names.get(r.catalogue_place_id), rating=r.rating,
                    reasons=r.reasons or [], note=r.note, trace_id=r.trace_id, updated_at=r.updated_at)
        for r, title in rows
    ]
