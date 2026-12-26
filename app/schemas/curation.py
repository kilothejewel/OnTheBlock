from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class UnansweredOut(BaseModel):
    id: int
    city: str
    place_id: Optional[int] = None  # None: not a catalogue place, so it can only be dismissed
    place_name: Optional[str] = None
    question: str
    reason: str
    status: Literal["open", "answered", "dismissed"]
    created_at: datetime


class NoteIn(BaseModel):
    text: str = Field(min_length=3, max_length=500)


class NoteOut(BaseModel):
    id: int
    place_id: int
    text: str
    author_id: Optional[int] = None
    question_id: Optional[int] = None
    created_at: datetime


class FeedbackRow(BaseModel):
    id: int
    city: str
    plan_version_id: str
    stop: Optional[int] = None  # None: the whole Plan
    stop_title: Optional[str] = None
    place_id: Optional[int] = None
    place_name: Optional[str] = None
    rating: Literal["up", "down"]
    reasons: List[str]
    note: Optional[str] = None
    trace_id: Optional[str] = None
    updated_at: datetime
