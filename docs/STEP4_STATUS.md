## Step 4 - Dataset (add this to the bottom of BUILD_STATUS.md)

**Completed**
- 58 hand-written issue concepts x 5 languages (`scripts/dataset_content.py`)
- Generator with fixed seed 20260101 (`python -m scripts.generate_dataset`)
- Validator (`python -m scripts.validate_dataset`) and `tests/test_dataset.py`
- 769 labelled tickets: 499 dev (38 concepts) + 270 held-out eval (20 concepts)

**Test results (sandbox, Python 3.13)**
- Validator: PASS (9,543 checks). pytest tests/test_dataset.py: 16 passed, 1 skipped
  (the skipped test scans `app/`, which did not exist in the sandbox).
- Windows run: pending (user to confirm).

**Known limitations**
- Synthetic, single-author data; accuracy on it will overestimate real-world accuracy.
- Not yet used to evaluate the language detector (that is Step 5).

**Next action**
- Step 5: per-language evaluation script for language detection, run on dev first;
  eval only for final numbers.
