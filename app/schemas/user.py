from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, EmailStr, Field


class UserCreate(BaseModel):
    email: EmailStr
    username: str = Field(..., min_length=3, max_length=50)
    password: str = Field(..., min_length=8, max_length=128)


class UserLogin(BaseModel):
    identifier: str = Field(..., description="Email address or username")
    password: str


class AccountDelete(BaseModel):
    """Deleting an account (#61) asks for the password again."""

    password: str = Field(min_length=1, max_length=128)


class UserResponse(BaseModel):
    id: int
    username: Optional[str] = None  # empty for a guest
    email: Optional[EmailStr] = None
    is_guest: bool = False
    role: Literal["user", "moderator", "admin"] = "user"  # who may use /admin (#176)
    banned: bool = False  # can't post or report (#181)
    created_at: datetime

    model_config = {"from_attributes": True}


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    refresh_token: Optional[str] = None  # accounts only (#50): send to /auth/refresh for a new pair
    expires_in: Optional[int] = None  # seconds the access token lasts
    is_guest: bool = False
    claimed_chats: int = 0  # chats kept from a guest session on sign-up or log-in (#125)
