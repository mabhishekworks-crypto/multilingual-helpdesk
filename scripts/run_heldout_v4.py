"""Run held-out v4 ONCE. Prints totals only. Refuses to run a second time.

    python -m scripts.run_heldout_v4
"""
import json, sys
from pathlib import Path
from scripts.evaluate_classification import run, summarise, CATS

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "tickets_heldout_v4.jsonl"
LOCK = ROOT / "reports" / "heldout_v4_result.json"

def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if LOCK.exists():
        print("REFUSED: held-out v4 has already been run. Result is in", LOCK)
        print("Do not re-run it. Report the existing result as it is.")
        return 1
    rows = [json.loads(l) for l in DATA.open(encoding="utf-8") if l.strip()]
    res = run(rows, 0.55)
    s = summarise(res)
    n = s["rows"]
    t = s["total"]
    cs = s["critical_security"]
    print(f"HELD-OUT v4 (ONE RUN, classifier frozen), {n} rows")
    print(f"category {100*t['category']/n:.1f}%   urgency {100*t['urgency']/n:.1f}%   queue {100*t['queue']/n:.1f}%")
    print(f"critical security tickets missed: {cs['missed']} of {cs['rows']}")
    print("\nBy language (category / queue):")
    for lang, v in s["by_language"].items():
        print(f"  {lang:9s} rows={v['rows']:3d}  category={100*v['category']/v['rows']:5.1f}%  queue={100*v['queue']/v['rows']:5.1f}%")
    print("\nPer-category recall:")
    for c in CATS:
        sub = [r for r in res if r["category"] == c]
        if sub:
            print(f"  {c:10s} {len(sub):3d} rows  {100*sum(r['pred_category']==c for r in sub)/len(sub):5.1f}%")
    LOCK.parent.mkdir(exist_ok=True)
    LOCK.write_text(json.dumps(s, indent=2), encoding="utf-8")
    print(f"\nRecorded. Lock written to {LOCK.relative_to(ROOT)}; this run cannot be repeated.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
