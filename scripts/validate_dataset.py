"""Data-quality checks for the labelled helpdesk dataset.

Run from the project root:

    python -m scripts.validate_dataset

Exit code 0 = every hard check passed, 1 = at least one failed.

The checks fall in four groups:
  1. Schema      - fields present, labels from the allowed sets, unique ids
  2. Consistency - script label matches the characters really in the text,
                   language/script pairs make sense, queue follows from labels
  3. Coverage    - 600+ rows, all languages/categories/urgencies, short and
                   long messages, typos, mixed, ambiguous
  4. Leakage     - dev and eval share no concept, no text and no first sentence
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"

LANGUAGES = {"english", "hindi", "bangla", "hinglish", "banglish", "mixed", "unknown"}
CORE_LANGUAGES = ["english", "hindi", "bangla", "hinglish", "banglish"]
SCRIPTS = {"latin", "devanagari", "bengali", "mixed", "unknown"}
CATEGORIES = ["billing", "technical", "security", "account", "other"]
URGENCIES = ["low", "medium", "high", "urgent"]
QUEUES = {"billing", "technical", "security", "account", "other", "triage"}
STYLES = {"minimal", "short", "standard", "long", "informal", "mixed", "ambiguous"}
REQUIRED = ["id", "split", "concept_id", "style", "subject", "message", "language",
            "script", "category", "urgency", "expected_queue", "is_ambiguous", "explanation"]
LANG_SCRIPT = {
    "english": {"latin"}, "hindi": {"devanagari"}, "bangla": {"bengali"},
    "hinglish": {"latin"}, "banglish": {"latin"},
    "mixed": {"mixed", "latin"}, "unknown": {"latin", "unknown"},
}

MIN_TOTAL = 600
MIN_PER_CORE_LANGUAGE = 100
MAX_LANGUAGE_IMBALANCE = 1.35   # largest core-language count / smallest


def load(path: Path) -> List[Dict]:
    rows = []
    with path.open(encoding="utf-8") as fh:
        for n, line in enumerate(fh, start=1):
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{path.name} line {n}: invalid JSON ({exc})") from exc
    return rows


def script_shares(text: str) -> Tuple[float, float, float, int]:
    """Share of Devanagari / Bengali / Latin letters (digits and danda ignored)."""
    dev = ben = lat = 0
    for ch in text:
        cp = ord(ch)
        if ch.isdigit() or ch in "।॥":
            continue
        if 0x0900 <= cp <= 0x097F:
            dev += 1
        elif 0x0980 <= cp <= 0x09FF:
            ben += 1
        elif ch.isascii() and ch.isalpha():
            lat += 1
    total = dev + ben + lat
    if total == 0:
        return 0.0, 0.0, 0.0, 0
    return dev / total, ben / total, lat / total, total


def _norm(text: str) -> str:
    """Lower-case, strip punctuation; punctuation-only text keeps its raw form."""
    cleaned = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", text.lower())).strip()
    return cleaned or text.strip()


def _first_sentence(text: str) -> str:
    return re.split(r"(?<=[.।?!])\s+", text.strip())[0]


class Report:
    def __init__(self) -> None:
        self.failures: List[str] = []
        self.checks = 0

    def check(self, ok: bool, message: str) -> None:
        self.checks += 1
        if not ok:
            self.failures.append(message)

    @property
    def ok(self) -> bool:
        return not self.failures


def validate(data_dir: Path = DATA_DIR, verbose: bool = False) -> Report:
    rep = Report()
    dev = load(data_dir / "tickets_dev.jsonl")
    ev = load(data_dir / "tickets_eval.jsonl")
    allrows = dev + ev

    # ---------------------------------------------------------------- 1. schema
    ids = Counter(r.get("id") for r in allrows)
    rep.check(all(c == 1 for c in ids.values()), "ids are not unique")
    for r in allrows:
        rid = r.get("id", "?")
        missing = [f for f in REQUIRED if f not in r]
        rep.check(not missing, f"{rid}: missing fields {missing}")
        if missing:
            continue
        rep.check(r["language"] in LANGUAGES, f"{rid}: bad language {r['language']!r}")
        rep.check(r["script"] in SCRIPTS, f"{rid}: bad script {r['script']!r}")
        rep.check(r["category"] in CATEGORIES, f"{rid}: bad category {r['category']!r}")
        rep.check(r["urgency"] in URGENCIES, f"{rid}: bad urgency {r['urgency']!r}")
        rep.check(r["expected_queue"] in QUEUES, f"{rid}: bad queue {r['expected_queue']!r}")
        rep.check(r["style"] in STYLES, f"{rid}: bad style {r['style']!r}")
        rep.check(bool(r["subject"].strip()) and bool(r["message"].strip()),
                  f"{rid}: empty subject or message")
        rep.check(bool(r["explanation"].strip()), f"{rid}: empty explanation")
    rep.check(all(r["split"] == "dev" for r in dev), "tickets_dev.jsonl contains non-dev rows")
    rep.check(all(r["split"] == "eval" for r in ev), "tickets_eval.jsonl contains non-eval rows")

    # ----------------------------------------------------------- 2. consistency
    for r in allrows:
        rid = r["id"]
        text = f"{r['subject']} {r['message']}"
        dev_s, ben_s, lat_s, total = script_shares(text)
        label = r["script"]
        if label == "devanagari":
            rep.check(dev_s >= 0.8, f"{rid}: labelled devanagari but only {dev_s:.0%} Devanagari")
        elif label == "bengali":
            rep.check(ben_s >= 0.8, f"{rid}: labelled bengali but only {ben_s:.0%} Bengali")
        elif label == "latin":
            rep.check(dev_s == 0 and ben_s == 0 and total > 0,
                      f"{rid}: labelled latin but contains native script or no letters")
        elif label == "mixed":
            present = sum(1 for s in (dev_s, ben_s, lat_s) if s >= 0.15)
            rep.check(present >= 2, f"{rid}: labelled mixed but one script dominates")
        elif label == "unknown":
            rep.check(total == 0, f"{rid}: labelled unknown script but contains letters")
        rep.check(label in LANG_SCRIPT[r["language"]],
                  f"{rid}: script {label} does not fit language {r['language']}")
        expected_q = "triage" if r["is_ambiguous"] else r["category"]
        rep.check(r["expected_queue"] == expected_q,
                  f"{rid}: queue {r['expected_queue']} should be {expected_q}")
        if r["category"] == "security" and not r["is_ambiguous"]:
            rep.check(r["expected_queue"] == "security", f"{rid}: security ticket not in security queue")
        if r["is_ambiguous"]:
            rep.check(r["category"] == "other", f"{rid}: ambiguous rows use category 'other'")
        if r["language"] == "mixed":
            rep.check(r["style"] == "mixed", f"{rid}: mixed language but style {r['style']}")

    # ------------------------------------------------------------- 3. coverage
    rep.check(len(allrows) >= MIN_TOTAL, f"only {len(allrows)} rows, need {MIN_TOTAL}")
    by_lang = Counter(r["language"] for r in allrows)
    for lang in CORE_LANGUAGES:
        rep.check(by_lang[lang] >= MIN_PER_CORE_LANGUAGE,
                  f"language {lang} has only {by_lang[lang]} rows")
    counts = [by_lang[l] for l in CORE_LANGUAGES if by_lang[l]]
    if counts:
        rep.check(max(counts) / min(counts) <= MAX_LANGUAGE_IMBALANCE,
                  f"core languages are unbalanced: {dict(by_lang)}")
    rep.check(by_lang["mixed"] > 0 and by_lang["unknown"] > 0, "need mixed and unknown language rows")
    for split_name, rows in (("dev", dev), ("eval", ev)):
        cats = {r["category"] for r in rows}
        urg = {r["urgency"] for r in rows}
        langs = {r["language"] for r in rows}
        rep.check(cats == set(CATEGORIES), f"{split_name}: missing categories {set(CATEGORIES) - cats}")
        rep.check(urg == set(URGENCIES), f"{split_name}: missing urgencies {set(URGENCIES) - urg}")
        rep.check(set(CORE_LANGUAGES) <= langs, f"{split_name}: missing core languages")
        rep.check(any(r["is_ambiguous"] for r in rows), f"{split_name}: no ambiguous rows")
        rep.check(any(r["category"] == "security" and r["urgency"] == "urgent" for r in rows),
                  f"{split_name}: no urgent security rows")
        rep.check(len(rows) >= 150, f"{split_name}: only {len(rows)} rows")
    words = [len(r["message"].split()) for r in allrows]
    rep.check(sum(w <= 6 for w in words) >= 30, "not enough short messages (<= 6 words)")
    rep.check(sum(w >= 35 for w in words) >= 30, "not enough long messages (>= 35 words)")
    styles = Counter(r["style"] for r in allrows)
    for s in STYLES:
        rep.check(styles[s] > 0, f"style {s} not present")
    rep.check(len({r["concept_id"] for r in allrows if not r["is_ambiguous"]}) >= 50,
              "fewer than 50 distinct issue concepts")

    # no exact duplicates
    keys = Counter((_norm(r["subject"]), _norm(r["message"])) for r in allrows)
    dup = [k for k, c in keys.items() if c > 1]
    rep.check(not dup, f"{len(dup)} duplicate subject+message pairs, e.g. {dup[:1]}")
    msgs = Counter(_norm(r["message"]) for r in allrows)
    rep.check(sum(c - 1 for c in msgs.values() if c > 1) <= 3,
              "too many duplicate messages")

    # --------------------------------------------------------------- 4. leakage
    dev_concepts = {r["concept_id"] for r in dev}
    eval_concepts = {r["concept_id"] for r in ev}
    rep.check(not (dev_concepts & eval_concepts),
              f"concepts in BOTH splits: {sorted(dev_concepts & eval_concepts)[:3]}")
    dev_msgs = {_norm(r["message"]) for r in dev}
    rep.check(not any(_norm(r["message"]) in dev_msgs for r in ev),
              "an eval message also appears in dev")
    dev_first = {_norm(_first_sentence(r["message"])) for r in dev if not r["is_ambiguous"]}
    leaked = [r["id"] for r in ev if not r["is_ambiguous"]
              and _norm(_first_sentence(r["message"])) in dev_first]
    rep.check(not leaked, f"eval rows share a first sentence with dev: {leaked[:3]}")

    # manifest hashes (detects an accidentally edited eval file)
    manifest_path = data_dir / "dataset_manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for name, expected in manifest.get("sha256", {}).items():
            actual = hashlib.sha256((data_dir / name).read_bytes()).hexdigest()
            rep.check(actual == expected,
                      f"{name} was modified after generation (hash mismatch); regenerate or restore it")
    else:
        rep.check(False, "dataset_manifest.json is missing")

    if verbose:
        print_summary(dev, ev, rep)
    return rep


def print_summary(dev: List[Dict], ev: List[Dict], rep: Report) -> None:
    allrows = dev + ev
    print(f"Rows: {len(allrows)} total ({len(dev)} dev, {len(ev)} eval)")
    for title, field in (("Language", "language"), ("Script", "script"), ("Category", "category"),
                         ("Urgency", "urgency"), ("Queue", "expected_queue"), ("Style", "style")):
        c_dev, c_ev = Counter(r[field] for r in dev), Counter(r[field] for r in ev)
        parts = [f"{k}={c_dev[k]}/{c_ev[k]}" for k in sorted(set(c_dev) | set(c_ev))]
        print(f"  {title:9s} (dev/eval): " + "  ".join(parts))
    words = sorted(len(r["message"].split()) for r in allrows)
    print(f"  Message length (words): min {words[0]}, median {words[len(words) // 2]}, max {words[-1]}")
    print(f"Checks run: {rep.checks}")
    if rep.ok:
        print("RESULT: PASS - all checks passed")
    else:
        print(f"RESULT: FAIL - {len(rep.failures)} problem(s):")
        for f in rep.failures[:40]:
            print("  -", f)
        if len(rep.failures) > 40:
            print(f"  ... and {len(rep.failures) - 40} more")


def main() -> int:
    try:
        rep = validate(verbose=True)
    except FileNotFoundError as exc:
        print(f"Missing file: {exc.filename}. Run: python -m scripts.generate_dataset")
        return 1
    return 0 if rep.ok else 1


if __name__ == "__main__":
    sys.exit(main())
