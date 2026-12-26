from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint

from app.core.database import Base


class Report(Base):
    """
    Someone telling us an item is abusive or wrong (#181). Targets are named
    by type and id (app/services/moderation.py lists the types), so one table
    serves places now and experiences, photos and questions as they land.
    One report per person per item; the reporter is kept only while their
    account exists (SET NULL), and a report outlives the item it was about.
    """

    __tablename__ = "reports"

    id = Column(Integer, primary_key=True)
    target_type = Column(String(20), nullable=False)
    target_id = Column(String(64), nullable=False)
    reporter_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    reason = Column(String(20), nullable=False)  # spam, offensive, harassment, wrong_info, unsafe, other
    details = Column(String(500), nullable=True)
    status = Column(String(20), nullable=False, default="open", server_default="open")  # open, actioned, dismissed
    moderator_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    resolution = Column(String(20), nullable=True)  # hide, delete, dismiss, unhide
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    resolved_at = Column(DateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint("reporter_id", "target_type", "target_id", name="uq_reports_reporter_target"),
        Index("ix_reports_target_status", "target_type", "target_id", "status"),
    )
