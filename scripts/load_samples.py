"""Load the labelled sample tickets into the running database.

    python -m scripts.load_samples             # all 769 sample tickets (dev + held-out)
    python -m scripts.load_samples --dev-only  # the 499 dev tickets only

Each sample goes through the SAME create_ticket() path as the web form and the JSON
import, so routing, the audit trail and the reports treat them like any other ticket.
The gold labels in the dataset are NOT written onto the tickets: the app shows what it
actually predicts.

Idempotent: a sample already loaded (same customer email) is skipped, so running this
twice does not create duplicates.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import engine, init_db
from app.enums import Channel
from app.models import Ticket
from app.schemas.ticket import TicketIn
from app.services.tickets import create_ticket

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SAMPLE_NAME = "Sample customer"


def sample_email(row_id: str) -> str:
    # example.com is a reserved domain, so these never reach a real customer.
    return f"sample-{row_id.lower()}@example.com"


def load_rows(dev_only: bool) -> list[dict]:
    files = [DATA / "tickets_dev.jsonl"]
    if not dev_only:
        files.append(DATA / "tickets_eval.jsonl")
    rows: list[dict] = []
    for path in files:
        if not path.exists():
            raise FileNotFoundError(f"missing dataset file: {path}")
        with path.open(encoding="utf-8") as fh:
            rows.extend(json.loads(line) for line in fh if line.strip())
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dev-only", action="store_true", help="load only the 499 dev tickets")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    init_db()
    rows = load_rows(args.dev_only)
    created = skipped = 0
    failures: list[str] = []
    with Session(engine) as db:
        for r in rows:
            email = sample_email(r["id"])
            if db.scalar(select(Ticket.id).where(Ticket.customer_email == email).limit(1)) is not None:
                skipped += 1
                continue
            try:
                data = TicketIn(customer_name=SAMPLE_NAME, customer_email=email,
                                subject=(r["subject"] or "(no subject)")[:200],
                                message=r["message"])
                create_ticket(db, data, source=Channel.IMPORT.value)
                created += 1
            except Exception as exc:  # keep going; report the row at the end
                failures.append(f"{r['id']}: {type(exc).__name__}: {str(exc)[:120]}")

    print(f"Sample tickets: {len(rows)} in the dataset")
    print(f"  created: {created}")
    print(f"  already loaded (skipped): {skipped}")
    print(f"  failed: {len(failures)}")
    for line in failures[:10]:
        print("   ", line)
    if failures:
        print("Send this output to the author to fix the failing rows.")
        return 1
    print("RESULT: PASS - all sample tickets are in the database")
    return 0


if __name__ == "__main__":
    sys.exit(main())
