"""Dashboard (all staff) and reports (admins only)."""
from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import require_admin, require_user
from app.services import analytics, language_accuracy
from app.web import render

router = APIRouter()


@router.get("/dashboard", dependencies=[Depends(require_user)])
def dashboard(request: Request, db: Session = Depends(get_db)):
    return render(request, db, "dashboard.html", active="dashboard", stats=analytics.overview(db),
                  urgent=analytics.urgent_open_tickets(db))


@router.get("/reports", dependencies=[Depends(require_admin)])
def reports(request: Request, db: Session = Depends(get_db)):
    return render(request, db, "reports.html", active="reports", stats=analytics.overview(db),
                  volumes=analytics.volumes(db), times=analytics.response_times(db),
                  corr=analytics.corrections(db), lang_table=language_accuracy.language_table())
