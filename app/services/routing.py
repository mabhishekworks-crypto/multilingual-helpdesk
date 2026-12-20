"""Routing engine: which queue does a classified ticket go to?

Decision order (first one that applies wins)
  1. CRITICAL SECURITY (hacked account, ransomware ...): must end in the security
     queue. Admin rules are consulted first; if they would send it anywhere else
     (rule edited, disabled, mis-pointed) a safety override forces security and
     says so in the reason. Critical tickets are never held in triage.
  2. LOW CONFIDENCE: confidence below the live `triage_confidence_threshold`
     setting -> triage queue.
  3. ADMIN RULES: enabled routing_rules in ascending priority; a rule matches when
     ALL its non-empty conditions match (category, urgency, language, keyword).
     First match wins.
  4. NO RULE MATCHED -> triage (a human decides; the ticket is never lost).

Rules are rows in the database, loaded on every call, so an admin edit applies to
the very next ticket with no restart.

This module only READS the database. Saving the ticket and writing the audit event
is the caller's job (ticket service), so a routing preview has no side effects.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.enums import Category
from app.models import Queue, RoutingRule
from app.services.app_settings import get_float
from app.services.classification import TRIAGE_THRESHOLD, ClassificationResult, has_security_signal, normalise

THRESHOLD_KEY = "triage_confidence_threshold"
SECURITY = Category.SECURITY.value
TRIAGE = "triage"


@dataclass(frozen=True)
class RoutingDecision:
    queue_slug: str
    queue_id: int
    reason: str
    rule_id: int | None = None
    rule_name: str | None = None
    triaged: bool = False
    safety_override: bool = False

    def as_dict(self) -> dict:
        return {"queue": self.queue_slug, "queue_id": self.queue_id, "reason": self.reason,
                "rule_id": self.rule_id, "rule_name": self.rule_name,
                "triaged": self.triaged, "safety_override": self.safety_override}


def load_rules(session: Session) -> list[RoutingRule]:
    """Enabled rules, lowest priority number first (id breaks ties)."""
    stmt = (select(RoutingRule).where(RoutingRule.enabled.is_(True))
            .options(joinedload(RoutingRule.target_queue))
            .order_by(RoutingRule.priority, RoutingRule.id))
    return list(session.scalars(stmt))


def rule_matches(rule: RoutingRule, *, category: str, urgency: str, language: str, text: str) -> bool:
    """AND of every non-empty condition. `text` must already be normalised.
    match_keyword may hold several comma-separated keywords: any one matching is enough."""
    if rule.match_category and rule.match_category != category:
        return False
    if rule.match_urgency and rule.match_urgency != urgency:
        return False
    if rule.match_language and rule.match_language != language:
        return False
    if rule.match_keyword:
        keywords = [normalise(k).strip() for k in rule.match_keyword.split(",")]
        if not any(k and k in text for k in keywords):
            return False
    return True


def _describe(rule: RoutingRule) -> str:
    conds = [f"{name}={val}" for name, val in (
        ("category", rule.match_category), ("urgency", rule.match_urgency),
        ("language", rule.match_language), ("keyword", rule.match_keyword)) if val]
    return f"rule '{rule.name}' (priority {rule.priority}; {', '.join(conds) or 'matches everything'})"


def route_ticket(session: Session, result: ClassificationResult, subject: str = "",
                 message: str = "", threshold: float | None = None) -> RoutingDecision:
    """Pick a queue. Pure read: safe to call for previews."""
    queues = {q.slug: q for q in session.scalars(select(Queue))}
    for needed in (SECURITY, TRIAGE):
        if needed not in queues:
            raise RuntimeError(f"queue '{needed}' is missing; run python -m scripts.init_db")
    if threshold is None:
        threshold = get_float(session, THRESHOLD_KEY, TRIAGE_THRESHOLD)

    text = normalise(f"{subject}\n{message}")
    matched = next((r for r in load_rules(session)
                    if rule_matches(r, category=result.category, urgency=result.urgency,
                                    language=result.language, text=text)), None)

    def decision(slug: str, reason: str, rule: RoutingRule | None = None, **flags) -> RoutingDecision:
        return RoutingDecision(slug, queues[slug].id, reason,
                               rule.id if rule else None, rule.name if rule else None, **flags)

    # 1) critical security can never end up anywhere but the security queue
    if result.critical_security:
        if matched is not None and matched.target_queue.slug == SECURITY:
            return decision(SECURITY, f"critical security incident; {_describe(matched)}", matched)
        why = (f"{_describe(matched)} would have sent it to '{matched.target_queue.slug}'"
               if matched else "no enabled rule matched")
        return decision(SECURITY, f"SAFETY OVERRIDE: critical security incident forced to security; {why}",
                        safety_override=True)

    # 2) fail-safe: not confident, but security-related wording is present -> security queue,
    #    not triage. Admin rules are bypassed here on purpose; the reason says so.
    if result.confidence < threshold and has_security_signal(result):
        return decision(SECURITY, f"SAFETY NET: confidence {result.confidence:.2f} is below the triage "
                                  f"threshold {threshold:.2f} but security-related wording was found, "
                                  f"so it goes to security rather than triage", safety_override=True)

    # 3) not confident enough -> a human triages it
    if result.confidence < threshold:
        return decision(TRIAGE, f"confidence {result.confidence:.2f} is below the triage threshold "
                                f"{threshold:.2f}", triaged=True)

    # 4) admin rules
    if matched is not None:
        return decision(matched.target_queue.slug, f"matched {_describe(matched)}", matched)

    # 5) nothing matched
    return decision(TRIAGE, "no enabled routing rule matched", triaged=True)
