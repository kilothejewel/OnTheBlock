"""
Admin status (#115): today's Plans against the daily cap, quota used per
resource (day and month), and the circuit breakers' states. Admins only:
an account whose email is in OTB_ADMIN_EMAILS. No user data.
"""

from typing import Any, Dict

from fastapi import APIRouter, Depends

from app.core.security import require_admin
from app.models.user import User
from app.services import breaker
from app.services.capacity import plans_today
from app.services.quota import quota

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/status")
def admin_status(admin: User = Depends(require_admin)) -> Dict[str, Any]:
    return {"plans": plans_today(), "quota": quota.report(), "breakers": breaker.report()}
