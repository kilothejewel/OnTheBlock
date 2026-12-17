"""
Admin commands (#176).

    python -m app.admin grant <email> <role>    role: user, moderator or admin

Grants run against OTB_DATABASE_URL and leave an audit row with no actor.
"""

import sys
from typing import List, Optional

from sqlalchemy import func

from app.core.security import ROLES

USAGE = "usage: python -m app.admin grant <email> <user|moderator|admin>"


def grant(email: str, role: str, db=None) -> str:
    """Give the account with this email a role; returns what happened."""
    import app.models  # noqa: F401  (registers every table)
    from app.core.database import SessionLocal
    from app.models.user import User
    from app.services import audit

    if role not in ROLES:
        raise ValueError(f"role must be one of {', '.join(ROLES)}")
    own = db is None
    db = db or SessionLocal()
    try:
        user = db.query(User).filter(func.lower(User.email) == email.strip().lower(), User.is_guest.is_(False)).first()
        if user is None:
            raise LookupError(f"no account with email {email}")
        if user.role == role:
            return f"{user.username} is already {role}"
        before = user.role
        user.role = role
        audit.record(db, None, "user.role", "user", user.id, {"role": before}, {"role": role})
        db.commit()
        return f"{user.username}: {before} -> {role}"
    finally:
        if own:
            db.close()


def main(argv: Optional[List[str]] = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 3 or args[0] != "grant":
        sys.stderr.write(USAGE + "\n")
        return 2
    try:
        sys.stdout.write(grant(args[1], args[2]) + "\n")
    except (ValueError, LookupError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
