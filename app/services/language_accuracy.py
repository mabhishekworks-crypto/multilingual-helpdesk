"""Per-language accuracy for the Reports page, read from the saved evaluation files.

Nothing is recomputed here and nothing is hard-coded. Each number is one written
by the evaluation scripts:
  reports/language_eval_<split>.json        -> language detection accuracy
  reports/classification_eval_<split>.json  -> category and urgency accuracy

Splits are labelled with their status:
  eval (held-out) : measured once, classifier frozen. This is the honest figure.
  dev             : tuned on this split. NOT a measure of performance.
"""
from __future__ import annotations

import json
from pathlib import Path

from app.enums import Language

REPORTS_DIR = Path(__file__).resolve().parents[2] / "reports"
SPLITS = [
    ("eval", "held-out: measured once, classifier frozen"),
    ("dev", "dev: tuned on this split, not a measure of performance"),
]
LANG_ORDER = [m.value for m in Language if m is not Language.UNKNOWN]


def _pct(v: float | None) -> float | None:
    return None if v is None else round(100 * v, 1)


def _count_pct(n: int, d: int) -> float | None:
    return None if d == 0 else round(100 * n / d, 1)


def _read(path: Path) -> dict | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _ordered(keys) -> list[str]:
    return [k for k in LANG_ORDER if k in keys] + sorted(k for k in keys if k not in LANG_ORDER)


def language_table(report_dir: Path = REPORTS_DIR) -> list[dict]:
    """One block per split: per-language detection, category and urgency accuracy."""
    blocks = []
    for split, status in SPLITS:
        lang_data = _read(report_dir / f"language_eval_{split}.json")
        cls_data = _read(report_dir / f"classification_eval_{split}.json")
        if lang_data is None and cls_data is None:
            blocks.append({"split": split, "status": status, "available": False, "rows": []})
            continue
        det = (lang_data or {}).get("by_language", {})
        cls = (cls_data or {}).get("by_language", {})
        rows = []
        for lang in _ordered(set(det) | set(cls)):
            d, c = det.get(lang, {}), cls.get(lang, {})
            n = d.get("n", c.get("rows", 0))
            rows.append({"language": lang, "rows": n,
                         "detect_pct": _pct(d.get("language_accuracy")),
                         "category_pct": _count_pct(c.get("category", 0), c["rows"]) if c else None,
                         "urgency_pct": _count_pct(c.get("urgency", 0), c["rows"]) if c else None})
        if lang_data is not None or cls_data is not None:
            rows.append({"language": "all rows",
                         "rows": (lang_data or {}).get("n", (cls_data or {}).get("rows", 0)),
                         "detect_pct": _pct((lang_data or {}).get("overall_language_accuracy")),
                         "category_pct": _count_pct((cls_data or {}).get("total", {}).get("category", 0),
                                                    (cls_data or {}).get("rows", 0)) if cls_data else None,
                         "urgency_pct": _count_pct((cls_data or {}).get("total", {}).get("urgency", 0),
                                                   (cls_data or {}).get("rows", 0)) if cls_data else None})
        blocks.append({"split": split, "status": status, "available": True, "rows": rows})
    return blocks
