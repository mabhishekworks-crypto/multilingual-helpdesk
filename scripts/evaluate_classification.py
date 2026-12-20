"""Evaluate category / urgency / suggested-queue accuracy, overall and per language.

    python -m scripts.evaluate_classification            dev split (rules are tuned on this)
    python -m scripts.evaluate_classification --final    held-out split: totals only, run ONCE

The detector's own output (not the true language label) is fed to the classifier,
exactly as a real ticket would be, so errors in language detection are included.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from app.config import get_settings
from app.enums import Category, Urgency
from app.services.classification import classify, suggest_queue
from app.services.language_detection import detect_language

ROOT = Path(__file__).resolve().parent.parent
DATA, REPORTS = ROOT / "data", ROOT / "reports"
LANGS = ["english", "hindi", "bangla", "hinglish", "banglish", "mixed", "unknown"]
CATS = [c.value for c in Category]
URGS = [u.value for u in Urgency]


def load(split: str) -> list[dict]:
    path = DATA / f"tickets_{split}.jsonl"
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def run(rows: list[dict], threshold: float) -> list[dict]:
    out = []
    for r in rows:
        det = detect_language(f"{r['subject']}\n{r['message']}")
        res = classify(r["subject"], r["message"], det.language, det.script, det.confidence, threshold)
        out.append({**r, "pred_category": res.category, "pred_urgency": res.urgency,
                    "pred_queue": suggest_queue(res, threshold), "confidence": round(res.confidence, 2),
                    "critical": res.critical_security, "why": res.explanation})
    return out


def pct(n: int, d: int) -> str:
    return f"{100 * n / d:5.1f}%" if d else "  n/a"


def summarise(res: list[dict]) -> dict:
    def acc(rows, true_key, pred_key):
        return sum(r[true_key] == r[pred_key] for r in rows)
    groups = defaultdict(list)
    for r in res:
        groups[r["language"]].append(r)
    table = {}
    for lang in LANGS:
        rows = groups.get(lang, [])
        if rows:
            table[lang] = {"rows": len(rows), "category": acc(rows, "category", "pred_category"),
                           "urgency": acc(rows, "urgency", "pred_urgency"),
                           "queue": acc(rows, "expected_queue", "pred_queue")}
    sec = [r for r in res if r["category"] == "security" and r["urgency"] == "urgent"]
    missed = [r for r in sec if not (r["pred_category"] == "security" and r["pred_urgency"] == "urgent" and r["pred_queue"] == "security")]
    return {"rows": len(res), "by_language": table,
            "total": {"category": acc(res, "category", "pred_category"), "urgency": acc(res, "urgency", "pred_urgency"),
                      "queue": acc(res, "expected_queue", "pred_queue")},
            "critical_security": {"rows": len(sec), "missed": len(missed)}}


def print_report(res: list[dict], summary: dict, title: str, show_errors: bool) -> None:
    n = summary["rows"]
    print(f"\nClassification on the {title} split ({n} rows)\n" + "=" * 70)
    print(f"{'Language':10s} {'rows':>5s} {'category':>10s} {'urgency':>10s} {'queue':>10s}")
    for lang, t in summary["by_language"].items():
        print(f"{lang:10s} {t['rows']:5d} {pct(t['category'], t['rows']):>10s} {pct(t['urgency'], t['rows']):>10s} {pct(t['queue'], t['rows']):>10s}")
    print("-" * 70)
    t = summary["total"]
    print(f"{'ALL rows':10s} {n:5d} {pct(t['category'], n):>10s} {pct(t['urgency'], n):>10s} {pct(t['queue'], n):>10s}")
    cs = summary["critical_security"]
    print(f"\nCritical security tickets (urgent security): {cs['rows']} rows, missed: {cs['missed']}")

    print("\nPer-category recall (category label):")
    for c in CATS:
        rows = [r for r in res if r["category"] == c]
        print(f"  {c:10s} {len(rows):4d} rows  {pct(sum(r['pred_category'] == c for r in rows), len(rows))}")
    print("\nQueue confusion (rows = expected queue, columns = suggested queue):")
    qs = CATS + ["triage"]
    cm = Counter((r["expected_queue"], r["pred_queue"]) for r in res)
    print(" " * 11 + "".join(f"{q[:8]:>9s}" for q in qs))
    for a in qs:
        print(f"{a:10s} " + "".join(f"{cm[(a, b)]:9d}" for b in qs))
    if not show_errors:
        print("\n(Individual wrong rows are hidden for the held-out split by design.)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--final", action="store_true", help="evaluate the held-out split (totals only)")
    ap.add_argument("--threshold", type=float, default=None,
                    help="triage confidence threshold (default: triage_confidence_threshold from settings)")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    split = "eval" if args.final else "dev"
    threshold = args.threshold if args.threshold is not None else get_settings().triage_confidence_threshold
    print(f"Triage threshold: {threshold}")
    res = run(load(split), threshold)
    summary = summarise(res)
    print_report(res, summary, split.upper(), show_errors=not args.final)
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / f"classification_eval_{split}.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    if not args.final:
        bad = [r for r in res if (r["category"], r["urgency"], r["expected_queue"]) != (r["pred_category"], r["pred_urgency"], r["pred_queue"])]
        print(f"\nRows with any error: {len(bad)} (first 40 shown; all saved to reports/classification_errors_dev.csv)")
        for r in bad[:40]:
            flags = "".join(k for k, ok in (("C", r["category"] != r["pred_category"]), ("U", r["urgency"] != r["pred_urgency"]), ("Q", r["expected_queue"] != r["pred_queue"])) if ok)
            print(f" {r['id']} [{flags}] true={r['category']}/{r['urgency']}/{r['expected_queue']} pred={r['pred_category']}/{r['pred_urgency']}/{r['pred_queue']} conf={r['confidence']} {r['subject'][:40]!r}")
        try:
            with (REPORTS / "classification_errors_dev.csv").open("w", encoding="utf-8-sig", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=list(bad[0].keys()) if bad else ["id"])
                w.writeheader()
                w.writerows(bad)
            print("Saved reports/classification_eval_dev.json and reports/classification_errors_dev.csv")
        except PermissionError:
            print("Could not write the errors CSV (is it open in Excel?). Close it and run again.")
    else:
        print("Saved reports/classification_eval_eval.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
