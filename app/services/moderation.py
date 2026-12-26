"""
Reports and the moderation queue (#181).

Anyone with an account can report an item. Items are named by a target type
and id; each type registers how to find, hide, unhide and delete its items
here, so experiences, photos and questions (#185, #178, #192) plug in as they
land without changing the queue.

- Three open reports from different people hide an item that is user content
  (`auto_hide`), pending review. Places are curated by us, so reports only
  put them in the queue; a moderator decides.
- A moderator resolves every open report on an item at once: hide, unhide,
  delete (where the type allows it) or dismiss (the item was fine: it is
  shown again if reports hid it). Warnings and bans are per account.
- Every moderator action leaves an audit_log row in the same transaction;
  an automatic hide is recorded with no actor.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.place import Place
from app.models.report import Report
from app.models.user import User
from app.services import audit

AUTO_HIDE_AT = 3
REASONS = ("spam", "offensive", "harassment", "wrong_info", "unsafe", "other")
ACTIONS = ("hide", "unhide", "delete", "dismiss")


class TargetNotFound(Exception):
    """No such item, or one that can't be reported (a Demo mode place)."""


class ActionNotAllowed(Exception):
    """The action doesn't apply to this kind of item (deleting a place)."""


@dataclass(frozen=True)
class Target:
    """How the queue reaches one kind of reportable item."""

    kind: str
    load: Callable[[Session, str], Optional[object]]
    label: Callable[[object], str]
    is_hidden: Callable[[object], bool]
    set_hidden: Callable[[object, bool], None]
    auto_hide: bool
    delete: Optional[Callable[[Session, object], None]] = None
    owner_id: Callable[[object], Optional[int]] = lambda item: None


TARGETS: Dict[str, Target] = {}


def register(target: Target) -> None:
    TARGETS[target.kind] = target


def _load_place(db: Session, key: str) -> Optional[Place]:
    # Only catalogue places (numeric ids); Demo mode places aren't stored.
    return db.get(Place, int(key)) if key.isdigit() else None


register(Target(
    kind="place",
    load=_load_place,
    label=lambda p: p.name,
    is_hidden=lambda p: bool(p.hidden),
    set_hidden=lambda p, hidden: setattr(p, "hidden", hidden),
    auto_hide=False,
))


def target_for(kind: str) -> Target:
    target = TARGETS.get(kind)
    if target is None:
        raise TargetNotFound(kind)
    return target


def _item(db: Session, kind: str, target_id: str):
    target = target_for(kind)
    item = target.load(db, target_id)
    if item is None:
        raise TargetNotFound(f"{kind}:{target_id}")
    return target, item


def open_count(db: Session, kind: str, target_id: str) -> int:
    return (
        db.query(func.count(Report.id))
        .filter(Report.target_type == kind, Report.target_id == target_id, Report.status == "open")
        .scalar()
    )


def report(db: Session, reporter: User, kind: str, target_id: str, reason: str, details: Optional[str]) -> tuple[Report, bool]:
    """
    File a report and commit. Returns (report, created): reporting the same
    item twice returns the first report and changes nothing. Reporting your
    own item is allowed but doesn't count toward auto-hide.
    """
    target, item = _item(db, kind, target_id)
    existing = (
        db.query(Report)
        .filter(Report.reporter_id == reporter.id, Report.target_type == kind, Report.target_id == target_id)
        .one_or_none()
    )
    if existing is not None:
        return existing, False
    row = Report(target_type=kind, target_id=target_id, reporter_id=reporter.id, reason=reason,
                 details=(details or "").strip() or None)
    db.add(row)
    db.flush()
    owner = target.owner_id(item)
    if target.auto_hide and not target.is_hidden(item) and owner != reporter.id:
        counted = db.query(func.count(func.distinct(Report.reporter_id))).filter(
            Report.target_type == kind, Report.target_id == target_id, Report.status == "open",
            Report.reporter_id.isnot(None),
        )
        if owner is not None:
            counted = counted.filter(Report.reporter_id != owner)
        reporters = counted.scalar()
        if reporters >= AUTO_HIDE_AT:
            target.set_hidden(item, True)
            audit.record(db, None, "report.auto_hide", kind, target_id, {"hidden": False},
                         {"hidden": True, "open_reports": reporters})
    db.commit()
    db.refresh(row)
    return row, True


@dataclass
class QueueItem:
    target_type: str
    target_id: str
    label: Optional[str]
    hidden: Optional[bool]
    exists: bool
    open_reports: int
    reasons: Dict[str, int]
    latest: datetime
    reports: List[Report]


