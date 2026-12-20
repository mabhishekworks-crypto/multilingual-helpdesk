"""Reproducible generator for the labelled helpdesk dataset.

Run from the project root:

    python -m scripts.generate_dataset

Outputs (in data/):
    tickets_dev.jsonl        development data - the ONLY file classifier rules
                             and word lists may be tuned on
    tickets_eval.jsonl       held-out evaluation data (concepts never seen in dev)
    tickets_all.csv          both splits in one spreadsheet-friendly file
    dataset_manifest.json    seed, counts and SHA-256 hashes of the files

How variety is produced (so the 600+ rows are not copies with new numbers):
  * 58 hand-written issue concepts x 5 languages (scripts/dataset_content.py)
  * each concept/language is rendered in 2-3 DIFFERENT styles:
        minimal  - title-like text plus "please help"
        short    - first sentence only, no greeting
        standard - greeting + complaint + closing (+ optional order reference)
        long     - adds background sentences and a signature
        informal - lower case, typos and texting shortcuts (Latin script)
                   / stripped punctuation (native scripts)
  * one mixed-language message per concept (Hindi+English, Bangla+English,
    Hinglish+Banglish, Hindi+Bangla)
  * hand-written ambiguous / too-short messages that belong in triage
The split between dev and eval is by CONCEPT, so no issue appears in both.
"""
from __future__ import annotations

import csv
import hashlib
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional

from scripts.dataset_content import AMBIGUOUS, CONCEPTS, POOLS, SHORTCUTS

SEED = 20260101
GENERATOR_VERSION = "1.0"

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"

# language key -> (language label, script label)
LANG_INFO = {
    "en": ("english", "latin"),
    "hi": ("hindi", "devanagari"),
    "bn": ("bangla", "bengali"),
    "hg": ("hinglish", "latin"),
    "bg": ("banglish", "latin"),
}
LATIN_KEYS = {"en", "hg", "bg"}
STYLES = ["minimal", "short", "standard", "long", "informal"]
CATEGORY_QUEUE = {c: c for c in ["billing", "technical", "security", "account", "other"]}

# Order of mixed-language kinds; cycled over shuffled concepts.
MIXED_KINDS = ["hi_en", "bn_en", "hg_bg", "hi_en", "bn_en", "hi_bn"]
MIXED_PARTS = {
    "hi_en": ("hi", "en"), "bn_en": ("bn", "en"),
    "hg_bg": ("hg", "bg"), "hi_bn": ("hi", "bn"),
}

FIELDS = ["id", "split", "concept_id", "style", "subject", "message", "language",
          "script", "category", "urgency", "expected_queue", "is_ambiguous", "explanation"]

_SENT_SPLIT = re.compile(r"(?<=[.।?!])\s+")


# ----------------------------------------------------------------- text helpers
def first_sentence(text: str) -> str:
    return _SENT_SPLIT.split(text.strip())[0]


def _mutate_word(word: str, rng: random.Random) -> str:
    """Introduce one realistic typo into a Latin word."""
    letters = [i for i, ch in enumerate(word) if ch.isalpha()]
    if len(letters) < 5:
        return word
    op = rng.choice(["swap", "drop_vowel", "double"])
    if op == "swap":
        i = rng.choice(letters[1:-2])
        if word[i + 1].isalpha():
            return word[:i] + word[i + 1] + word[i] + word[i + 2:]
    elif op == "drop_vowel":
        vowels = [i for i in letters[1:] if word[i].lower() in "aeiou"]
        if vowels:
            i = rng.choice(vowels)
            return word[:i] + word[i + 1:]
    i = rng.choice(letters[1:])
    return word[:i] + word[i] + word[i:]


def make_informal_latin(text: str, key: str, rng: random.Random) -> str:
    """Lower-case, drop most punctuation, apply shortcuts and typos."""
    text = text.lower().replace(".", "" if rng.random() < 0.6 else " ").replace(",", "")
    shortcuts = SHORTCUTS.get(key, {})
    out = []
    for token in text.split():
        bare = token.strip("?!")
        if bare in shortcuts and rng.random() < 0.7:
            token = token.replace(bare, shortcuts[bare])
        elif len(bare) >= 5 and rng.random() < 0.16:
            token = token.replace(bare, _mutate_word(bare, rng))
        out.append(token)
    return " ".join(out).strip()


