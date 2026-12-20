"""Tests for the semantic layer and the hybrid decision.

These use a controlled stand-in encoder, so they test the LOGIC: thresholds,
no-downgrade rule, escalation, and load-once behaviour. They do not measure
how well the real model understands text. That is what scripts/evaluate_security.py
measures, on the independent semantic test set."""
import pytest

from app.services import semantic
from app.services.classification import ClassificationResult, suggest_queue
from app.services.hybrid import HybridThresholds, apply_semantic
from app.services.semantic import CATEGORY_DESCRIPTIONS, SemanticScorer

AXES = {"security": 0, "account": 1, "billing": 2, "technical": 3, "other": 4}


def _desc_encode(texts):
    # every description vector is the unit vector of its category axis
    lookup = {d: cat for cat, descs in CATEGORY_DESCRIPTIONS.items() for d in descs}
    out = []
    for t in texts:
        v = [0.0] * 5
        v[AXES[lookup[t]]] = 1.0
        out.append(v)
    return out


def query_with_security_sim(sec_sim: float, other_axis: str = "billing"):
    """A vector whose cosine with the security axis is exactly sec_sim."""
    import math
    v = [0.0] * 5
    v[AXES["security"]] = sec_sim
    v[AXES[other_axis]] = math.sqrt(max(0.0, 1 - sec_sim * sec_sim))
    return v


def result(category="billing", urgency="medium", confidence=0.9, critical=False):
    return ClassificationResult(category=category, urgency=urgency, confidence=confidence,
                                category_scores={category: 3.0}, language="english", script="latin",
                                critical_security=critical, reasons=["keyword result"])


TH = HybridThresholds(critical=0.60, escalate=0.42, weak=0.32, escalation_confidence=0.50)


@pytest.fixture(autouse=True)
def reset_semantic_state(monkeypatch):
    monkeypatch.setattr(semantic, "_scorer", None)
    monkeypatch.setattr(semantic, "_status", None)
    monkeypatch.setattr(semantic, "load_count", 0)


# ----- scorer: cosine similarity and best-per-category
def test_scorer_ranks_the_matching_category_highest():
    scorer = SemanticScorer(_desc_encode)            # descriptions are encoded once, at construction
    scorer._encode = lambda texts: [query_with_security_sim(0.9)]   # the query vector for this test
    s = scorer.score("q")
    assert max(s, key=s.get) == "security"
    assert s["security"] == pytest.approx(0.9, abs=1e-3)


# ----- rule 1: keyword critical override is never downgraded
def test_keyword_critical_is_kept_even_if_semantics_disagree():
    r = result(category="security", urgency="urgent", confidence=0.97, critical=True)
    out = apply_semantic(r, {"security": 0.05, "billing": 0.9}, thresholds=TH)
    assert out.critical_security and out.category == "security" and out.urgency == "urgent"


# ----- rule 2: strong semantic security -> critical
def test_strong_semantic_security_becomes_critical():
    r = result(category="billing", confidence=0.9)
    out = apply_semantic(r, {"security": 0.71}, thresholds=TH)
    assert out.critical_security and out.urgency == "urgent" and out.category == "security"
    assert suggest_queue(out) == "security"


# ----- rule 3: escalation of a confident non-security ticket
def test_moderate_semantic_security_escalates_to_security_queue():
    r = result(category="billing", urgency="low", confidence=0.9)
    out = apply_semantic(r, {"security": 0.46}, threshold=0.55, thresholds=TH)
    assert out.category == "security"
    assert out.urgency == "high"                       # at least high
    assert out.confidence <= TH.escalation_confidence  # not presented as certain
    assert suggest_queue(out, 0.55) == "security"      # fail-safe routes it to security
    assert any("SEMANTIC ESCALATION" in x for x in out.reasons)


def test_no_escalation_when_security_similarity_is_low():
    r = result(category="billing", confidence=0.9)
    out = apply_semantic(r, {"security": 0.20, "billing": 0.8}, thresholds=TH)
    assert out.category == "billing" and out.confidence == 0.9 and not out.critical_security


# ----- rule 4: uncertain "other" with some security signal is never left as other
def test_uncertain_other_with_weak_security_signal_is_not_other():
    r = result(category="other", urgency="low", confidence=0.31)
    out = apply_semantic(r, {"security": 0.35}, threshold=0.55, thresholds=TH)
    assert out.category == "security"
    assert suggest_queue(out, 0.55) == "security"


def test_confident_other_is_not_rescued_by_weak_security_signal():
    r = result(category="other", urgency="low", confidence=0.9)
    out = apply_semantic(r, {"security": 0.35}, threshold=0.55, thresholds=TH)
    assert out.category == "other"


def test_uncertain_other_with_no_security_signal_stays_other_for_triage():
    r = result(category="other", urgency="low", confidence=0.31)
    out = apply_semantic(r, {"security": 0.10}, threshold=0.55, thresholds=TH)
    assert out.category == "other" and suggest_queue(out, 0.55) == "triage"


# ----- load once: the model is not reloaded per ticket, and a failure is not retried
def test_model_is_loaded_once_across_many_calls(monkeypatch):
    calls = {"n": 0}

    def fake_load():
        calls["n"] += 1
        return SemanticScorer(_desc_encode)

    monkeypatch.setattr(semantic, "_load_default", fake_load)
    for _ in range(5):
        scorer, status = semantic.get_scorer()
    assert calls["n"] == 1 and scorer is not None and "loaded" in status


def test_missing_model_is_reported_once_and_not_retried(monkeypatch):
    calls = {"n": 0}

    def failing_load():
        calls["n"] += 1
        raise FileNotFoundError("model folder not found: nowhere")

    monkeypatch.setattr(semantic, "_load_default", failing_load)
    for _ in range(3):
        scorer, status = semantic.get_scorer()
    assert scorer is None and "unavailable" in status and calls["n"] == 1


def test_disabled_by_environment(monkeypatch):
    monkeypatch.setenv("SEMANTIC_ENABLED", "0")
    scorer, status = semantic.get_scorer()
    assert scorer is None and "disabled" in status


def test_thresholds_can_be_set_from_environment(monkeypatch):
    monkeypatch.setenv("HYBRID_SEC_ESCALATE", "0.5")
    assert HybridThresholds.from_env().escalate == 0.5
