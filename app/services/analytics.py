"""Numbers for the dashboard and reports pages. Everything here is computed from
the live database; nothing is hard-coded or estimated. Where a number cannot be
computed yet (for example an average over zero tickets) the value is None and
the page shows a dash, never a made-up zero.

Routing accuracy is based on agent corrections, which has a known bias: a ticket
nobody looked at counts as "not corrected". So we show it two ways, over ALL
tickets and over only the tickets an agent has TOUCHED (any note, reply, status
change, reroute or assignment). The second number is the fairer one."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.enums import Category, CorrectionField, Language, Status, Urgency
from app.models import AgentCorrection, Message, Queue, Ticket, TicketEvent, User
from app.services.sla import as_utc, format_duration

DONE = [Status.RESOLVED.value, Status.CLOSED.value]


@dataclass(frozen=True)
class Row:
    label: str
    count: int
    pct: float          # share of the total, 0-100


def _rows(counts: dict[str, int], order: list[str]) -> list[Row]:
    total = sum(counts.values())
    keys = order + sorted(k for k in counts if k not in order)   # unexpected values still show up
    return [Row(k, counts.get(k, 0), (100 * counts.get(k, 0) / total) if total else 0.0) for k in keys]


def _count_by(db: Session, column) -> dict[str, int]:
    return dict(db.execute(select(column, func.count()).group_by(column)).all())


def overview(db: Session) -> dict:
    total = db.scalar(select(func.count(Ticket.id))) or 0
    open_q = Ticket.status.notin_(DONE)
    triage_id = db.scalar(select(Queue.id).where(Queue.slug == "triage"))
    return {
        "total": total,
        "open": db.scalar(select(func.count(Ticket.id)).where(open_q)) or 0,
        "urgent_open": db.scalar(select(func.count(Ticket.id)).where(open_q, Ticket.urgency == "urgent")) or 0,
        "resolved": db.scalar(select(func.count(Ticket.id)).where(Ticket.status.in_(DONE))) or 0,
        "triage_waiting": (db.scalar(select(func.count(Ticket.id)).where(open_q, Ticket.queue_id == triage_id)) or 0)
        if triage_id else 0,
    }


def volumes(db: Session) -> dict[str, list[Row]]:
    queue_counts = dict(db.execute(
        select(Queue.display_name, func.count(Ticket.id)).select_from(Queue)
        .outerjoin(Ticket, Ticket.queue_id == Queue.id).group_by(Queue.id).order_by(Queue.id)).all())
    return {
        "language": _rows(_count_by(db, Ticket.language), [m.value for m in Language]),
        "category": _rows(_count_by(db, Ticket.category), [m.value for m in Category]),
        "urgency": _rows(_count_by(db, Ticket.urgency), [m.value for m in Urgency]),
        "queue": _rows(queue_counts, list(queue_counts)),
    }


def _mean_delta(deltas: list[timedelta]) -> timedelta | None:
    return sum(deltas, timedelta(0)) / len(deltas) if deltas else None


def response_times(db: Session) -> dict:
    """Average time to first agent reply, and to resolution. Tickets that have
    no reply / are not resolved yet are left out of the average, and counted."""
    first, resolve, waiting = [], [], 0
    for created, responded, resolved, status in db.execute(
            select(Ticket.created_at, Ticket.first_response_at, Ticket.resolved_at, Ticket.status)):
        if responded is not None:
            first.append(max(as_utc(responded) - as_utc(created), timedelta(0)))
        elif status not in DONE:
            waiting += 1
        if resolved is not None:
            resolve.append(max(as_utc(resolved) - as_utc(created), timedelta(0)))
    avg_first, avg_resolve = _mean_delta(first), _mean_delta(resolve)
    return {"replied": len(first), "awaiting_reply": waiting,
            "avg_first_response": format_duration(avg_first) if avg_first is not None else None,
            "avg_first_response_seconds": avg_first.total_seconds() if avg_first is not None else None,
            "avg_resolution": format_duration(avg_resolve) if avg_resolve is not None else None,
            "resolved_count": len(resolve)}


def _distinct_tickets(db: Session, *conds) -> int:
    return db.scalar(select(func.count(func.distinct(AgentCorrection.ticket_id))).where(*conds)) or 0


def _touched_ticket_count(db: Session) -> int:
    ids = select(TicketEvent.ticket_id).where(TicketEvent.actor_id.is_not(None)).union(
        select(Message.ticket_id).where(Message.author_id.is_not(None)))
    return db.scalar(select(func.count()).select_from(ids.subquery())) or 0


def _accuracy(corrected: int, denominator: int) -> float | None:
    return None if denominator == 0 else 100 * (1 - corrected / denominator)


def corrections(db: Session) -> dict:
    total_tickets = db.scalar(select(func.count(Ticket.id))) or 0
    touched = _touched_ticket_count(db)
    fields = {}
    for f in CorrectionField:
        n = _distinct_tickets(db, AgentCorrection.field == f.value)
        fields[f.value] = {"tickets": n,
                           "accuracy_all": _accuracy(n, total_tickets),
                           "accuracy_touched": _accuracy(n, touched)}
    pairs = db.execute(
        select(AgentCorrection.field, AgentCorrection.predicted_value, AgentCorrection.corrected_value,
               func.count().label("n")).group_by(AgentCorrection.field, AgentCorrection.predicted_value,
                                                 AgentCorrection.corrected_value)
        .order_by(func.count().desc(), AgentCorrection.field).limit(10)).all()
    recent = db.execute(
        select(Ticket.ticket_number, AgentCorrection.field, AgentCorrection.predicted_value,
               AgentCorrection.corrected_value, User.full_name, AgentCorrection.created_at)
        .join(Ticket, Ticket.id == AgentCorrection.ticket_id)
        .outerjoin(User, User.id == AgentCorrection.agent_id)
        .order_by(AgentCorrection.id.desc()).limit(10)).all()
    return {
        "total_corrections": db.scalar(select(func.count(AgentCorrection.id))) or 0,
        "tickets_corrected": _distinct_tickets(db),
        "total_tickets": total_tickets, "tickets_touched": touched,
        "fields": fields,
        "pairs": [dict(field=f, predicted=p, corrected=c, count=n) for f, p, c, n in pairs],
        "recent": [dict(number=n, field=f, predicted=p, corrected=c, agent=a or "unknown", at=t)
                   for n, f, p, c, a, t in recent],
    }


def urgent_open_tickets(db: Session, limit: int = 8) -> list[Ticket]:
    return list(db.scalars(select(Ticket).where(Ticket.status.notin_(DONE), Ticket.urgency == "urgent")
                           .order_by(Ticket.created_at).limit(limit)))
