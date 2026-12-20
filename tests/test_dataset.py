"""Tests for the synthetic dataset: generation, quality and leakage."""
import json
import shutil
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import generate_dataset as gen  # noqa: E402
from scripts import validate_dataset as val  # noqa: E402
from scripts.dataset_content import CONCEPTS  # noqa: E402

DATA = ROOT / "data"


@pytest.fixture(scope="module")
def rows():
    return val.load(DATA / "tickets_dev.jsonl") + val.load(DATA / "tickets_eval.jsonl")


def test_committed_dataset_passes_validation():
    report = val.validate(DATA)
    assert report.ok, report.failures[:5]


def test_at_least_600_records(rows):
    assert len(rows) >= 600


def test_all_core_languages_have_100_plus(rows):
    counts = Counter(r["language"] for r in rows)
    for lang in val.CORE_LANGUAGES:
        assert counts[lang] >= 100, (lang, counts[lang])


def test_all_categories_and_urgencies_present(rows):
    assert {r["category"] for r in rows} == set(val.CATEGORIES)
    assert {r["urgency"] for r in rows} == set(val.URGENCIES)


def test_generation_is_reproducible_for_same_seed():
    assert gen.build_dataset(gen.SEED) == gen.build_dataset(gen.SEED)


def test_different_seed_changes_the_data():
    assert gen.build_dataset(1) != gen.build_dataset(2)


def test_committed_files_match_generator_output(tmp_path):
    """data/ must be exactly what `python -m scripts.generate_dataset` produces."""
    gen.write_dataset(gen.build_dataset(gen.SEED), tmp_path, gen.SEED)
    for name in ("tickets_dev.jsonl", "tickets_eval.jsonl"):
        assert (tmp_path / name).read_bytes() == (DATA / name).read_bytes(), name


def test_eval_concepts_are_disjoint_from_dev(rows):
    dev = {r["concept_id"] for r in rows if r["split"] == "dev"}
    ev = {r["concept_id"] for r in rows if r["split"] == "eval"}
    assert dev and ev and not (dev & ev)


def test_eval_split_is_a_meaningful_share():
    dev = sum(c["split"] == "dev" for c in CONCEPTS)
    ev = sum(c["split"] == "eval" for c in CONCEPTS)
    assert ev >= 15 and 0.2 <= ev / (dev + ev) <= 0.45


def test_security_tickets_always_expect_security_queue(rows):
    sec = [r for r in rows if r["category"] == "security" and not r["is_ambiguous"]]
    assert sec and all(r["expected_queue"] == "security" for r in sec)
    urgent = [r for r in sec if r["urgency"] == "urgent"]
    assert len(urgent) >= 20


def test_ambiguous_rows_go_to_triage(rows):
    amb = [r for r in rows if r["is_ambiguous"]]
    assert len(amb) >= 40 and all(r["expected_queue"] == "triage" for r in amb)


def test_dataset_has_short_long_mixed_and_typo_styles(rows):
    styles = Counter(r["style"] for r in rows)
    for s in ("minimal", "short", "standard", "long", "informal", "mixed", "ambiguous"):
        assert styles[s] > 0
    assert any(len(r["message"].split()) <= 3 for r in rows)
    assert any(len(r["message"].split()) >= 50 for r in rows)


def test_classifier_code_never_reads_the_eval_file():
    """The app package must not reference the held-out file."""
    app_dir = ROOT / "app"
    if not app_dir.exists():
        pytest.skip("no app/ directory in this checkout")
    offenders = [str(p.relative_to(ROOT)) for p in app_dir.rglob("*.py")
                 if "tickets_eval" in p.read_text(encoding="utf-8", errors="ignore")]
    assert not offenders, offenders


# ---- the validator must actually catch problems (negative tests) ----------
@pytest.fixture
def data_copy(tmp_path):
    for name in ("tickets_dev.jsonl", "tickets_eval.jsonl", "dataset_manifest.json"):
        shutil.copy(DATA / name, tmp_path / name)
    return tmp_path


def _rewrite(path, mutate):
    rows = val.load(path)
    mutate(rows)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                    encoding="utf-8")


def test_validator_detects_concept_leakage(data_copy):
    dev_first = val.load(data_copy / "tickets_dev.jsonl")[0]["concept_id"]

    def leak(rows):
        rows[0]["concept_id"] = dev_first
    _rewrite(data_copy / "tickets_eval.jsonl", leak)
    report = val.validate(data_copy)
    assert any("BOTH splits" in f for f in report.failures)


def test_validator_detects_wrong_script_label(data_copy):
    def corrupt(rows):
        row = next(r for r in rows if r["script"] == "devanagari")
        row["script"] = "latin"
    _rewrite(data_copy / "tickets_dev.jsonl", corrupt)
    report = val.validate(data_copy)
    assert not report.ok


def test_validator_detects_wrong_queue(data_copy):
    def corrupt(rows):
        row = next(r for r in rows if r["category"] == "security" and not r["is_ambiguous"])
        row["expected_queue"] = "billing"
    _rewrite(data_copy / "tickets_dev.jsonl", corrupt)
    report = val.validate(data_copy)
    assert any("security" in f for f in report.failures)


def test_validator_detects_edited_eval_file_via_hash(data_copy):
    def edit(rows):
        rows[0]["urgency"] = "low" if rows[0]["urgency"] != "low" else "high"
    _rewrite(data_copy / "tickets_eval.jsonl", edit)
    report = val.validate(data_copy)
    assert any("hash mismatch" in f for f in report.failures)
