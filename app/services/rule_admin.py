"""Admin editing of routing rules. Validation lives here (not in the page) so the
same rules protect the database whatever calls it. The routing engine reads rules
from the database on every ticket, so a saved change applies to the very next
ticket with no restart."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import Category, Language, Urgency
from app.models import Queue, RoutingRule

MAX_NAME = 120
MAX_KEYWORD = 120
MAX_PRIORITY = 10000


class RuleError(ValueError):
    """A correctable problem; str(error) is shown to the admin."""


def _optional(value: str, allowed: set[str], label: str) -> str | None:
    value = (value or "").strip()
    if not value:
        return None
    if value not in allowed:
        raise RuleError(f"'{value}' is not a valid {label}.")
    return value


def clean_keywords(raw: str) -> str | None:
    raw = (raw or "").replace("\x00", "")
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    text = ", ".join(parts)
    if len(text) > MAX_KEYWORD:
        raise RuleError(f"Keywords are too long (maximum {MAX_KEYWORD} characters).")
    return text or None


def save_rule(db: Session, rule: RoutingRule | None, *, name: str, priority: str, category: str,
              urgency: str, language: str, keyword: str, queue: str, enabled: bool) -> RoutingRule:
    name = (name or "").replace("\x00", "").strip()
    if not name:
        raise RuleError("The rule needs a name.")
    if len(name) > MAX_NAME:
        raise RuleError(f"The name is too long (maximum {MAX_NAME} characters).")
    try:
        prio = int(str(priority).strip())
    except ValueError:
        raise RuleError("Priority must be a whole number (lower numbers are checked first).") from None
    if not 0 <= prio <= MAX_PRIORITY:
        raise RuleError(f"Priority must be between 0 and {MAX_PRIORITY}.")
    target = db.scalar(select(Queue).where(Queue.slug == (queue or "").strip()))
    if target is None:
        raise RuleError("Choose a valid destination queue.")
    fields = dict(
        name=name, priority=prio, enabled=enabled, target_queue_id=target.id,
        match_category=_optional(category, {c.value for c in Category}, "category"),
        match_urgency=_optional(urgency, {u.value for u in Urgency}, "urgency"),
        match_language=_optional(language, {l.value for l in Language}, "language"),
        match_keyword=clean_keywords(keyword))
    if rule is None:
        rule = RoutingRule(**fields)
        db.add(rule)
    else:
        for k, v in fields.items():
            setattr(rule, k, v)
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    return rule


def set_enabled(db: Session, rule: RoutingRule, enabled: bool) -> None:
    rule.enabled = enabled
    db.commit()
