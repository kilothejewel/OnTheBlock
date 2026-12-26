from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.http_client import get_http_client
from app.core.rate_limit import limiter
from app.core.security import (
    ACCESS_TOKEN_TYPE,
    create_access_token,
    effective_role,
    create_guest_token,
    get_actor,
    get_password_hash,
    optional_actor,
    require_account,
    verify_password,
)
from app.models.user import User
from app.schemas.user import AccountDelete, Token, UserCreate, UserLogin, UserResponse
from app.services import guests
from app.services.accounts import delete_account
from app.services import refresh_tokens

router = APIRouter(prefix="/auth", tags=["auth"])

TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def _issue_token(db: Session, user: User, claimed_chats: int = 0, family_id: Optional[str] = None, refresh: Optional[str] = None) -> Token:
    """A 15-minute access token and a refresh token (#50); a sign-in starts a new refresh family."""
    if refresh is None:
        refresh = refresh_tokens.issue(db, user, family_id=family_id)
        db.commit()
    return Token(
        access_token=create_access_token(data={"sub": str(user.id), "type": ACCESS_TOKEN_TYPE}),
        refresh_token=refresh, expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60, claimed_chats=claimed_chats,
    )


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=200)


SESSION_EXPIRED = "Session expired, please sign in again"


@router.post("/register", response_model=Token, status_code=status.HTTP_201_CREATED)
def register(payload: UserCreate, db: Session = Depends(get_db), actor: Optional[User] = Depends(optional_actor)) -> Token:
    """
    Register a new user. Enforces unique email + username, stores a bcrypt hash of
    the password, and returns a JWT immediately (auto-login on register).

    Sent with a guest token, the guest becomes the account in place (same user
    id), so everything they made as a guest stays theirs; `claimed_chats` says how many chats.
    """
    existing = (
        db.query(User)
        # Emails compare without case: OTB_ADMIN_EMAILS matches without case, so
        # "You@example.com" must not become a second account beside "you@example.com".
        .filter((func.lower(User.email) == payload.email.lower()) | (User.username == payload.username))
        .first()
    )
    if existing is not None:
        conflict = "email" if (existing.email or "").lower() == payload.email.lower() else "username"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A user with this {conflict} already exists",
        )

    hashed = get_password_hash(payload.password)
    if actor is not None and actor.is_guest:
        claimed = guests.claim_by_register(db, actor, username=payload.username, email=payload.email, hashed_password=hashed)
        return _issue_token(db, actor, claimed)

    user = User(username=payload.username, email=payload.email, hashed_password=hashed)
    db.add(user)
    db.commit()
    db.refresh(user)
    return _issue_token(db, user)


@router.post("/login", response_model=Token)
def login(payload: UserLogin, db: Session = Depends(get_db), actor: Optional[User] = Depends(optional_actor)) -> Token:
    """
    Verify credentials (email or username + password) and return a JWT. Sent
    with a guest token, the guest's chats and today's Plan counts move to the
    account and the guest is removed.
    """
    user = guests.find_account(db, payload.identifier)
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email/username or password",
        )
    claimed = 0
    if actor is not None and actor.is_guest:
        claimed = guests.claim_by_login(db, actor, user)
    return _issue_token(db, user, claimed)


@router.post("/refresh", response_model=Token)
@limiter.limit("30/minute")
def refresh(request: Request, response: Response, body: RefreshRequest, db: Session = Depends(get_db)) -> Token:
    """
    A new access token and refresh token for a refresh token (#50). The old
    one is spent; within 30 s it still works once more, after that its reuse
    signs every device of that sign-in out. Every refusal is the same 401.
    """
    try:
        user, successor = refresh_tokens.rotate(db, body.refresh_token)
    except refresh_tokens.RefreshRefused:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=SESSION_EXPIRED)
    return _issue_token(db, user, refresh=successor)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(body: RefreshRequest, db: Session = Depends(get_db)) -> None:
    """Sign this session out everywhere it was refreshed. 204 even for an unknown token."""
    refresh_tokens.log_out(db, body.refresh_token)


class GuestRequest(BaseModel):
    turnstile_token: Optional[str] = None  # needed only when OTB_TURNSTILE_SECRET is set


async def _turnstile_ok(token: Optional[str], ip: Optional[str]) -> bool:
    if not settings.TURNSTILE_SECRET:
        return True
    if not token:
        return False
    try:
        response = await get_http_client().post(
            TURNSTILE_VERIFY_URL, data={"secret": settings.TURNSTILE_SECRET, "response": token, "remoteip": ip or ""}
        )
        return bool(response.json().get("success"))
    except Exception:
        return False


@router.post("/guest", response_model=Token, status_code=status.HTTP_201_CREATED)
async def create_guest_session(request: Request, body: Optional[GuestRequest] = None, db: Session = Depends(get_db)) -> Token:
    """
    Start using the app without an account: a guest session with no email,
    name or password (#125). The token lasts 30 days. At most
    OTB_GUEST_SESSIONS_PER_IP_DAY new guests a day per IP.
    """
    ip = request.client.host if request.client else None
    if not await _turnstile_ok(body.turnstile_token if body else None, ip):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Please complete the check and try again.")
    guest = guests.create_guest(db, ip)
    if guest is None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many guest sessions from your network today. Create a free account to keep going.",
        )
    return Token(access_token=create_guest_token(guest.id), is_guest=True)


@router.get("/me", response_model=UserResponse)
def read_current_user(current_user: User = Depends(get_actor)) -> UserResponse:
    """Return the signed-in user's profile, or a guest's (no email or username), with their role."""
    return UserResponse.model_validate(current_user).model_copy(
        update={"role": effective_role(current_user), "banned": current_user.banned_at is not None}
    )


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("5/minute")  # the password check must not become a guessing oracle
def delete_me(request: Request, response: Response, body: AccountDelete, db: Session = Depends(get_db), account: User = Depends(require_account)) -> None:
    """
    Delete the account and everything that is theirs (#61): chats, History,
    Favorites and Plan counts. Asks for the password again; a wrong one is a
    403 (not 401, which would sign the web app out). Guests have no account:
    they get 401 account_required, and idle guests are removed after 30 days.
    """
    if not verify_password(body.password, account.hashed_password):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="That password isn't right.")
    delete_account(db, account)
