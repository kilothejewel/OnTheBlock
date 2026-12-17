"""
The daily Plan cap (#115): at most OTB_DAILY_PLAN_CAP new Plans a UTC day
for everyone together, set below the LLM providers' free daily limits.
Past it, a new Plan gets "We're at capacity today" (retryable false); saved
Plans and existing chats still work. Counted in the quota table, so every
worker shares one count.
"""

from datetime import timezone

from app.core.config import settings
from app.services.quota import Quota, quota

PLANS = "plans"
AT_CAPACITY = "We're at capacity today. Please try again tomorrow."


def _counter() -> Quota:
    return Quota(quota.bind, limits={PLANS: {"day": settings.DAILY_PLAN_CAP}}, pool_caps={}, clock=quota.clock)


def take_plan_capacity(pool: str = "users") -> bool:
    """Count one new Plan against today's cap; False when the cap is reached (nothing counted)."""
    if settings.DAILY_PLAN_CAP < 1:
        return False
    return _counter().take(PLANS, pool=pool)


def give_back_plan_capacity(pool: str = "users") -> None:
    """Undo a take for a Plan that wasn't made."""
    _counter().give_back(PLANS, pool=pool)


def plans_today() -> dict:
    counter = _counter()
    today = counter.clock().astimezone(timezone.utc).date()
    used = next((row["used"] for row in counter.report() if row["resource"] == PLANS and row["period"] == "day"), 0)
    return {"day": today.isoformat(), "used": used, "cap": settings.DAILY_PLAN_CAP}
