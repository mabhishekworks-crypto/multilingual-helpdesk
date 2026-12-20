"""Hybrid decision: combine the keyword result with the semantic scores.

Rules, in order (first that applies wins):
  1. Keyword critical override stands. Semantics can never downgrade it.
  2. Strong semantic security similarity (>= critical) -> critical security (urgent).
  3. Security similarity >= escalate, on a ticket not already security
     -> security, at least high urgency, confidence capped so the routing
        fail-safe sends it to the Security queue for a human.
  4. Ambiguous: keyword said "other" with low confidence, and security similarity
     >= weak -> security, never "other". It goes to Security for review.
  5. Otherwise the keyword result is unchanged.

Thresholds are initial defaults, NOT tuned. They are set with environment
variables and must be tuned on the dev split only, never on a held-out set.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, replace

from app.enums import Urgency
from app.services.classification import TRIAGE_THRESHOLD, ClassificationResult

SECURITY = "security"
OTHER = "other"
URGENT_ORDER = [Urgency.LOW.value, Urgency.MEDIUM.value, Urgency.HIGH.value, Urgency.URGENT.value]


@dataclass(frozen=True)
class HybridThresholds:
    critical: float = 0.60             # semantic security similarity that makes a ticket critical
    escalate: float = 0.42             # ... that escalates a non-security ticket to security
    weak: float = 0.32                 # ... that rescues an uncertain "other" into security
    escalation_confidence: float = 0.50

    @classmethod
    def from_env(cls) -> "HybridThresholds":
        d = cls()
        return cls(
            critical=float(os.environ.get("HYBRID_SEC_CRITICAL", d.critical)),
            escalate=float(os.environ.get("HYBRID_SEC_ESCALATE", d.escalate)),
            weak=float(os.environ.get("HYBRID_SEC_WEAK", d.weak)),
            escalation_confidence=float(os.environ.get("HYBRID_ESC_CONFIDENCE", d.escalation_confidence)),
        )


def _at_least(level: str, floor: str) -> str:
    return URGENT_ORDER[max(URGENT_ORDER.index(level), URGENT_ORDER.index(floor))]


def apply_semantic(result: ClassificationResult, sims: dict[str, float],
                   threshold: float = TRIAGE_THRESHOLD,
                   thresholds: HybridThresholds | None = None) -> ClassificationResult:
    th = thresholds or HybridThresholds.from_env()
    sec = sims.get(SECURITY, 0.0)
    reasons = [*result.reasons, f"semantic: security similarity {sec:.2f}"]
    scores = dict(result.category_scores)

    if result.critical_security:
        reasons.append("keyword critical override kept; semantics cannot downgrade it")
        return replace(result, reasons=reasons)

    if sec >= th.critical:
        scores[SECURITY] = scores.get(SECURITY, 0.0) + 4.0
        reasons.append(f"SEMANTIC CRITICAL: security similarity {sec:.2f} >= {th.critical:.2f}; "
                       f"treated as an urgent security incident")
        return replace(result, category=SECURITY, urgency=Urgency.URGENT.value, confidence=0.97,
                       critical_security=True, needs_triage=False, category_scores=scores, reasons=reasons)

    uncertain_other = result.category == OTHER and result.confidence < threshold
    if result.category != SECURITY and (sec >= th.escalate or (uncertain_other and sec >= th.weak)):
        scores[SECURITY] = scores.get(SECURITY, 0.0) + 2.0
        confidence = min(result.confidence, th.escalation_confidence)
        why = ("uncertain ticket with possible security wording; escalated to security for review"
               if uncertain_other and sec < th.escalate else
               f"security similarity {sec:.2f} >= {th.escalate:.2f}; escalated from '{result.category}'")
        reasons.append(f"SEMANTIC ESCALATION: {why}")
        return replace(result, category=SECURITY, urgency=_at_least(result.urgency, Urgency.HIGH.value),
                       confidence=confidence, needs_triage=confidence < threshold,
                       category_scores=scores, reasons=reasons)

    return replace(result, reasons=reasons)
