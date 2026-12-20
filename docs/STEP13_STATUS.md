## Step 13 - Dashboard and live reports (confirmed after your pytest run)
- /dashboard (all staff): total, open, urgent (open), resolved/closed, waiting in triage, list of open urgent tickets
- /reports (admins only): volume by language/category/urgency/queue, average first response and resolution time,
  corrections, routing accuracy (all tickets and tickets agents touched), most common and latest corrections
- Tests: 14 new in tests/test_reports.py (expected total 364)
- Not yet done: per-language accuracy table from the evaluation scripts (next step)
- Limits: routing accuracy from corrections is biased by how many tickets agents review; averages ignore tickets
  that have no reply / are not resolved and the page says how many were counted
