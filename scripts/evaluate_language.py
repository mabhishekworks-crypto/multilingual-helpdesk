"""Evaluate the language/script detector on the labelled dataset.

    python -m scripts.evaluate_language                 # dev split (default)
    python -m scripts.evaluate_language --final         # held-out eval split

Rules this script enforces:
  * dev is for improving the detector: wrong rows are listed and saved.
  * eval is for the final measurement only. It needs --final, and it prints
    aggregate numbers but NOT the individual wrong rows, so you are not tempted
    to tune word lists on held-out data.

Text sent to the detector is "subject + newline + message" (what a ticket
contains). Use --message-only to test the message alone.

Writes reports/language_eval_<split>.json (and, for dev, language_errors_dev.csv).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Callable, Dict, List

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
REPORT_DIR = ROOT / "reports"

CORE = ["english", "hindi", "bangla", "hinglish", "banglish"]
ALL_LABELS = CORE + ["mixed", "unknown"]
TARGET = 0.95  # Cehpoint's stated acceptance threshold


def load_rows(split: str) -> List[Dict]:
    path = DATA_DIR / f"tickets_{split}.jsonl"
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def evaluate(rows: List[Dict], detect: Callable[[str], Dict], message_only: bool = False) -> Dict:
    """Run the detector on every row and collect metrics (pure, easy to test)."""
    results = []
    for r in rows:
        text = r["message"] if message_only else f"{r['subject']}\n{r['message']}"
        out = detect(text)
        results.append({
            "id": r["id"], "style": r["style"], "subject": r["subject"], "message": r["message"],
            "gold_language": r["language"], "gold_script": r["script"],
            "pred_language": out["language"], "pred_script": out["script"],
            "confidence": out.get("confidence"),
            "explanation": out.get("explanation", ""),
        })

    def acc(items, field_gold, field_pred):
        return sum(i[field_gold] == i[field_pred] for i in items) / len(items) if items else float("nan")

    by_lang = {}
    for lang in ALL_LABELS:
        items = [x for x in results if x["gold_language"] == lang]
        if items:
            by_lang[lang] = {"n": len(items),
                             "language_accuracy": acc(items, "gold_language", "pred_language"),
                             "script_accuracy": acc(items, "gold_script", "pred_script")}
    by_style = {}
    for style in sorted({x["style"] for x in results}):
        items = [x for x in results if x["style"] == style]
        by_style[style] = {"n": len(items), "language_accuracy": acc(items, "gold_language", "pred_language")}

    confusion: Dict[str, Counter] = defaultdict(Counter)
    for x in results:
        confusion[x["gold_language"]][x["pred_language"]] += 1

    core = [x for x in results if x["gold_language"] in CORE]
    return {
        "n": len(results),
        "overall_language_accuracy": acc(results, "gold_language", "pred_language"),
        "overall_script_accuracy": acc(results, "gold_script", "pred_script"),
        "core_language_accuracy": acc(core, "gold_language", "pred_language"),
        "core_n": len(core),
        "by_language": by_lang,
        "by_style": by_style,
        "confusion": {g: dict(c) for g, c in confusion.items()},
        "errors": [x for x in results if x["gold_language"] != x["pred_language"]],
        "script_errors": [x for x in results if x["gold_script"] != x["pred_script"]],
    }


def print_report(m: Dict, split: str, show_errors: bool) -> None:
    print(f"\nLanguage detection on the {split.upper()} split ({m['n']} rows)")
    print("=" * 66)
    print(f"{'Language':10s} {'rows':>5s} {'language acc':>13s} {'script acc':>11s}")
    for lang, d in m["by_language"].items():
        print(f"{lang:10s} {d['n']:5d} {d['language_accuracy']:13.1%} {d['script_accuracy']:11.1%}")
    print("-" * 66)
    print(f"{'ALL rows':10s} {m['n']:5d} {m['overall_language_accuracy']:13.1%} {m['overall_script_accuracy']:11.1%}")
    flag = "MEETS" if m["core_language_accuracy"] >= TARGET else "BELOW"
    print(f"{'5 core':10s} {m['core_n']:5d} {m['core_language_accuracy']:13.1%}   <- {flag} the {TARGET:.0%} target")

    print("\nAccuracy by text style (language):")
    for style, d in m["by_style"].items():
        print(f"  {style:10s} {d['n']:4d} rows  {d['language_accuracy']:.1%}")

    print("\nConfusion (rows = true label, columns = predicted):")
    cols = [l for l in ALL_LABELS if any(l in c for c in m["confusion"].values())]
    print(" " * 10 + "".join(f"{c[:8]:>9s}" for c in cols))
    for g in ALL_LABELS:
        if g in m["confusion"]:
            print(f"{g:10s}" + "".join(f"{m['confusion'][g].get(c, 0):9d}" for c in cols))

    if show_errors:
        errs = m["errors"]
        print(f"\nWrong language predictions: {len(errs)} (first 25)")
        for x in errs[:25]:
            msg = x["message"].replace("\n", " ")[:70]
            print(f"  {x['id']} [{x['style']}] true={x['gold_language']} pred={x['pred_language']} "
                  f"conf={x['confidence']}  {msg!r}")
    else:
        print("\n(Individual wrong rows are hidden for the held-out split by design.)")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--final", action="store_true", help="evaluate the held-out eval split")
    ap.add_argument("--message-only", action="store_true", help="do not prepend the subject")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    from app.services.language_detection import detect_language  # imported late: clearer errors

    split = "eval" if args.final else "dev"
    rows = load_rows(split)
    metrics = evaluate(rows, lambda t: detect_language(t).as_dict(), args.message_only)
    print_report(metrics, split, show_errors=(split == "dev"))

    REPORT_DIR.mkdir(exist_ok=True)
    summary = {k: v for k, v in metrics.items() if k not in ("errors", "script_errors")}
    summary["target"] = TARGET
    summary["message_only"] = args.message_only
    (REPORT_DIR / f"language_eval_{split}.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if split == "dev":
        with (REPORT_DIR / "language_errors_dev.csv").open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["id", "style", "gold_language", "pred_language", "gold_script",
                        "pred_script", "confidence", "subject", "message", "explanation"])
            for x in metrics["errors"]:
                w.writerow([x["id"], x["style"], x["gold_language"], x["pred_language"],
                            x["gold_script"], x["pred_script"], x["confidence"],
                            x["subject"], x["message"], x["explanation"]])
        print(f"\nSaved reports/language_eval_dev.json and reports/language_errors_dev.csv")
    else:
        print(f"\nSaved reports/language_eval_eval.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
