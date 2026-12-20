"""Agent-facing ticket pages and actions. Staff only.

Every action is a POST that redirects back to the ticket (Post/Redirect/Get),
so refreshing the page never repeats an action. Success and error messages
travel in the session as a one-time "flash"."""
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.database import get_db
from app.deps import require_user
from app.enums import Category, Status, Urgency
from app.models import Message, Queue, Ticket, TicketEvent, User
from app.services import reply_generation, ticket_actions as actions
from app.services.sla import format_duration, ticket_sla
from app.web import render

router = APIRouter(dependencies=[Depends(require_user)])

KIND_LABELS = {"customer": "Customer", "agent_reply": "Agent reply", "internal_note": "Internal note"}


def load_ticket(db: Session, ticket_number: str) -> Ticket | None:
    return db.scalar(
        select(Ticket)
        .options(joinedload(Ticket.queue), joinedload(Ticket.assigned_to),
                 selectinload(Ticket.messages).joinedload(Message.author),
                 selectinload(Ticket.events).joinedload(TicketEvent.actor))
        .where(Ticket.ticket_number == ticket_number))


def _not_found(request: Request, db: Session):
    return render(request, db, "not_found.html", status_code=404, active="", what="That ticket")


def _detail_page(request: Request, db: Session, ticket: Ticket, draft=None, status_code: int = 200):
    sla = ticket_sla(db, ticket)
    return render(request, db, "ticket.html", status_code=status_code, active=ticket.queue.slug,
                  ticket=ticket, sla=sla, sla_age=format_duration(sla.age), kind_labels=KIND_LABELS,
                  flash=request.session.pop("flash", None), draft=draft,
                  all_queues=list(db.scalars(select(Queue).order_by(Queue.id))),
                  staff=list(db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.full_name))),
                  statuses=[s.value for s in Status], categories=[c.value for c in Category],
                  urgencies=[u.value for u in Urgency])


@router.get("/tickets/{ticket_number}")
def ticket_detail(ticket_number: str, request: Request, db: Session = Depends(get_db)):
    ticket = load_ticket(db, ticket_number)
    if ticket is None:
        return _not_found(request, db)
    return _detail_page(request, db, ticket)


@router.post("/tickets/{ticket_number}/draft")
def post_draft(ticket_number: str, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_user)):
    """Generate a suggested reply and show it in the editor. Saves NOTHING: the
    draft exists only in this response until the agent presses Send."""
    ticket = load_ticket(db, ticket_number)
    if ticket is None:
        return _not_found(request, db)
    draft = reply_generation.generate_draft(ticket, user.full_name)
    return _detail_page(request, db, ticket, draft=draft)


@router.post("/tickets/{ticket_number}/reply")
def post_reply(ticket_number: str, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_user), body: str = Form(""), draft_source: str = Form("")):
    return _run(request, db, user, ticket_number, "Reply saved to the conversation.",
                actions.send_reply, body, bool(draft_source.strip()))


def _run(request: Request, db: Session, user: User, ticket_number: str, ok_message: str, action, *args):
    """Run one action; flash its outcome; always redirect back to the ticket."""
    ticket = load_ticket(db, ticket_number)
    if ticket is None:
        return _not_found(request, db)
    try:
        action(db, ticket, user, *args)
        request.session["flash"] = {"kind": "ok", "text": ok_message}
    except actions.ActionError as exc:
        request.session["flash"] = {"kind": "bad", "text": str(exc)}
    return RedirectResponse(f"/tickets/{ticket_number}", status_code=303)


@router.post("/tickets/{ticket_number}/note")
def post_note(ticket_number: str, request: Request, db: Session = Depends(get_db),
              user: User = Depends(require_user), body: str = Form("")):
    return _run(request, db, user, ticket_number, "Internal note added.", actions.add_note, body)


@router.post("/tickets/{ticket_number}/status")
def post_status(ticket_number: str, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_user), status: str = Form(""), reason: str = Form("")):
    return _run(request, db, user, ticket_number, "Status updated.", actions.change_status, status, reason)


@router.post("/tickets/{ticket_number}/reroute")
def post_reroute(ticket_number: str, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_user), queue: str = Form(""), reason: str = Form("")):
    return _run(request, db, user, ticket_number, "Ticket rerouted. The change is in the history below.",
                actions.reroute, queue, reason)


@router.post("/tickets/{ticket_number}/category")
def post_category(ticket_number: str, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_user), category: str = Form(""), reason: str = Form("")):
    return _run(request, db, user, ticket_number, "Category corrected.", actions.change_category, category, reason)


@router.post("/tickets/{ticket_number}/urgency")
def post_urgency(ticket_number: str, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_user), urgency: str = Form(""), reason: str = Form("")):
    return _run(request, db, user, ticket_number, "Urgency corrected. The SLA target now follows the new urgency.",
                actions.change_urgency, urgency, reason)


@router.post("/tickets/{ticket_number}/assign")
def post_assign(ticket_number: str, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_user), assignee: str = Form("")):
    return _run(request, db, user, ticket_number, "Assignment updated.", actions.assign, assignee)
