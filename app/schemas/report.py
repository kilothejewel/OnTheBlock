from datetime import datetime
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

# One of the types registered in app/services/moderation.py (place now; experience, photo, question later).
TargetType = Annotated[str, Field(pattern=r"^[a-z_]{1,20}$")]
Reason = Literal["spam", "offensive", "harassment", "wrong_info", "unsafe", "other"]


class ReportCreate(BaseModel):
    target_type: TargetType
    target_id: str = Field(min_length=1, max_length=64)
    reason: Reason
    details: Optional[str] = Field(None, max_length=500)


class ReportReceipt(BaseModel):
    id: int
    status: Literal["open", "actioned", "dismissed"]
    already_reported: bool = False


class QueueReport(BaseModel):
    id: int
    reporter_id: Optional[int] = None
    reporter: Optional[str] = None  # username, while the account exists
    reason: Reason
    details: Optional[str] = None
    created_at: datetime


class QueueItem(BaseModel):
    target_type: str
    target_id: str
    label: Optional[str] = None  # None when the item no longer exists
    hidden: Optional[bool] = None
    exists: bool
    open_reports: int
    reasons: Dict[str, int]
    latest: datetime
    reports: List[QueueReport]


class ReportAction(BaseModel):
    target_type: TargetType
    target_id: str = Field(min_length=1, max_length=64)
    action: Literal["hide", "unhide", "delete", "dismiss"]


class ReportActionResult(BaseModel):
    target_type: str
    target_id: str
    action: str
    reports_closed: int


class ModerationNote(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


class ModeratedUser(BaseModel):
    id: int
    username: Optional[str] = None
    warnings: int
    banned: bool
    ban_reason: Optional[str] = None
    banned_at: Optional[datetime] = None
