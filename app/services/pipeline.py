"""One call that runs the whole analysis for a new ticket:
detect language -> classify -> route. Reads settings/rules, writes nothing."""
from __future__ import annotations

from dataclasses import dataclass, replace

from sqlalchemy.orm import Session

from app.services.app_settings import get_float
from app.services.hybrid import apply_semantic
from app.services.semantic import get_scorer
from app.services.classification import TRIAGE_THRESHOLD, ClassificationResult, classify
from app.services.language_detection import LanguageResult, detect_language
from app.services.routing import THRESHOLD_KEY, RoutingDecision, route_ticket


@dataclass
class Analysis:
    language: LanguageResult
    classification: ClassificationResult
    routing: RoutingDecision


def analyse_ticket(session: Session, subject: str, message: str) -> Analysis:
    threshold = get_float(session, THRESHOLD_KEY, TRIAGE_THRESHOLD)
    lang = detect_language(f"{subject}\n{message}")
    result = classify(subject, message, lang.language, lang.script, lang.confidence, threshold)
    scorer, status = get_scorer()
    if scorer is not None:
        result = apply_semantic(result, scorer.score(f"{subject}\n{message}"), threshold)
    else:
        result = replace(result, reasons=[*result.reasons, status])
    decision = route_ticket(session, result, subject, message, threshold)
    return Analysis(lang, result, decision)
