"""
In-app feedback on Stops and Plans (#109).

Thumbs up or down on each Stop and on the whole Plan; a thumbs down can
carry reasons and a short note. One per person per Stop per Plan version:
giving it again replaces it. Guests can give it too.

"Unsafe" goes to the team at once: the first time a Stop is marked unsafe,
a message is posted to OTB_FEEDBACK_WEBHOOK_URL (a Slack incoming webhook)
after the response is sent. Without a URL it is logged as a warning.
"""

import logging
from datetime import datetime
from typing import List, Optional

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.chat import Chat, PlanVersion
from app.models.feedback import PlanFeedback
from app.models.place import Place
from app.models.user import User

log = logging.getLogger(__name__)


def session_factory() -> Session:
    """A session for the background alert, which outlives the request's session."""
    from app.core.database import SessionLocal

    return SessionLocal()

REASONS = ("closed", "too_expensive", "unsafe", "not_my_vibe", "too_far", "other")
REASON_WORDS = {"closed": "closed", "too_expensive": "too expensive", "unsafe": "unsafe", "not_my_vibe": "not my vibe",
                "too_far": "too far", "other": "other"}


class NotFound(Exception):
    """No such Plan version for this person, or no such Stop in it."""


def _plan(db: Session, actor: User, plan_version_id: str) -> tuple[PlanVersion, Chat]:
    row = (
        db.query(PlanVersion, Chat)
        .join(Chat, Chat.id == PlanVersion.chat_id)
        .filter(PlanVersion.id == plan_version_id, Chat.user_id == actor.id)
        .one_or_none()
    )
    if row is None:
        raise NotFound(plan_version_id)
    return row


def give(db: Session, actor: User, plan_version_id: str, stop: Optional[int], rating: str,
         reasons: List[str], note: Optional[str]) -> tuple[PlanFeedback, bool]:
    """
    Save feedback and commit. Returns (row, notify): notify is True when this
    is the first time this Stop or Plan was marked unsafe, so the caller
    sends the alert. A thumbs up has no reasons or note.
    """
    version, chat = _plan(db, actor, plan_version_id)
    index = stop or 0
    stops = (version.data or {}).get("stops", [])
    stored = None
    if index:
        if index > len(stops):
            raise NotFound(f"{plan_version_id}#{index}")
        stored = stops[index - 1]
    if rating == "up":
        reasons, note = [], None
    reasons = [r for r in REASONS if r in set(reasons)]  # known ones, in a fixed order
    note = (note or "").strip()[:200] or None

    row = (
        db.query(PlanFeedback)
        .filter(PlanFeedback.user_id == actor.id, PlanFeedback.plan_version_id == version.id, PlanFeedback.stop_index == index)
        .one_or_none()
    )
    was_unsafe = row is not None and "unsafe" in (row.reasons or [])
    if row is None:
        row = PlanFeedback(plan_version_id=version.id, user_id=actor.id, stop_index=index, city=chat.city,
                           trace_id=version.trace_id)
        db.add(row)
    row.slot_id = stored.get("slot_id") if stored else None
    row.catalogue_place_id = stored.get("catalogue_place_id") if stored else None
    row.google_place_id = stored.get("google_place_id") if stored else None
    row.rating, row.reasons, row.note = rating, reasons, note
    row.updated_at = datetime.utcnow()
    notify = "unsafe" in reasons and not was_unsafe and row.notified_at is None
    db.commit()
    db.refresh(row)
    return row, notify


def withdraw(db: Session, actor: User, plan_version_id: str, stop: Optional[int]) -> bool:
    """Take feedback back. Returns whether there was any."""
    version, _ = _plan(db, actor, plan_version_id)
    gone = (
        db.query(PlanFeedback)
        .filter(PlanFeedback.user_id == actor.id, PlanFeedback.plan_version_id == version.id,
                PlanFeedback.stop_index == (stop or 0))
        .delete(synchronize_session=False)
    )
    db.commit()
    return bool(gone)


def mine(db: Session, actor: User, plan_version_id: str) -> List[PlanFeedback]:
    version, _ = _plan(db, actor, plan_version_id)
    return (
        db.query(PlanFeedback)
        .filter(PlanFeedback.user_id == actor.id, PlanFeedback.plan_version_id == version.id)
        .order_by(PlanFeedback.stop_index)
        .all()
    )


def alert_text(db: Session, row: PlanFeedback) -> str:
    """The message for the team: where, what was said, and how to find the trace. No user details."""
    what = "the whole Plan"
    if row.stop_index:
        place = db.get(Place, row.catalogue_place_id) if row.catalogue_place_id else None
        version = db.get(PlanVersion, row.plan_version_id)
        stops = (version.data or {}).get("stops", []) if version else []
        title = stops[row.stop_index - 1].get("title") if len(stops) >= row.stop_index else None
        what = f"Stop {row.stop_index}: {place.name if place else (title or 'unknown place')}"
    reasons = ", ".join(REASON_WORDS.get(r, r) for r in row.reasons)
    lines = [f":warning: Unsafe feedback in {row.city}", what, f"Reasons: {reasons}"]
    if row.note:
        lines.append(f"Note: {row.note}")
    lines.append(f"Plan version {row.plan_version_id}" + (f", trace {row.trace_id}" if row.trace_id else ""))
    return "\n".join(lines)


def send(text: str) -> None:
    """Post to the webhook; never raises (feedback is already saved)."""
    url = settings.FEEDBACK_WEBHOOK_URL
    if not url:
        log.warning("unsafe feedback (no OTB_FEEDBACK_WEBHOOK_URL set): %s", text.replace("\n", " | "))
        return
    try:
        httpx.post(url, json={"text": text}, timeout=10).raise_for_status()
    except httpx.HTTPError as exc:
        log.error("couldn't post unsafe feedback to the webhook: %s", exc)


def notify_unsafe(feedback_id: int) -> None:
    """Background task: build the alert in its own session, send it, mark it sent."""
    db = session_factory()
    try:
        row = db.get(PlanFeedback, feedback_id)
        if row is None or row.notified_at is not None:
            return
        send(alert_text(db, row))
        row.notified_at = datetime.utcnow()
        db.commit()
    finally:
        db.close()
