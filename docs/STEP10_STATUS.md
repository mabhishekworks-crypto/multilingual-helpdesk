## Step 10 - Ticket detail page and SLA timers
- /tickets/<number> (staff only): conversation thread, customer, classification + explanation, queue, assignee, history
- SLA = resolution target by urgency (urgent 1h, high 4h, medium 24h, low 72h), read from application_settings;
  clock stops at resolve/close; states ok / warning (<=25% left) / overdue / met / breached
- compute_sla() is pure; SQLite's naive datetimes are treated as UTC (as_utc)
- Queue table ticket numbers now link to the detail page
- Read-only for now: notes, status changes, rerouting and replies come in Step 11
- SLA maths: 22 cases verified in the sandbox; web tests (tests/test_ticket_detail.py) need your pytest run
