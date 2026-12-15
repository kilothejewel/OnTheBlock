from datetime import datetime
from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel

Role = Literal["user", "moderator", "admin"]


class AdminUser(BaseModel):
    id: int
    username: Optional[str] = None
    email: Optional[str] = None
    role: Role
    created_at: datetime


class RoleChange(BaseModel):
    role: Role


class AuditEntry(BaseModel):
    id: int
    actor_id: Optional[int] = None
    actor: Optional[str] = None  # the actor's username, when they still exist
    action: str
    target_type: str
    target_id: Optional[str] = None
    before: Optional[Dict[str, Any]] = None
    after: Optional[Dict[str, Any]] = None
    created_at: datetime


class CityDemand(BaseModel):
    city: str
    requests: int
    people: int
    latest: datetime


