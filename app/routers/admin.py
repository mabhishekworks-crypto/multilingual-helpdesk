"""Admin-only pages: staff list and routing-rule management."""
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.deps import require_admin
from app.enums import Category, Language, Urgency
from app.models import Queue, RoutingRule, User
from app.services import rule_admin
from app.services.app_settings import get_float
from app.services.classification import TRIAGE_THRESHOLD
from app.services.pipeline import analyse_ticket
from app.services.routing import THRESHOLD_KEY
from app.web import render

router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])


@router.get("/users")
def users(request: Request, db: Session = Depends(get_db)):
    rows = list(db.scalars(select(User).order_by(User.id)))
    return render(request, db, "users.html", active="users", users=rows)


# ------------------------------------------------------------ routing rules
def _rules_page(request: Request, db: Session, preview=None, form=None, status_code: int = 200):
    rules = list(db.scalars(select(RoutingRule).options(joinedload(RoutingRule.target_queue))
                            .order_by(RoutingRule.priority, RoutingRule.id)))
    return render(request, db, "rules.html", status_code=status_code, active="rules", rules=rules,
                  queues=list(db.scalars(select(Queue).order_by(Queue.id))),
                  categories=[c.value for c in Category], urgencies=[u.value for u in Urgency],
                  languages=[l.value for l in Language], preview=preview, form=form or {},
                  threshold=get_float(db, THRESHOLD_KEY, TRIAGE_THRESHOLD),
                  flash=request.session.pop("flash", None))


def _form_values(name, priority, category, urgency, language, keyword, queue, enabled):
    return dict(name=name, priority=priority, category=category, urgency=urgency, language=language,
                keyword=keyword, queue=queue, enabled=enabled == "on")


@router.get("/rules")
def rules(request: Request, db: Session = Depends(get_db)):
    return _rules_page(request, db)


@router.post("/rules/preview")
def preview_rule_effect(request: Request, db: Session = Depends(get_db),
                        subject: str = Form(""), message: str = Form("")):
    """Show where a message WOULD go under the current rules. Saves nothing."""
    subject, message = subject.strip()[:200], message.strip()[:5000]
    if not (subject or message):
        request.session["flash"] = {"kind": "bad", "text": "Type a subject or a message to test."}
        return RedirectResponse("/admin/rules", status_code=303)
    a = analyse_ticket(db, subject, message)
    return _rules_page(request, db, preview={"subject": subject, "message": message, "analysis": a})


@router.post("/rules/new")
def create_rule(request: Request, db: Session = Depends(get_db), name: str = Form(""),
                priority: str = Form(""), category: str = Form(""), urgency: str = Form(""),
                language: str = Form(""), keyword: str = Form(""), queue: str = Form(""),
                enabled: str = Form("")):
    try:
        rule = rule_admin.save_rule(db, None, **_form_values(name, priority, category, urgency, language,
                                                             keyword, queue, enabled))
        request.session["flash"] = {"kind": "ok", "text": f"Rule '{rule.name}' created. It applies to the next ticket."}
    except rule_admin.RuleError as exc:
        request.session["flash"] = {"kind": "bad", "text": f"Rule not created: {exc}"}
    return RedirectResponse("/admin/rules", status_code=303)


@router.post("/rules/{rule_id}")
def update_rule(rule_id: int, request: Request, db: Session = Depends(get_db), name: str = Form(""),
                priority: str = Form(""), category: str = Form(""), urgency: str = Form(""),
                language: str = Form(""), keyword: str = Form(""), queue: str = Form(""),
                enabled: str = Form("")):
    rule = db.get(RoutingRule, rule_id)
    if rule is None:
        return render(request, db, "not_found.html", status_code=404, active="", what="That rule")
    try:
        rule_admin.save_rule(db, rule, **_form_values(name, priority, category, urgency, language,
                                                      keyword, queue, enabled))
        request.session["flash"] = {"kind": "ok", "text": f"Rule '{rule.name}' saved. It applies to the next ticket."}
    except rule_admin.RuleError as exc:
        db.rollback()
        request.session["flash"] = {"kind": "bad", "text": f"Rule not saved: {exc}"}
    return RedirectResponse("/admin/rules", status_code=303)


@router.post("/rules/{rule_id}/toggle")
def toggle_rule(rule_id: int, request: Request, db: Session = Depends(get_db)):
    rule = db.get(RoutingRule, rule_id)
    if rule is None:
        return render(request, db, "not_found.html", status_code=404, active="", what="That rule")
    rule_admin.set_enabled(db, rule, not rule.enabled)
    state = "enabled" if rule.enabled else "disabled"
    request.session["flash"] = {"kind": "ok", "text": f"Rule '{rule.name}' {state}."}
    return RedirectResponse("/admin/rules", status_code=303)
