"""Password hashing and user management. Passwords are hashed with bcrypt
(salted, deliberately slow); the plaintext is never stored or logged."""
from __future__ import annotations

import bcrypt
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.enums import Role
from app.models import User

MIN_PASSWORD_LEN = 8
MAX_PASSWORD_BYTES = 72  # bcrypt ignores/rejects anything longer


class WeakPasswordError(ValueError):
    pass


def hash_password(password: str) -> str:
    raw = password.encode("utf-8")
    if len(password) < MIN_PASSWORD_LEN:
        raise WeakPasswordError(f"Password must be at least {MIN_PASSWORD_LEN} characters.")
    if len(raw) > MAX_PASSWORD_BYTES:
        raise WeakPasswordError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes.")
    return bcrypt.hashpw(raw, bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    raw = password.encode("utf-8")
    if len(raw) > MAX_PASSWORD_BYTES:
        return False
    try:
        return bcrypt.checkpw(raw, password_hash.encode("ascii"))
    except ValueError:  # malformed hash
        return False


_dummy_hash: str | None = None


def _dummy() -> str:
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_password("not-a-real-password")
    return _dummy_hash


def authenticate(db: Session, email: str, password: str) -> User | None:
    """Return the user if email+password are right and the account is active.
    A hash check also runs for unknown emails, so response time does not reveal
    which emails exist."""
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    ok = verify_password(password, user.password_hash if user else _dummy())
    if user and ok and user.is_active:
        return user
    return None


def create_user(db: Session, email: str, full_name: str, password: str, role: str) -> User:
    if role not in {r.value for r in Role}:
        raise ValueError(f"unknown role: {role}")
    email = email.strip().lower()
    if db.scalar(select(User).where(User.email == email)):
        raise ValueError(f"user already exists: {email}")
    user = User(email=email, full_name=full_name.strip(), role=role,
                password_hash=hash_password(password))
    db.add(user)
    db.commit()
    return user


# Development-only demo accounts. Override the passwords with the environment
# variables DEMO_ADMIN_PASSWORD / DEMO_AGENT_PASSWORD; refused outside development.
DEMO_USERS = [("admin@example.com", "Demo Admin", Role.ADMIN.value, "DEMO_ADMIN_PASSWORD", "Admin#dev2026"),
              ("agent@example.com", "Demo Agent", Role.AGENT.value, "DEMO_AGENT_PASSWORD", "Agent#dev2026")]


def ensure_demo_users(db: Session, environment: str, env: dict[str, str]) -> list[str]:
    """Create the demo accounts that are missing. Returns the emails created."""
    if environment != "development":
        raise RuntimeError("demo users can only be created when ENVIRONMENT=development")
    created = []
    for email, name, role, var, default in DEMO_USERS:
        if db.scalar(select(func.count()).select_from(User).where(User.email == email)):
            continue
        create_user(db, email, name, env.get(var) or default, role)
        created.append(email)
    return created
