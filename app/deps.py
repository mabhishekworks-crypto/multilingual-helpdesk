"""Authentication dependencies. The session cookie stores only the user id
(signed, not encrypted); the user row is loaded fresh on every request, so
deactivating an account or changing a role takes effect immediately."""
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.enums import Role
from app.models import User


class NotAuthenticated(Exception):
    """Raised by require_user; main.py turns it into a redirect to /login."""


def session_user(request: Request, db: Session) -> User | None:
    uid = request.session.get("uid")
    if not uid:
        return None
    user = db.get(User, uid)
    return user if user is not None and user.is_active else None


def current_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    return session_user(request, db)


def require_user(user: User | None = Depends(current_user)) -> User:
    if user is None:
        raise NotAuthenticated()
    return user


def require_admin(user: User = Depends(require_user)) -> User:
    if user.role != Role.ADMIN.value:
        raise HTTPException(status_code=403, detail="Admins only")
    return user