def make_informal_native(text: str, key: str, add_help: bool) -> str:
    """Native scripts: strip sentence punctuation, optionally add a casual ending."""
    text = re.sub(r"[।.,]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return f"{text} {POOLS[key]['help']}" if add_help else text


def lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


# --------------------------------------------------------------------- renderers
def render(concept: Dict, key: str, style: str, rng: random.Random) -> Dict[str, str]:
    subject, core = concept["text"][key]
    pool = POOLS[key]
    latin = key in LATIN_KEYS
    ref = ""
    if latin and concept["category"] != "other" and rng.random() < 0.3:
        ref = rng.choice([f"Ref: ORD-{rng.randint(10000, 99999)}",
                          f"Ticket ref {rng.randint(1000, 9999)}"])

    if style == "minimal":
        head = lower_first(subject) if latin else subject
        message = f"{head} {pool['help']}"
        if latin and rng.random() < 0.5:
            message = message.replace("?", "")
    elif style == "short":
        message = first_sentence(core)
    elif style == "standard":
        greeting, closing = rng.choice(pool["greetings"]), rng.choice(pool["closings"])
        sep = "\n" if rng.random() < 0.5 else " "
        message = f"{greeting}{sep}{core}"
        if ref:
            message += f" {ref}."
        message += f" {closing}"
    elif style == "long":
        greeting = rng.choice(pool["greetings"])
        closings = rng.sample(pool["closings"], 2)
        if concept["fillers"]:
            body = " ".join([core] + rng.sample(pool["fillers"], 2))
        else:
            body = core
        message = f"{greeting}\n{body}"
        if ref:
            message += f" {ref}."
        message += f" {closings[0]} {closings[1]}\n{pool['signoff']}\n{rng.choice(pool['names'])}"
    elif style == "informal":
        message = (make_informal_latin(core, key, rng) if latin
                   else make_informal_native(core, key, concept["fillers"]))
        if latin:
            subject = make_informal_latin(subject, key, rng)
    else:  # pragma: no cover
        raise ValueError(style)
    return {"subject": subject, "message": message}


def pick_styles(seed: int, concept_id: str, key: str) -> List[str]:
    """Candidate styles for one concept/language, best-first.

    The first 2 (or 3, with probability 0.3) are used; the rest are spares that
    build_dataset falls back to if a style renders to text that already exists.
    """
    rng = random.Random(f"{seed}|styles|{concept_id}|{key}")
    order = rng.sample(STYLES, len(STYLES))
    return order


def styles_wanted(seed: int, concept_id: str, key: str) -> int:
    rng = random.Random(f"{seed}|count|{concept_id}|{key}")
    return 3 if rng.random() < 0.3 else 2


def _fingerprint(subject: str, message: str) -> str:
    def n(t: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", t.lower())).strip()
    return n(subject) + "|" + n(message)


# ----------------------------------------------------------------- mixed language
def _script_share(text: str):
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
    total = max(dev + ben + lat, 1)
    return dev / total, ben / total, lat / total


def build_mixed(concept: Dict, kind: str, rng: random.Random) -> Optional[Dict[str, str]]:
    a, b = MIXED_PARTS[kind]
    parts = [(a, concept["text"][a]), (b, concept["text"][b])]
    rng.shuffle(parts)
    message = (" " if rng.random() < 0.5 else "\n").join(p[1][1] for p in parts)
    shares = _script_share(message)
    if kind == "hg_bg":
        script = "latin"
    else:
        script = "mixed"
        # Reject if one script dominates (would not really be mixed-script).
        if sum(1 for s in shares if s >= 0.2) < 2:
            return None
    return {"subject": parts[0][1][0], "message": message, "script": script}


# -------------------------------------------------------------------- orchestration
def _record(split: str, concept_id: str, style: str, subject: str, message: str,
            language: str, script: str, category: str, urgency: str,
            explanation: str, ambiguous: bool) -> Dict:
    return {
        "id": "", "split": split, "concept_id": concept_id, "style": style,
        "subject": subject.strip(), "message": message.strip(),
        "language": language, "script": script, "category": category,
        "urgency": urgency,
        "expected_queue": "triage" if ambiguous else CATEGORY_QUEUE[category],
        "is_ambiguous": ambiguous, "explanation": explanation,
    }


def build_dataset(seed: int = SEED) -> List[Dict]:
    """Build all records (ids assigned, deterministic for a given seed)."""
    records: List[Dict] = []
    seen = set()
    for concept in CONCEPTS:
        for key, (language, script) in LANG_INFO.items():
            wanted = styles_wanted(seed, concept["id"], key)
            made = 0
            for style in pick_styles(seed, concept["id"], key):
                if made == wanted:
                    break
                # "please help" makes no sense for thanks, suggestions, enquiries
                if style == "minimal" and not concept["fillers"]:
                    continue
                rng = random.Random(f"{seed}|render|{concept['id']}|{key}|{style}")
                parts = render(concept, key, style, rng)
                fp = _fingerprint(parts["subject"], parts["message"])
                if fp in seen:      # e.g. "short" and "informal" can coincide
                    continue
                seen.add(fp)
                made += 1
                records.append(_record(
                    concept["split"], concept["id"], style, parts["subject"],
                    parts["message"], language, script, concept["category"],
                    concept["urgency"], concept["explanation"], False))

    # one mixed-language message per concept
    order = list(CONCEPTS)
    random.Random(f"{seed}|mixed-order").shuffle(order)
    for i, concept in enumerate(order):
        for attempt in range(len(MIXED_KINDS)):
            kind = MIXED_KINDS[(i + attempt) % len(MIXED_KINDS)]
            rng = random.Random(f"{seed}|mixed|{concept['id']}|{kind}")
            built = build_mixed(concept, kind, rng)
            if built:
                break
        else:
            raise RuntimeError(f"could not build a mixed message for {concept['id']}")
        a, b = MIXED_PARTS[kind]
        records.append(_record(
            concept["split"], concept["id"], "mixed", built["subject"], built["message"],
            "mixed", built["script"], concept["category"], concept["urgency"],
            f"{concept['explanation']} (mixed-language: {LANG_INFO[a][0]} + {LANG_INFO[b][0]})",
            False))

    for n, (subject, message, language, script, urgency, expl, split) in enumerate(AMBIGUOUS):
        records.append(_record(
            split, f"ambiguous_{n:02d}", "ambiguous", subject, message, language,
            script, "other", urgency, f"Ambiguous: {expl}", True))

    # stable ids: shuffle with a fixed seed so rows are not grouped by concept
    for split, prefix in (("dev", "DEV"), ("eval", "EVAL")):
        rows = [r for r in records if r["split"] == split]
        random.Random(f"{seed}|order|{split}").shuffle(rows)
        for n, row in enumerate(rows, start=1):
            row["id"] = f"{prefix}-{n:04d}"
    records.sort(key=lambda r: (r["split"] != "dev", r["id"]))
    return records


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_dataset(records: List[Dict], data_dir: Path = DATA_DIR, seed: int = SEED) -> Dict:
    data_dir.mkdir(parents=True, exist_ok=True)
    files = {}
    for split in ("dev", "eval"):
        path = data_dir / f"tickets_{split}.jsonl"
        with path.open("w", encoding="utf-8", newline="\n") as fh:
            for row in (r for r in records if r["split"] == split):
                fh.write(json.dumps({k: row[k] for k in FIELDS}, ensure_ascii=False) + "\n")
        files[path.name] = _sha256(path)

    csv_path = data_dir / "tickets_all.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as fh:  # BOM: Excel on Windows
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        for row in records:
            writer.writerow({k: row[k] for k in FIELDS})

    def count(rows, field):
        return dict(sorted(Counter(r[field] for r in rows).items()))

    manifest = {
        "generator_version": GENERATOR_VERSION,
        "seed": seed,
        "total_records": len(records),
        "concepts": {"dev": sum(c["split"] == "dev" for c in CONCEPTS),
                     "eval": sum(c["split"] == "eval" for c in CONCEPTS)},
        "sha256": files,
        "counts": {},
    }
    for split in ("dev", "eval"):
        rows = [r for r in records if r["split"] == split]
        manifest["counts"][split] = {
            "total": len(rows),
            "language": count(rows, "language"), "script": count(rows, "script"),
            "category": count(rows, "category"), "urgency": count(rows, "urgency"),
            "expected_queue": count(rows, "expected_queue"), "style": count(rows, "style"),
        }
    (data_dir / "dataset_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    records = build_dataset(SEED)
    manifest = write_dataset(records, DATA_DIR, SEED)
    print(f"Wrote {manifest['total_records']} records to {DATA_DIR}")
    for split in ("dev", "eval"):
        c = manifest["counts"][split]
        print(f"  {split:4s}: {c['total']:4d} rows | languages {c['language']}")
    print("Next: python -m scripts.validate_dataset")
    return 0


if __name__ == "__main__":
    sys.exit(main())
