"""JSON API. POST /api/tickets/import behaves like an inbound email: same
validation, classification and routing as the public form."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.enums import Channel
from app.schemas.ticket import TicketIn
from app.services.tickets import create_ticket

router = APIRouter(prefix="/api")


@router.post("/tickets/import", status_code=201)
def import_ticket(payload: TicketIn, db: Session = Depends(get_db)) -> dict:
    ticket, a = create_ticket(db, payload, source=Channel.IMPORT.value)
    return {
        "ticket_number": ticket.ticket_number,
        "status": ticket.status,
        "language": ticket.language, "script": ticket.script,
        "language_confidence": round(ticket.language_confidence, 3),
        "category": ticket.category, "urgency": ticket.urgency,
        "confidence": round(ticket.classification_confidence, 3),
        "queue": a.routing.queue_slug, "routing_reason": a.routing.reason,
        "triaged": a.routing.triaged, "safety_override": a.routing.safety_override,
    }
