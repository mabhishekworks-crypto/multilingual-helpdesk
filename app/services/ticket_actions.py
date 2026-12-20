"""Agent actions on a ticket: notes, status, reroute, category/urgency
corrections and assignment.

Rules every action follows
  * It validates its input and raises ActionError (a plain message the page can
    show) instead of saving anything half-done.
  * It writes the change AND its audit event(s) in ONE commit, so history can
    never disagree with the ticket.
  * Overriding a system prediction (queue / category / urgency) also writes an
    AgentCorrection row. The reports page counts those to compute routing accuracy.
  * Changing a value to the value it already has is rejected (no empty history rows).
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import Category, CorrectionField, MessageKind, Status, Urgency
from app.models import AgentCorrection, Message, Queue, Ticket, TicketEvent, User
from app.timeutils import utcnow

MAX_NOTE_LEN = 5000
MAX_REASON_LEN = 500
STOPPED_STATUSES = {Status.RESOLVED.value, Status.CLOSED.value}


class ActionError(ValueError):
    """A user-correctable problem. str(error) is safe to show to the agent."""


def _clean(text: str, limit: int, what: str, required: bool = True) -> str:
    text = (text or "").replace("\x00", "").strip()
    if required and not text:
        raise ActionError(f"{what} is required.")
    if len(text) > limit:
        raise ActionError(f"{what} is too long (maximum {limit} characters).")
    return text


def _event(db: Session, ticket: Ticket, actor: User, event_type: str, field: str,
           old: str | None, new: str | None, reason: str = "") -> None:
    db.add(TicketEvent(ticket_id=ticket.id, event_type=event_type, field=field,
                       old_value=old, new_value=new, reason=reason or None,
                       actor_id=actor.id, created_at=utcnow()))


def _original_prediction(db: Session, ticket: Ticket, field: str, current: str) -> str:
    """What the SYSTEM predicted. If an agent already corrected this field once,
    the earliest correction remembers the system's value; a second correction must
    not make the system look like it predicted the agent's first fix."""
    first = db.scalar(select(AgentCorrection).where(
        AgentCorrection.ticket_id == ticket.id, AgentCorrection.field == field)
        .order_by(AgentCorrection.id).limit(1))
    return first.predicted_value if first else current


def _record_correction(db: Session, ticket: Ticket, actor: User, field: str,
                       old: str, new: str) -> None:
    db.add(AgentCorrection(ticket_id=ticket.id, field=field,
                           predicted_value=_original_prediction(db, ticket, field, old),
                           corrected_value=new, agent_id=actor.id, created_at=utcnow()))


def _commit(db: Session, ticket: Ticket) -> None:
    ticket.updated_at = utcnow()
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise


# ---------------------------------------------------------------- notes
def add_note(db: Session, ticket: Ticket, actor: User, body: str) -> Message:
    """Internal note: stored in the thread, never shown to the customer."""
    body = _clean(body, MAX_NOTE_LEN, "The note")
    msg = Message(ticket_id=ticket.id, kind=MessageKind.INTERNAL_NOTE.value,
                  author_id=actor.id, body=body, created_at=utcnow())
    db.add(msg)
    _commit(db, ticket)
    return msg


# --------------------------------------------------------------- replies
def send_reply(db: Session, ticket: Ticket, actor: User, body: str, from_draft: bool = False) -> Message:
    """Save an agent's reply in the thread. The agent has already reviewed and
    possibly edited the text; this function never writes anything the agent did
    not submit. "Sent" means recorded in the conversation: this project has no
    outbound email server. The first reply sets first_response_at (used for the
    average-response-time report) and is never overwritten."""
    if ticket.status == Status.CLOSED.value:
        raise ActionError("This ticket is closed. Reopen it before replying.")
    body = _clean(body, MAX_NOTE_LEN, "The reply")
    now = utcnow()
    msg = Message(ticket_id=ticket.id, kind=MessageKind.AGENT_REPLY.value, author_id=actor.id,
                  body=body, ai_drafted=from_draft, created_at=now)
    db.add(msg)
    if ticket.first_response_at is None:
        ticket.first_response_at = now
    db.add(TicketEvent(ticket_id=ticket.id, event_type="reply_sent", field=None, old_value=None,
                       new_value=None, reason="Started from a suggested draft" if from_draft else None,
                       actor_id=actor.id, created_at=now))
    _commit(db, ticket)
    return msg


