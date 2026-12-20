## Step 6 - Classifier (category, urgency, confidence, explanation)

Files: app/services/classification.py, scripts/evaluate_classification.py, tests/test_classification.py

How it works
1. Critical security rules (hacked account, ransomware, unauthorised access, stolen credentials)
   force category=security, urgency=urgent, confidence 0.97. Nothing later can downgrade them.
   Only a narrow worry-before-hack-word phrasing ("worried someone may hack") is exempt, and
   only if no past-tense incident wording is present.
2. Category = weighted keyword evidence in 5 languages / 2 scripts (specific words 3-4.5,
   generic words 1-2). Subject keywords count 1.5x. Security-specific terms (leak, phishing,
   unrequested OTP, 2FA) halve account/technical evidence. Weak "other" cues (politeness, how-to)
   never outvote a real topic.
3. Confidence = strength(top score) x margin over runner-up. Below TRIAGE_THRESHOLD (0.5) the
   ticket is reported as category "other" and suggested for the triage queue; the best guess is
   kept in the explanation.
4. Urgency = per-category severity cues (money lost, access blocked, whole company affected,
   explicit urgency words).

Results (run on my sandbox with the real dev data; re-run on your machine)
- Dev split: category/urgency/queue all 100.0% - TUNED ON DEV, not an unbiased number.
- Critical security (47 urgent-security dev rows): 0 missed.
- Held-out eval: NOT YET RUN. Run once: python -m scripts.evaluate_classification --final

Known limitations
- Keyword rules: unseen wording or spellings are missed; short UI complaints with only weak
  evidence (e.g. "button not visible") go to triage.
- Hindi/Bangla vocabulary was written without a native-speaker review.
- Negation is not modelled ("my account was NOT hacked" is still treated as critical, on purpose:
  the safe error for security).
- Confidence is a heuristic, not a calibrated probability.
- Urgency labels for vague tickets in the synthetic data are partly arbitrary.