def queue(db: Session, status: str = "open", limit: int = 50) -> List[QueueItem]:
    """Items with reports in this status, most reported first, then the most recent."""
    groups = (
        db.query(Report.target_type, Report.target_id, func.count(Report.id).label("n"), func.max(Report.created_at).label("latest"))
        .filter(Report.status == status)
        .group_by(Report.target_type, Report.target_id)
        .order_by(func.count(Report.id).desc(), func.max(Report.created_at).desc())
        .limit(limit)
        .all()
    )
    items = []
    for g in groups:
        rows = (
            db.query(Report)
            .filter(Report.target_type == g.target_type, Report.target_id == g.target_id, Report.status == status)
            .order_by(Report.created_at.desc())
            .limit(20)
            .all()
        )
        target = TARGETS.get(g.target_type)
        item = target.load(db, g.target_id) if target else None
        reasons: Dict[str, int] = {}
        for r in rows:
            reasons[r.reason] = reasons.get(r.reason, 0) + 1
        items.append(QueueItem(
            target_type=g.target_type, target_id=g.target_id,
            label=target.label(item) if item is not None else None,
            hidden=target.is_hidden(item) if item is not None else None,
            exists=item is not None, open_reports=g.n, reasons=reasons, latest=g.latest, reports=rows,
        ))
    return items


def resolve(db: Session, moderator: User, kind: str, target_id: str, action: str) -> int:
    """
    Act on an item and close its open reports; commit. Returns how many
    reports were closed. Deleting needs the type to allow it. An item that is
    already gone can only be dismissed (its reports are closed).
    """
    target = target_for(kind)
    item = target.load(db, target_id)
    if item is None and action != "dismiss":
        raise TargetNotFound(f"{kind}:{target_id}")
    if action == "delete" and target.delete is None:
        raise ActionNotAllowed(f"{kind} can't be deleted here; hide it instead")

    before = {"hidden": target.is_hidden(item)} if item is not None else None
    after = dict(before) if before else None
    if action == "hide":
        target.set_hidden(item, True)
        after = {"hidden": True}
    elif action == "unhide":
        target.set_hidden(item, False)
        after = {"hidden": False}
    elif action == "dismiss" and item is not None and target.is_hidden(item) and _hidden_by_reports(db, kind, target_id):
        target.set_hidden(item, False)  # the reports were wrong: show it again
        after = {"hidden": False}
    elif action == "delete":
        target.delete(db, item)
        after = {"deleted": True}

    now = datetime.utcnow()
    closed = (
        db.query(Report)
        .filter(Report.target_type == kind, Report.target_id == target_id, Report.status == "open")
        .update({"status": "dismissed" if action == "dismiss" else "actioned", "moderator_id": moderator.id,
                 "resolution": action, "resolved_at": now}, synchronize_session=False)
    )
    audit.record(db, moderator, f"report.{action}", kind, target_id, before, {**(after or {}), "reports_closed": closed})
    db.commit()
    return closed


def _hidden_by_reports(db: Session, kind: str, target_id: str) -> bool:
    """Whether the item's latest hide or unhide was the automatic one, not a moderator's."""
    from app.models.audit_log import AuditLog

    last = (
        db.query(AuditLog)
        .filter(AuditLog.target_type == kind, AuditLog.target_id == target_id,
                AuditLog.action.in_(("report.auto_hide", "report.hide", "report.unhide")))
        .order_by(AuditLog.id.desc())
        .first()
    )
    return last is not None and last.action == "report.auto_hide"


def can_act_on(moderator: User, target: User) -> bool:
    """Moderators can warn or ban users; admins can also ban moderators. Nobody can ban themselves or an admin."""
    from app.core.security import ROLES, effective_role

    if target.id == moderator.id or target.is_guest:
        return False
    return ROLES.index(effective_role(target)) < ROLES.index(effective_role(moderator))


def warn(db: Session, moderator: User, user: User, reason: str) -> User:
    before = user.warnings or 0
    user.warnings = before + 1
    audit.record(db, moderator, "user.warn", "user", user.id, {"warnings": before}, {"warnings": user.warnings, "reason": reason})
    db.commit()
    db.refresh(user)
    return user


def ban(db: Session, moderator: User, user: User, reason: str) -> User:
    if user.banned_at is None:
        user.banned_at = datetime.utcnow()
        user.ban_reason = reason
        audit.record(db, moderator, "user.ban", "user", user.id, {"banned": False}, {"banned": True, "reason": reason})
        db.commit()
        db.refresh(user)
    return user


def unban(db: Session, moderator: User, user: User) -> User:
    if user.banned_at is not None:
        before = {"banned": True, "reason": user.ban_reason}
        user.banned_at = None
        user.ban_reason = None
        audit.record(db, moderator, "user.unban", "user", user.id, before, {"banned": False})
        db.commit()
        db.refresh(user)
    return user
