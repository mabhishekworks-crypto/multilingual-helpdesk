# Classifier evaluation: what was measured, and how far to trust it

This document is the record of every classification accuracy figure produced so far,
including the ones that look good and the ones that don't. Read this before quoting any number.

## The short version

The rule-based classifier performs at about **54% category accuracy on unseen tickets**.
The 99% figure on the dev split is a tuned figure, not a measure of real performance.
Critical security tickets (hacked account, ransomware, unauthorised access, stolen
credentials) are **not reliably caught on unseen wording**: 5 of 10 were missed in the
most recent clean test.

## Every number, and what it means

| Split | Size | Result | Clean? | How to read it |
|---|---|---|---|---|
| Dev (`tickets_dev.jsonl`) | 499 | 99.4% category, 0 of 47 critical missed | **No** | Rules were written and fixed by looking at these tickets. Use only as a regression check. |
| Probe v2 (written by the author, used for tuning) | 134 | 75.4% before fixes, 89.6% after | **No** | Fixes were chosen by reading its failures. The gain is optimistic. |
| Held-out v1 (`tickets_eval.jsonl`) | 270 | 54.1% category, 8 of 24 critical missed | Yes, but seen | Run once before any fixes. The author opened the file that generated it, and aggregate counts were reviewed afterwards. |
| Held-out v3 (fresh, written after the classifier was frozen) | 120 | 54.2% category, 5 of 10 critical missed | Yes, run once | The single clean measurement of the current classifier. |

Language detection is measured separately: 99.6% on the five core languages (held-out v1,
run once). That result is for language detection only, not for classification.

## Method, and what went wrong with it

1. Each rule set was written and then judged on dev. Dev accuracy rose to 99%, which
   reflects tuning rather than generalisation.
2. Fresh sets were written to check generalisation. The first fresh set (probe v2) was
   then used to choose more fixes, so it stopped being a clean test.
3. Held-out v1 was measured once before any fixes. Since then the author has reviewed its
   aggregate counts and the file that generated it. Treat its number as the first honest
   figure, with that caveat stated.
4. Held-out v3 was written after the classifier was frozen and run once. It is the most
   honest measurement, and it confirmed that the fixes from step 2 did not generalise.

The failure is methodological: keyword rules were extended to fit the examples we could
see, and each new example set exposed a new gap.

## Why the classifier is weak on unseen wording

- Rules are keyword lists. They match the wording the author thought of, not the meaning.
- Many real tickets describe a symptom or a risk in words no rule covers.
- Hindi is the weakest language (37.5% on held-out v3). Hindi vocabulary was written by
  one author without native-speaker review.
- Security and technical are the weakest categories (about 32% each on held-out v3).

## Limitations that apply to every number here

- All datasets were written by one author, in the same style. Real customer messages
  will likely score lower.
- Hindi and Bangla wording has not been reviewed by a native speaker.
- The held-out sets are small. Per-language figures are based on 24 to 50 tickets, so a
  few tickets change them by several points.
- The critical-security count is the most important figure. It is a count of 10, not a
  percentage, and one ticket changes it by 10 points.

## What this means for the product

- The safety design must not depend on the classifier getting the category right. The
  intended safety net is: any ticket with security-related words that is not confidently
  classified should be sent to the Security queue, not Triage. This is **not yet
  implemented** in the routing engine.
- The queue accuracy of about 43% on held-out v3 should not be presented as the system's
  performance. It is the performance of the keyword-only approach.

## Options not yet tried

- A small multilingual sentence model scoring each ticket against category descriptions,
  with the deterministic critical-security rules kept as the override. Would need a model
  download and native-speaker checks on Hindi and Bangla. Needs a new held-out set, written
  before building, and run once.
- An optional LLM classifier behind the same safety net. Needs an API key, so it can only
  be a fallback, not the main path.

## Next measurement rules

- Any new held-out set must be written before the approach is built, and run once.
- A set that has been looked at, or used to choose fixes, is no longer held-out.
- Results are reported as measured, including when they are worse than before.
