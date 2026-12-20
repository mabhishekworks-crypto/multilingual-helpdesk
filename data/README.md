# Synthetic ticket dataset

All tickets here are **synthetic**: written by hand as issue "concepts" and
expanded by a seeded script. No real customer data is included.

| File | Purpose |
|------|---------|
| `tickets_dev.jsonl` | Development data. The only file you may read while building or tuning the classifier, word lists and routing thresholds. |
| `tickets_eval.jsonl` | Held-out evaluation data. Use it only to *measure*. Never tune on it. |
| `tickets_all.csv` | Both splits in one file (UTF-8 with BOM so Excel on Windows shows Hindi/Bangla correctly). |
| `dataset_manifest.json` | Seed, counts and SHA-256 hashes. The validator uses the hashes to detect accidental edits. |

Regenerate: `python -m scripts.generate_dataset`  
Validate: `python -m scripts.validate_dataset`

## Columns

`id`, `split`, `concept_id`, `style`, `subject`, `message`, `language`,
`script`, `category`, `urgency`, `expected_queue`, `is_ambiguous`, `explanation`

* language: `english | hindi | bangla | hinglish | banglish | mixed | unknown`
* script: `latin | devanagari | bengali | mixed | unknown`
* category: `billing | technical | security | account | other`
* urgency: `low | medium | high | urgent`
* expected_queue: the category's queue, or `triage` for ambiguous rows

## How the split prevents leakage

The split is by **issue concept**, not by row. 38 concepts are dev-only and 20
are eval-only, and each concept exists in all five languages. So "charged twice
this month" appears only in dev, in every language, and "card keeps getting
declined" appears only in eval. A classifier that memorised dev wording cannot
score well on eval unless it generalises. The validator fails if any concept,
message or first sentence appears in both splits.

## Ambiguous rows

Short or vague messages ("help", "kuch kaam nahi kar raha", "paise de diye par
andar nahi ja pa raha") have `is_ambiguous = true`, category `other` (meaning
"not determinable") and expected queue `triage`. Exclude them when computing
category accuracy; include them when measuring queue/triage accuracy.
Language is `unknown` only when a human reader could not tell either (for
example the single word "help").

## Limitations (be upfront about these in the interview)

* The data is synthetic and written by one author, so it is cleaner and more
  repetitive than real customer text. Accuracy here will overestimate accuracy
  on real tickets.
* Each concept has one core sentence per language; styles change the wrapper,
  length, typos and punctuation, not the underlying vocabulary. The held-out
  split tests new *issues*, but not new *writers*.
* Romanised spelling is far more varied in reality (for example "nahi", "nahin",
  "nhi", "nai") than the typo generator reproduces.
* Labels (especially urgency) are judgement calls by the author, not
  independent annotation.
* Mixed-language messages are built by joining two single-language cores, which
  is simpler than real code-switching inside one sentence.
