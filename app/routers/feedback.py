"""
Feedback on Stops and Plans (#109): guests and accounts, on their own Plans.
POST gives or replaces it, DELETE takes it back, GET lists yours for a Plan.
"""

from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rate_limit import limiter
from app.core.security import get_actor
from app.models.feedback import PlanFeedback
from app.models.user import User
from app.schemas.feedback import FeedbackIn, FeedbackOut
from app.services import feedback as service

router = APIRouter(prefix="/feedback", tags=["feedback"])

NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="We couldn't find that Plan or Stop")


def _out(row: PlanFeedback) -> FeedbackOut:
    return FeedbackOut(plan_version_id=row.plan_version_id, stop=row.stop_index or None, rating=row.rating,
                       reasons=row.reasons or [], note=row.note, updated_at=row.updated_at)


@router.post("", response_model=FeedbackOut)
@limiter.limit("30/minute")
def give_feedback(request: Request, response: Response, body: FeedbackIn, background: BackgroundTasks,
                  db: Session = Depends(get_db), actor: User = Depends(get_actor)) -> FeedbackOut:
    try:
        row, notify = service.give(db, actor, body.plan_version_id, body.stop, body.rating, body.reasons, body.note)
    except service.NotFound:
        raise NOT_FOUND
    if notify:
        background.add_task(service.notify_unsafe, row.id)
    return _out(row)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("30/minute")
def withdraw_feedback(request: Request, response: Response, plan_version_id: str = Query(..., max_length=36),
                      stop: Optional[int] = Query(None, ge=1, le=50), db: Session = Depends(get_db),
                      actor: User = Depends(get_actor)) -> None:
    try:
        service.withdraw(db, actor, plan_version_id, stop)
    except service.NotFound:
        raise NOT_FOUND


@router.get("", response_model=List[FeedbackOut])
@limiter.limit("60/minute")
def my_feedback(request: Request, response: Response, plan_version_id: str = Query(..., max_length=36),
                db: Session = Depends(get_db), actor: User = Depends(get_actor)) -> List[FeedbackOut]:
    try:
        return [_out(r) for r in service.mine(db, actor, plan_version_id)]
    except service.NotFound:
        raise NOT_FOUND
