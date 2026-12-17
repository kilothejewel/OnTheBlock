"""
The admin dashboard's numbers (#177), read from the database: Plans made
today and this month (from the planner traces, #105), how often the LLM
chain fell back, errors, and new accounts and guests. Times are UTC.
"""

from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.chat import PlanTrace
from app.models.user import User
from app.services.capacity import plans_today
from app.services.quota import quota

FALLBACK_WINDOW_DAYS = 7


def _fell_back(data: Dict[str, Any]) -> bool:
    """True when any LLM step in this trace tried another provider first."""
    return any(step.get("fallbacks") for step in (data.get("llm") or {}).values() if isinstance(step, dict))


def stats(db: Session, now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or datetime.utcnow()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month = today.replace(day=1)
    week = now - timedelta(days=FALLBACK_WINDOW_DAYS)

    def plans_since(start: datetime) -> int:
        return db.query(func.count(PlanTrace.id)).filter(
            PlanTrace.kind == "plan", PlanTrace.outcome == "ok", PlanTrace.created_at >= start
        ).scalar() or 0

    def errors_since(start: datetime) -> int:
        return db.query(func.count(PlanTrace.id)).filter(PlanTrace.outcome == "error", PlanTrace.created_at >= start).scalar() or 0

    recent = db.query(PlanTrace.data).filter(PlanTrace.created_at >= week).all()
    with_llm = [data for (data,) in recent if (data or {}).get("llm")]
    fell_back = sum(1 for data in with_llm if _fell_back(data))

    accounts = db.query(User).filter(User.is_guest.is_(False))
    guests = db.query(User).filter(User.is_guest.is_(True))
    return {
        "plans": {
            "today": plans_since(today),
            "month": plans_since(month),
            "cap": plans_today(),
        },
        "errors": {"today": errors_since(today), "week": errors_since(week)},
        "llm": {
            "window_days": FALLBACK_WINDOW_DAYS,
            "runs": len(with_llm),
            "fell_back": fell_back,
            "fallback_rate": round(fell_back / len(with_llm), 3) if with_llm else None,
        },
        "users": {
            "accounts": accounts.count(),
            "new_today": accounts.filter(User.created_at >= today).count(),
            "new_week": accounts.filter(User.created_at >= week).count(),
            "guests_active_today": guests.filter(User.last_seen_at >= today).count(),
            "guests_new_today": guests.filter(User.created_at >= today).count(),
        },
        "quota": quota.report(),
    }
