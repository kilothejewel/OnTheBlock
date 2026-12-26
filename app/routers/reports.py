"""
POST /reports (#181): anyone with an account, and not banned, can report an
item. Reporting the same item again returns the first report.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rate_limit import limiter
from app.core.security import require_can_post
from app.models.user import User
from app.schemas.report import ReportCreate, ReportReceipt
from app.services import moderation

router = APIRouter(prefix="/reports", tags=["reports"])


@router.post("", response_model=ReportReceipt, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute;50/day")
def create_report(
    request: Request,
    response: Response,
    body: ReportCreate,
    db: Session = Depends(get_db),
    actor: User = Depends(require_can_post),
) -> ReportReceipt:
    if body.target_type not in moderation.TARGETS:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="That can't be reported")
    try:
        row, created = moderation.report(db, actor, body.target_type, body.target_id, body.reason, body.details)
    except moderation.TargetNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="We couldn't find that to report")
    if not created:
        response.status_code = status.HTTP_200_OK
    return ReportReceipt(id=row.id, status=row.status, already_reported=not created)