# --------------------------------------------------------------- status
def change_status(db: Session, ticket: Ticket, actor: User, new_status: str, reason: str = "") -> None:
    if new_status not in {s.value for s in Status}:
        raise ActionError("Choose a valid status.")
    if new_status == ticket.status:
        raise ActionError(f"The ticket is already {new_status.replace('_', ' ')}.")
    reason = _clean(reason, MAX_REASON_LEN, "The reason", required=False)
    old = ticket.status
    ticket.status = new_status
    # The SLA clock stops when a ticket is resolved/closed and restarts if it is reopened.
    if new_status in STOPPED_STATUSES:
        if ticket.resolved_at is None:
            ticket.resolved_at = utcnow()
    else:
        ticket.resolved_at = None
    _event(db, ticket, actor, "status_changed", "status", old, new_status, reason)
    _commit(db, ticket)


# -------------------------------------------------------------- reroute
def reroute(db: Session, ticket: Ticket, actor: User, queue_slug: str, reason: str) -> None:
    """Move a ticket to another queue. A reason is mandatory: it is the only way
    to learn WHY the routing engine was wrong."""
    target = db.scalar(select(Queue).where(Queue.slug == (queue_slug or "").strip()))
    if target is None:
        raise ActionError("Choose a valid queue.")
    if target.id == ticket.queue_id:
        raise ActionError(f"The ticket is already in the {target.display_name} queue.")
    reason = _clean(reason, MAX_REASON_LEN, "A reason for the reroute")
    old_slug = ticket.queue.slug
    ticket.queue_id = target.id
    ticket.queue = target
    _event(db, ticket, actor, "rerouted", CorrectionField.QUEUE.value, old_slug, target.slug, reason)
    _record_correction(db, ticket, actor, CorrectionField.QUEUE.value, old_slug, target.slug)
    _commit(db, ticket)


# ------------------------------------------------- category / urgency
def _correct_field(db: Session, ticket: Ticket, actor: User, field: CorrectionField,
                   allowed: set[str], new: str, reason: str, event_type: str) -> None:
    if new not in allowed:
        raise ActionError(f"Choose a valid {field.value}.")
    old = getattr(ticket, field.value)
    if new == old:
        raise ActionError(f"The {field.value} is already {new}.")
    reason = _clean(reason, MAX_REASON_LEN, "The reason", required=False)
    setattr(ticket, field.value, new)
    _event(db, ticket, actor, event_type, field.value, old, new, reason)
    _record_correction(db, ticket, actor, field.value, old, new)
    _commit(db, ticket)


def change_category(db: Session, ticket: Ticket, actor: User, new: str, reason: str = "") -> None:
    """Fixes the label only. It does not move the ticket: rerouting is a separate,
    deliberate action, so each correction is measured on its own."""
    _correct_field(db, ticket, actor, CorrectionField.CATEGORY, {c.value for c in Category},
                   new, reason, "category_changed")


def change_urgency(db: Session, ticket: Ticket, actor: User, new: str, reason: str = "") -> None:
    """Also changes the SLA target, because targets depend on urgency."""
    _correct_field(db, ticket, actor, CorrectionField.URGENCY, {u.value for u in Urgency},
                   new, reason, "urgency_changed")


# ------------------------------------------------------------ assignment
def assign(db: Session, ticket: Ticket, actor: User, user_id: str | int | None) -> None:
    """Assign to an active staff member, or unassign with an empty value."""
    new_user: User | None = None
    if user_id not in (None, ""):
        try:
            new_user = db.get(User, int(user_id))
        except (TypeError, ValueError):
            new_user = None
        if new_user is None or not new_user.is_active:
            raise ActionError("Choose an active staff member.")
    old_id = ticket.assigned_to_id
    new_id = new_user.id if new_user else None
    if old_id == new_id:
        raise ActionError("That assignment is already set.")
    old_name = ticket.assigned_to.full_name if ticket.assigned_to else None
    ticket.assigned_to_id = new_id
    ticket.assigned_to = new_user
    _event(db, ticket, actor, "assigned", "assignee", old_name, new_user.full_name if new_user else None)
    _commit(db, ticket)
