"""Tests for the language-evaluation metrics (uses a fake detector, not the real one)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.evaluate_language import evaluate  # noqa: E402


def _row(i, lang, script="latin", style="standard"):
    return {"id": f"R{i}", "style": style, "subject": "s", "message": f"m{i}",
            "language": lang, "script": script}


def test_accuracy_and_confusion_are_computed_correctly():
    rows = [_row(1, "english"), _row(2, "english"), _row(3, "hinglish"), _row(4, "hinglish")]
    preds = {"s\nm1": "english", "s\nm2": "hinglish", "s\nm3": "hinglish", "s\nm4": "hinglish"}
    m = evaluate(rows, lambda t: {"language": preds[t], "script": "latin", "confidence": 0.9})
    assert m["overall_language_accuracy"] == 0.75
    assert m["by_language"]["english"]["language_accuracy"] == 0.5
    assert m["by_language"]["hinglish"]["language_accuracy"] == 1.0
    assert m["confusion"]["english"] == {"english": 1, "hinglish": 1}
    assert len(m["errors"]) == 1 and m["errors"][0]["id"] == "R2"


def test_script_accuracy_is_separate_from_language_accuracy():
    rows = [_row(1, "hindi", "devanagari")]
    m = evaluate(rows, lambda t: {"language": "hinglish", "script": "devanagari"})
    assert m["overall_language_accuracy"] == 0.0
    assert m["overall_script_accuracy"] == 1.0


def test_message_only_flag_drops_the_subject():
    seen = []
    evaluate([_row(1, "english")], lambda t: seen.append(t) or {"language": "english", "script": "latin"},
             message_only=True)
    assert seen == ["m1"]
