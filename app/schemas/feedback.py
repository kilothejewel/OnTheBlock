from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

Reason = Literal["closed", "too_expensive", "unsafe", "not_my_vibe", "too_far", "other"]


class FeedbackIn(BaseModel):
    plan_version_id: str = Field(min_length=1, max_length=36)
    stop: Optional[int] = Field(None, ge=1, le=50, description="The Stop's number in the Plan; leave out for the whole Plan")
    rating: Literal["up", "down"]
    reasons: List[Reason] = Field(default_factory=list, max_length=6)
    note: Optional[str] = Field(None, max_length=200)


class FeedbackOut(BaseModel):
    plan_version_id: str
    stop: Optional[int] = None
    rating: Literal["up", "down"]
    reasons: List[Reason]
    note: Optional[str] = None
    updated_at: datetime
