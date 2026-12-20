"""Ticket service: analyse, then save the ticket, its first message and the
"created" audit event in ONE transaction. Both the web form and the JSON import
call create_ticket(), so they share one pipeline."""
from __future__ import annotations

from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.enums import Channel, MessageKind, Status
from app.models import Message, Queue, Ticket, TicketEvent
from app.schemas.ticket import TicketIn
from app.services.pipeline import Analysis, analyse_ticket
from app.timeutils import utcnow


def format_ticket_number(year: int, ticket_id: int) -> str:
    """HD-2026-000123. Derived from the primary key, so it is unique by construction."""
    return f"HD-{year}-{ticket_id:06d}"


def create_ticket(db: Session, data: TicketIn, source: str = Channel.WEB.value) -> tuple[Ticket, Analysis]:
    analysis = analyse_ticket(db, data.subject, data.message)
    lang, cls, route = analysis.language, analysis.classification, analysis.routing
    now = utcnow()
    explanation = getattr(cls, "explanation", "") or ""
    try:
        ticket = Ticket(
            ticket_number=f"TMP-{uuid4().hex[:12]}",  # placeholder (16 chars), replaced once the id exists
            customer_name=data.customer_name, customer_email=data.customer_email,
            subject=data.subject, source=source,
            language=str(lang.language), script=str(lang.script),
            language_confidence=float(lang.confidence),
            category=str(cls.category), urgency=str(cls.urgency),
            classification_confidence=float(cls.confidence),
            explanation=f"{explanation}\nRouting: {route.reason}".strip(),
            status=Status.OPEN.value, queue_id=route.queue_id,
            created_at=now, updated_at=now,
        )
        db.add(ticket)
        db.flush()  # assigns ticket.id
        ticket.ticket_number = format_ticket_number(now.year, ticket.id)
        db.add(Message(ticket_id=ticket.id, kind=MessageKind.CUSTOMER.value,
                       body=data.message, created_at=now))
        db.add(TicketEvent(ticket_id=ticket.id, event_type="created", field="queue",
                           old_value=None, new_value=route.queue_slug,
                           reason=route.reason, actor_id=None, created_at=now))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return ticket, analysis


def get_ticket_by_number(db: Session, number: str) -> Ticket | None:
    return db.scalar(select(Ticket).options(joinedload(Ticket.queue))
                     .where(Ticket.ticket_number == number))


def queue_counts(db: Session) -> dict[int, int]:
    """Open (not resolved/closed) tickets per queue id."""
    rows = db.execute(select(Ticket.queue_id, func.count()).where(
        Ticket.status.notin_([Status.RESOLVED.value, Status.CLOSED.value]))
        .group_by(Ticket.queue_id)).all()
    return dict(rows)


def list_queue_tickets(db: Session, queue: Queue, limit: int = 200) -> list[Ticket]:
    return list(db.scalars(select(Ticket).where(Ticket.queue_id == queue.id)
                           .order_by(Ticket.created_at.desc(), Ticket.id.desc()).limit(limit)))
