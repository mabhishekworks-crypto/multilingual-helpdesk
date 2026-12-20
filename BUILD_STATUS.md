# Build status

Last updated: 2026-12-20. This file records only what has been verified on the author's machine.

## Acceptance criteria (Cehpoint brief)

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Install from README in under 15 minutes | Met | Clean folder, 5 min 15 s |
| 2 | Run end to end | Met | Ticket submitted, signed in, opened |
| 3 | Use the 600 labelled sample tickets | Met | 769 tickets generated and validated (`RESULT: PASS`). Loaded with `python -m scripts.load_samples`: 769 created, 0 failed. Re-running creates none (idempotent). |
| 4 | Submit new tickets not in the sample set | Met | Reported working |
| 5 | Hindi, Bangla, English, romanised | Met | Bangla confirmed; others reported working |
| 6 | See language, category, urgency | Met | Confirmation page |
| 7 | Tickets routed into queues | Met | Queue counts |
| 8 | Low-confidence tickets to Triage | Met | Vague ticket to Triage |
| 9 | Hacked-account or ransomware urgent, to Security | Partly | Met for tested wordings. Unfamiliar wording missed: 12 of 17 critical on a fresh test set. Disclosed in README. |
| 10 | Agent reroutes a ticket | Met | Reroute to Billing |
| 11 | Reroute shown in history | Met | History table |
| 12 | Corrections shown in reports | Met | Reports page |
| 13 | Editable reply draft in customer's language | Met | Bangla draft, edited, sent |
| 14 | No paid API key needed | Met | Clean install, no key |

## Tests
- `pytest -q`: 406 passed (Windows, Python 3.14).
- `python -m scripts.validate_dataset`: RESULT: PASS, 9,543 checks.

## Measured results (see README section 14 and docs/CLASSIFIER_EVALUATION.md)
- Language detection, held-out, core languages: 99.6%.
- Category, held-out: 54.1% (v1), 54.2% (v3), 56.7% (v4).
- Critical security, held-out fresh set: 12 of 17 missed.
- Security recall on the semantic test set: keyword 29.3%, hybrid 65.9%. No false escalations.

## Features built
- Public form, JSON import, unique ticket numbers, confirmation page.
- Language detection, classification, routing, triage, editable rules with preview.
- Agent workspace: dashboard, queues, ticket page, notes, status, reroute, corrections, assignment, SLA timers.
- Reply drafting: local templates in five languages; optional OpenAI-compatible endpoint.
- Login with admin and agent roles; audit trail.
- Reports: volumes, response times, corrections, routing accuracy, accuracy by language (held-out and dev).
- Optional semantic layer (all-MiniLM-L6-v2, local) with hybrid decision; critical threshold 0.55, frozen.

## Known limitations
- Classification on unseen wording: about 54–57%.
- Critical security on unfamiliar wording is not reliably caught.
- Semantic layer is English only.
- Hindi and Bangla wording and reply templates not reviewed by a native speaker.
- Dev accuracy figures are tuned and must not be quoted as performance.
- SLA hours and triage threshold are set in `.env`, not in the browser.
- No CSRF tokens, no rate limiting, no Docker files, no browser-based staff management.
- "Sent" means saved in the ticket thread; no email is sent.

## Open items
- Demo video: not yet recorded. Use DEMO_SCRIPT.md.

## Next action
Record the demo using DEMO_SCRIPT.md, after a practice run.
