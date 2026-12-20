## Step 7 - Routing engine

Files: app/services/routing.py, app/services/app_settings.py, app/services/pipeline.py,
       app/services/classification.py (now takes a `threshold` argument),
       scripts/evaluate_classification.py (--threshold, defaults to the live setting),
       tests/test_routing.py

Decision order: (1) critical security -> security queue (safety override if admin rules would
send it elsewhere), (2) confidence < live triage threshold -> triage, (3) first enabled
routing rule by priority (AND of category/urgency/language/keyword), (4) no rule -> triage.
Rules and the threshold are read from the database on every ticket, so edits apply to the
next ticket with no restart. Every decision carries a human-readable reason.

No schema change: RoutingRule already had enabled / priority / match_* columns.

Threshold sweep on DEV (rules were tuned at 0.50; live setting is 0.55):
  0.40: 99.8%   0.50: 100%   0.55: see evaluate output   0.60: 97.8%   0.70: 91.2%
  Critical security missed at every threshold: 0 of 47.
A higher threshold sends more correct tickets to triage (safer, more agent work).

Not done yet: ticket service (saving tickets, ticket numbers, audit event), agent
corrections, admin UI for rules.
