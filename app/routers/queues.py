"""Queue pages. Staff only: every route requires a signed-in user."""
from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import require_user
from app.models import Queue
from app.services.tickets import list_queue_tickets, queue_counts
from app.web import render

router = APIRouter(dependencies=[Depends(require_user)])


@router.get("/queues")
def queues_overview(request: Request, db: Session = Depends(get_db)):
    counts = queue_counts(db)
    queues = [{"slug": q.slug, "name": q.display_name, "open": counts.get(q.id, 0)}
              for q in db.scalars(select(Queue).order_by(Queue.id))]
    return render(request, db, "queues.html", active="queues", queues=queues)


@router.get("/queues/{slug}")
def queue_detail(slug: str, request: Request, db: Session = Depends(get_db)):
    queue = db.scalar(select(Queue).where(Queue.slug == slug))
    if queue is None:
        return render(request, db, "not_found.html", status_code=404, active="", what="That queue")
    return render(request, db, "queue.html", active=slug, queue=queue,
                  tickets=list_queue_tickets(db, queue))
