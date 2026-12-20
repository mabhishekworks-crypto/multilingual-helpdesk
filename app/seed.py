"""Default data. Safe to run repeatedly: it only inserts what is missing."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AppSetting, Queue, RoutingRule
from app.models.enums import QUEUE_SLUGS

QUEUE_NAMES = {"billing": "Billing", "technical": "Technical", "security": "Security",
               "account": "Account", "other": "Other", "triage": "Triage"}

# (name, priority, category, urgency, target queue slug)
DEFAULT_RULES = [
    ("Critical security incidents", 10, "security", "urgent", "security"),
    ("Billing tickets", 20, "billing", None, "billing"),
    ("Technical tickets", 30, "technical", None, "technical"),
    ("Security tickets", 40, "security", None, "security"),
    ("Account tickets", 50, "account", None, "account"),
    ("Everything else", 60, "other", None, "other"),
]


def seed_defaults(session: Session) -> None:
    existing = {q.slug: q for q in session.scalars(select(Queue))}
    for slug in QUEUE_SLUGS:
        if slug not in existing:
            q = Queue(slug=slug, display_name=QUEUE_NAMES[slug])
            session.add(q)
            existing[slug] = q
    session.flush()  # assigns ids

    if session.scalar(select(RoutingRule.id).limit(1)) is None:
        for name, priority, category, urgency, slug in DEFAULT_RULES:
            session.add(RoutingRule(name=name, priority=priority, match_category=category,
                                    match_urgency=urgency, target_queue_id=existing[slug].id))

    s = get_settings()
    defaults = {
        "triage_confidence_threshold": s.triage_confidence_threshold,
        "sla_urgent_hours": s.sla_urgent_hours,
        "sla_high_hours": s.sla_high_hours,
        "sla_medium_hours": s.sla_medium_hours,
        "sla_low_hours": s.sla_low_hours,
    }
    have = set(session.scalars(select(AppSetting.key)))
    for key, value in defaults.items():
        if key not in have:
            session.add(AppSetting(key=key, value=str(value)))
    session.commit()
