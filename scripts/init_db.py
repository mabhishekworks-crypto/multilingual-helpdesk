"""Create the database and load default queues, routing rules and settings.
Run from the project root:  python -m scripts.init_db
"""
from sqlalchemy import select

from app.database import SessionLocal, init_db
from app.models import Queue, RoutingRule


def main() -> None:
    init_db()
    with SessionLocal() as s:
        queues = [q.slug for q in s.scalars(select(Queue).order_by(Queue.id))]
        rules = s.scalars(select(RoutingRule)).all()
    print(f"Database ready. Queues: {queues}. Routing rules: {len(rules)}.")


if __name__ == "__main__":
    main()
