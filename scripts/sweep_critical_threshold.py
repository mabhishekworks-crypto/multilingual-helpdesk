"""Sweep the semantic CRITICAL threshold on the DEV split only.

    python -m scripts.sweep_critical_threshold

Scores every dev ticket with the semantic model once, caches the scores in
reports/dev_semantic_scores.json, then replays the hybrid decision for each
candidate threshold. Escalate and weak thresholds stay at their defaults.

This script reports the trade-off. It does NOT pick or save a value. You choose.
Never run this on the semantic test set or on any held-out file.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from app.services.classification import classify, suggest_queue
from app.services.hybrid import HybridThresholds, apply_semantic
from app.services.language_detection import detect_language
from app.services.semantic import get_scorer

ROOT = Path(__file__).resolve().parent.parent
DEV = ROOT / "data" / "tickets_dev.jsonl"
CACHE = ROOT / "reports" / "dev_semantic_scores.json"
CANDIDATES = [0.45, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80]


def load_dev() -> list[dict]:
    rows = [json.loads(l) for l in DEV.open(encoding="utf-8") if l.strip()]
    assert len(rows) == 499 and all(r.get("split") == "dev" for r in rows), "not the dev split"
    return rows


def score_all(rows: list[dict], scorer) -> dict[str, dict]:
    if CACHE.exists():
        cached = json.loads(CACHE.read_text(encoding="utf-8"))
        if len(cached) == len(rows):
            return cached
    scores = {}
    for r in rows:
        scores[r["id"]] = scorer.score(f"{r['subject']}\n{r['message']}")
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(scores), encoding="utf-8")
    return scores


def replay(rows, scores, critical: float) -> dict:
    th = HybridThresholds(critical=critical)           # escalate/weak/confidence stay at defaults
    tp = fp = fn = tn = crit = crit_missed = 0
    crit_to_security_not_urgent = 0
    for r in rows:
        text = f"{r['subject']}\n{r['message']}"
        lang = detect_language(text)
        res = classify(r["subject"], r["message"], lang.language, lang.script, lang.confidence, 0.55)
        res = apply_semantic(res, scores[r["id"]], 0.55, th)
        queue = suggest_queue(res, 0.55)
        is_sec = r["category"] == "security"
        is_crit = is_sec and r["urgency"] == "urgent"
        pred_sec = queue == "security"
        if is_sec and pred_sec: tp += 1
        elif is_sec: fn += 1
        elif pred_sec: fp += 1
        else: tn += 1
        if is_crit:
            crit += 1
            if not (pred_sec and res.urgency == "urgent"):
                crit_missed += 1
            elif pred_sec:
                pass
        if not is_crit and pred_sec and res.urgency == "urgent":
            crit_to_security_not_urgent += 1  # non-critical tickets escalated to urgent
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return dict(critical=critical, precision=prec, recall=rec, f1=f1, fp=fp, fn=fn,
                crit_total=crit, crit_missed=crit_missed, non_crit_made_urgent=crit_to_security_not_urgent)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    scorer, status = get_scorer()
    print(status)
    if scorer is None:
        print("SWEEP NOT RUN: the semantic model is not loaded. Set SEMANTIC_MODEL_PATH and re-run.")
        return 1
    rows = load_dev()
    scores = score_all(rows, scorer)
    print(f"Dev split: {len(rows)} tickets, {sum(r['category']=='security' for r in rows)} security, "
          f"{sum(r['category']=='security' and r['urgency']=='urgent' for r in rows)} critical")
    print(f"\n{'critical':>8s} {'prec':>6s} {'recall':>7s} {'F1':>6s} {'FP':>4s} {'FN':>4s} "
          f"{'crit missed':>12s} {'non-crit urgent':>16s}")
    results = []
    for c in CANDIDATES:
        m = replay(rows, scores, c)
        results.append(m)
        print(f"{m['critical']:8.2f} {m['precision']:6.3f} {m['recall']:7.3f} {m['f1']:6.3f} {m['fp']:4d} "
              f"{m['fn']:4d} {m['crit_missed']:>5d} of {m['crit_total']:<4d} {m['non_crit_made_urgent']:16d}")
    print("\nNothing was saved as a setting. Choose one value, then set HYBRID_SEC_CRITICAL to it.")
    print("Good trade-offs keep critical misses low without many non-critical tickets made urgent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
