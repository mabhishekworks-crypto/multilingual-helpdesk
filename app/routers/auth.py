"""Staff login / logout."""
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import session_user
from app.services.auth import authenticate
from app.services.rate_limit import LOGIN_FAILURE_LIMITER, client_key
from app.web import render

router = APIRouter()
DEFAULT_AFTER_LOGIN = "/queues"


def safe_next(target: str) -> str:
    """Only allow same-site paths ("/queues/billing"), never "//evil.com" or "https://..."."""
    parsed = urlparse(target or "")
    if target.startswith("/") and not target.startswith("//") and not parsed.netloc and "\\" not in target:
        return target
    return DEFAULT_AFTER_LOGIN


@router.get("/login")
def login_form(request: Request, db: Session = Depends(get_db), next: str = DEFAULT_AFTER_LOGIN):
    if session_user(request, db):
        return RedirectResponse(safe_next(next), status_code=303)
    return render(request, db, "login.html", active="login", next=safe_next(next), email="", error="")


@router.post("/login")
def login(request: Request, db: Session = Depends(get_db), email: str = Form(""),
          password: str = Form(""), next: str = Form(DEFAULT_AFTER_LOGIN)):
    key = client_key(request)
    wait = LOGIN_FAILURE_LIMITER.retry_after(key)
    if wait > 0:
        return render(request, db, "login.html", status_code=429, active="login",
                      next=safe_next(next), email=email,
                      error="Too many failed sign-in attempts. Please wait a minute and try again.")
    user = authenticate(db, email, password)
    if user is None:
        LOGIN_FAILURE_LIMITER.hit(key)   # only failures count; a correct sign-in is never blocked
        # One generic message: do not reveal whether the email exists.
        return render(request, db, "login.html", status_code=401, active="login",
                      next=safe_next(next), email=email, error="Incorrect email or password.")
    request.session.clear()          # fresh session on login (prevents session fixation)
    request.session["uid"] = user.id
    return RedirectResponse(safe_next(next), status_code=303)


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)
