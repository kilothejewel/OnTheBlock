from datetime import datetime

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint

from app.core.database import Base


class PlanFeedback(Base):
    """
    Thumbs up or down on a Stop or a whole Plan (#109). One per person per
    Stop per Plan version: giving it again replaces it. `stop_index` is the
    Stop's 1-based number in the Plan, 0 for the whole Plan. The slot and
    place are copied from the Plan so the admin portal (#182) can filter by
    place. Goes with the Plan version (and so with the chat and the account).
    """

    __tablename__ = "plan_feedback"

    id = Column(Integer, primary_key=True)
    plan_version_id = Column(String(36), ForeignKey("plan_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    stop_index = Column(Integer, nullable=False, default=0)
    slot_id = Column(String(40), nullable=True)
    catalogue_place_id = Column(Integer, nullable=True, index=True)
    google_place_id = Column(String(255), nullable=True)
    city = Column(String(40), nullable=False)
    rating = Column(String(4), nullable=False)  # up, down
    reasons = Column(JSON, nullable=False, default=list)  # closed, too_expensive, unsafe, not_my_vibe, too_far, other
    note = Column(String(200), nullable=True)
    trace_id = Column(String(64), nullable=True)
    notified_at = Column(DateTime, nullable=True)  # when unsafe feedback was sent to the team
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint("user_id", "plan_version_id", "stop_index", name="uq_plan_feedback_one_each"),)
