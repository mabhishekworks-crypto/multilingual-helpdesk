"""Before/after security evaluation on the independent semantic test set.

    python -m scripts.evaluate_security

Runs two systems on the same tickets:
  keyword  : the existing keyword classifier (plus its routing fail-safe)
  hybrid   : keyword + semantic layer (needs SEMANTIC_MODEL_PATH; skipped if absent)

Security is judged by the QUEUE a ticket reaches, because that is what matters
operationally: a security ticket that lands in Triage or Other is a miss.
Writes reports/security_eval_semantic_test.json.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from app.services.classification import classify, suggest_queue
from app.services.hybrid import apply_semantic
from app.services.language_detection import detect_language
from app.services.semantic import get_scorer

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "tickets_semantic_test.jsonl"
REPORT = ROOT / "reports" / "security_eval_semantic_test.json"
CATS = ["security", "account", "billing", "technical", "other"]


def load() -> list[dict]:
    return [json.loads(l) for l in DATA.open(encoding="utf-8") if l.strip()]


def run_mode(rows: list[dict], scorer, threshold: float = 0.55) -> list[dict]:
    out = []
    for r in rows:
        text = f"{r['subject']}\n{r['message']}"
        lang = detect_language(text)
        res = classify(r["subject"], r["message"], lang.language, lang.script, lang.confidence, threshold)
        if scorer is not None:
            res = apply_semantic(res, scorer.score(text), threshold)
        out.append({**r, "pred_queue": suggest_queue(res, threshold), "pred_category": res.category,
                    "pred_urgency": res.urgency, "confidence": round(res.confidence, 2)})
    return out


def metrics(res: list[dict]) -> dict:
    tp = sum(1 for r in res if r["is_security"] and r["pred_queue"] == "security")
    fn = sum(1 for r in res if r["is_security"] and r["pred_queue"] != "security")
    fp = sum(1 for r in res if not r["is_security"] and r["pred_queue"] == "security")
    tn = sum(1 for r in res if not r["is_security"] and r["pred_queue"] != "security")
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    crit = [r for r in res if r["critical"]]
    crit_missed = sum(1 for r in crit if not (r["pred_queue"] == "security" and r["pred_urgency"] == "urgent"))
    matrix = {t: {p: 0 for p in CATS} for t in CATS}
    for r in res:
        matrix[r["category"]][r["pred_category"]] += 1
    by_group = {}
    for r in res:
        g = by_group.setdefault(r["group"], {"rows": 0, "to_security_queue": 0})
        g["rows"] += 1
        g["to_security_queue"] += r["pred_queue"] == "security"
    return {"security_precision": round(prec, 3), "security_recall": round(rec, 3), "security_f1": round(f1, 3),
            "true_positives": tp, "false_negatives": fn, "false_security_escalations": fp, "true_negatives": tn,
            "critical_total": len(crit), "critical_missed": crit_missed,
            "critical_miss_rate": round(crit_missed / len(crit), 3) if crit else 0.0,
            "confusion_matrix_rows_true_cols_predicted": matrix, "by_group": by_group}


def show(name: str, m: dict) -> None:
    print(f"\n== {name} ==")
    print(f"security precision {m['security_precision']:.3f}   recall {m['security_recall']:.3f}   F1 {m['security_f1']:.3f}")
    print(f"TP {m['true_positives']}  FN {m['false_negatives']}  false security escalations {m['false_security_escalations']}  TN {m['true_negatives']}")
    print(f"critical tickets missed: {m['critical_missed']} of {m['critical_total']}  (miss rate {m['critical_miss_rate']:.3f})")
    print("confusion matrix (rows = true category, columns = predicted category)")
    print(" " * 12 + "".join(f"{c[:9]:>10s}" for c in CATS))
    for t in CATS:
        print(f"{t:12s}" + "".join(f"{m['confusion_matrix_rows_true_cols_predicted'][t][p]:10d}" for p in CATS))
    print("security-queue rate by group:")
    for g, v in m["by_group"].items():
        print(f"  {g:14s} {v['to_security_queue']:3d} of {v['rows']:3d} sent to security queue")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    rows = load()
    print(f"Test set: {len(rows)} tickets ({sum(r['is_security'] for r in rows)} security, "
          f"{sum(r['critical'] for r in rows)} critical). English only.")
    results = {}
    keyword = run_mode(rows, None)
    results["keyword"] = metrics(keyword)
    show("BEFORE: keyword classifier (+ routing fail-safe)", results["keyword"])

    scorer, status = get_scorer()
    print(f"\nSemantic layer: {status}")
    if scorer is None:
        print("HYBRID NOT RUN. Set SEMANTIC_MODEL_PATH to the local model folder and re-run.")
    else:
        hybrid = run_mode(rows, scorer)
        results["hybrid"] = metrics(hybrid)
        show("AFTER: hybrid (keyword + semantic)", results["hybrid"])
        print("\nTickets changed by the semantic layer (before -> after queue):")
        for b, a in zip(keyword, hybrid):
            if b["pred_queue"] != a["pred_queue"]:
                print(f"  {a['id']} [{a['group']}] {b['pred_queue']} -> {a['pred_queue']}  | {a['message'][:70]}")
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nSaved {REPORT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
