"""Shared page rendering: one Jinja environment and the sidebar data every page needs."""
from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import session_user
from app.models import Queue
from app.services.tickets import queue_counts

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def _fmt_dt(value) -> str:
    return value.strftime("%d %b %Y, %H:%M UTC") if value else ""


templates.env.filters["dt"] = _fmt_dt
templates.env.filters["pct"] = lambda v: f"{float(v) * 100:.0f}%"


def render(request: Request, db: Session, name: str, status_code: int = 200, **context):
    user = session_user(request, db)
    context["user"] = user
    context["nav_queues"] = []
    if user is not None:  # queue names and counts are staff-only information
        counts = queue_counts(db)
        context["nav_queues"] = [{"slug": q.slug, "name": q.display_name, "open": counts.get(q.id, 0)}
                                 for q in db.scalars(select(Queue).order_by(Queue.id))]
    return templates.TemplateResponse(request, name, context, status_code=status_code)
