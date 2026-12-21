"""Customer-facing pages: the ticket form, form submission, confirmation."""
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.ticket import TicketIn, friendly_errors
from app.services.rate_limit import SUBMIT_LIMITER, client_key
from app.services.tickets import create_ticket, get_ticket_by_number
from app.web import render

router = APIRouter()

# Clickable examples on the form. `expect_queue` is only set where the answer is
# unambiguous (critical security); tests check those, not the others.
EXAMPLES = [
    {"label": "English: hacked account", "expect_queue": "security",
     "subject": "My account was hacked",
     "message": "Someone logged into my account from another country and changed my password. I cannot get in any more."},
    {"label": "Hinglish: hacked account", "expect_queue": "security",
     "subject": "Account hack ho gaya",
     "message": "Mera account hack ho gaya hai, kisi ne password badal diya. Please jaldi help karo."},
    {"label": "Hindi: login problem", "expect_queue": None,
     "subject": "अकाउंट लॉगिन नहीं हो रहा",
     "message": "मेरा अकाउंट लॉगिन नहीं हो रहा है।"},
    {"label": "Bangla: hacked account", "expect_queue": "security",
     "subject": "আমার অ্যাকাউন্ট হ্যাক হয়ে গেছে",
     "message": "কেউ আমার অ্যাকাউন্টে ঢুকে পাসওয়ার্ড বদলে দিয়েছে। আমি আর লগইন করতে পারছি না।"},
    {"label": "Banglish: payment", "expect_queue": None,
     "subject": "Payment e problem",
     "message": "Amar card theke taka kete niyeche kintu order hoy nai. Refund chai."},
    {"label": "English: double charge", "expect_queue": None,
     "subject": "Charged twice for my subscription",
     "message": "I was charged twice this month for the same plan. Please refund the extra payment."},
]


@router.get("/")
def submit_form(request: Request, db: Session = Depends(get_db)):
    return render(request, db, "submit.html", active="submit", examples=EXAMPLES, errors={}, values={})


@router.post("/submit")
def submit_ticket(request: Request, db: Session = Depends(get_db),
                  customer_name: str = Form(""), customer_email: str = Form(""),
                  subject: str = Form(""), message: str = Form("")):
    wait = SUBMIT_LIMITER.check(client_key(request))
    if wait > 0:
        return PlainTextResponse("Too many submissions from this address. Please wait a minute and try again.",
                                 status_code=429, headers={"Retry-After": str(int(wait) + 1)})
    values = {"customer_name": customer_name, "customer_email": customer_email,
              "subject": subject, "message": message}
    try:
        data = TicketIn(**values)
    except ValidationError as exc:
        return render(request, db, "submit.html", status_code=422, active="submit",
                      examples=EXAMPLES, errors=friendly_errors(exc), values=values)
    ticket, _ = create_ticket(db, data)
    # Post/Redirect/Get: refreshing the confirmation page never submits twice.
    return RedirectResponse(f"/confirmation/{ticket.ticket_number}", status_code=303)


@router.get("/confirmation/{ticket_number}")
def confirmation(ticket_number: str, request: Request, db: Session = Depends(get_db)):
    ticket = get_ticket_by_number(db, ticket_number)
    if ticket is None:
        return render(request, db, "not_found.html", status_code=404, active="",
                      what="That ticket number")
    return render(request, db, "confirmation.html", active="submit", ticket=ticket)
