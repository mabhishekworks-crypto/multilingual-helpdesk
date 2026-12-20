"""Create a real staff account with a password you type (hidden).

    python -m scripts.create_user agent2@yourcompany.com "Priya Sharma" agent
"""
import getpass
import sys

from sqlalchemy.orm import Session

from app.database import engine, init_db
from app.services.auth import WeakPasswordError, create_user

if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit('usage: python -m scripts.create_user EMAIL "FULL NAME" admin|agent')
    email, name, role = sys.argv[1:]
    password = getpass.getpass("Password (min 8 chars): ")
    if password != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")
    init_db()
    try:
        with Session(engine) as db:
            create_user(db, email, name, password, role)
    except (ValueError, WeakPasswordError) as exc:
        sys.exit(f"Not created: {exc}")
    print(f"Created {role} account for {email}")
