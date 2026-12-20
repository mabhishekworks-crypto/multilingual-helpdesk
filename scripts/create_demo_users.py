"""Create the development demo accounts (admin + agent). Safe to re-run.

    python -m scripts.create_demo_users

Only works when ENVIRONMENT=development. Change the passwords by setting
DEMO_ADMIN_PASSWORD / DEMO_AGENT_PASSWORD before running (they are only read
when an account is first created). See docs/STEP9_STATUS.md for the defaults.
"""
import os

from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import engine, init_db
from app.services.auth import DEMO_USERS, ensure_demo_users

if __name__ == "__main__":
    init_db()
    with Session(engine) as db:
        created = ensure_demo_users(db, get_settings().environment, dict(os.environ))
    print("Created:", created or "nothing (accounts already exist)")
    print("Demo accounts:", ", ".join(email for email, *_ in DEMO_USERS))
