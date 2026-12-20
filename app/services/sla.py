"""SLA timers. The SLA here is a RESOLUTION target: the clock starts when the
ticket is created and stops when it is resolved/closed. Target hours depend on
urgency and are read from application_settings (admin-editable), falling back
to the defaults in config.

compute_sla() is a pure function of its inputs (no database, no clock), which
is what makes it easy to test."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.config import get_settings
from app.enums import Status
from app.models import Ticket
from app.services.app_settings import get_float
from app.timeutils import utcnow

STOPPED = {Status.RESOLVED.value, Status.CLOSED.value}
WARNING_FRACTION = 0.25  # "due soon" when 25% or less of the target time remains


def as_utc(dt: datetime | None) -> datetime | None:
    """SQLite hands back naive datetimes even for timezone-aware columns; they were
    stored as UTC, so label them as UTC. Aware values are converted to UTC."""
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def format_duration(delta: timedelta) -> str:
    """'45m', '2h 05m', '1d 3h'. Sign is ignored; the caller adds words like 'overdue'."""
    minutes = int(abs(delta.total_seconds())) // 60
    if minutes < 1:
        return "under 1m"
    days, rest = divmod(minutes, 1440)
    hours, mins = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {mins:02d}m"
    return f"{mins}m"


@dataclass(frozen=True)
class SlaStatus:
    target_hours: float
    due_at: datetime
    age: timedelta            # time since creation (or until resolution, once stopped)
    remaining: timedelta      # negative when overdue; 0 once stopped
    state: str                # ok | warning | overdue | met | breached
    label: str                # ready to show: "2h 05m left", "Overdue by 45m", ...
    stopped: bool

    @property
    def overdue(self) -> bool:
        return self.state in ("overdue", "breached")


def compute_sla(*, created_at: datetime, urgency: str, status: str, target_hours: float,
                now: datetime, resolved_at: datetime | None = None,
                updated_at: datetime | None = None) -> SlaStatus:
    if target_hours <= 0:
        raise ValueError("target_hours must be positive")
    created = as_utc(created_at)
    due = created + timedelta(hours=target_hours)

    if status in STOPPED:
        end = as_utc(resolved_at) or as_utc(updated_at) or as_utc(now)
        age = max(end - created, timedelta(0))
        if end <= due:
            return SlaStatus(target_hours, due, age, timedelta(0), "met",
                             f"Resolved in {format_duration(age)} (within SLA)", True)
        late = end - due
        return SlaStatus(target_hours, due, age, timedelta(0), "breached",
                         f"Resolved in {format_duration(age)} (missed SLA by {format_duration(late)})", True)

    now = as_utc(now)
    age = max(now - created, timedelta(0))
    remaining = due - now
    if remaining < timedelta(0):
        return SlaStatus(target_hours, due, age, remaining, "overdue",
                         f"Overdue by {format_duration(remaining)}", False)
    state = "warning" if remaining <= timedelta(hours=target_hours * WARNING_FRACTION) else "ok"
    return SlaStatus(target_hours, due, age, remaining, state, f"{format_duration(remaining)} left", False)


def target_hours_for(db: Session, urgency: str) -> float:
    s = get_settings()
    defaults = {"urgent": s.sla_urgent_hours, "high": s.sla_high_hours,
                "medium": s.sla_medium_hours, "low": s.sla_low_hours}
    default = defaults[urgency]
    hours = get_float(db, f"sla_{urgency}_hours", default)
    return hours if hours > 0 else default


def ticket_sla(db: Session, ticket: Ticket, now: datetime | None = None) -> SlaStatus:
    return compute_sla(created_at=ticket.created_at, urgency=ticket.urgency, status=ticket.status,
                       target_hours=target_hours_for(db, ticket.urgency), now=now or utcnow(),
                       resolved_at=ticket.resolved_at, updated_at=ticket.updated_at)
