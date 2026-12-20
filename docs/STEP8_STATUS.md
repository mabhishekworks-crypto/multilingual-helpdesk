## Step 8 - Ticket intake (Day 1 acceptance)
- Public form at `/`, six clickable examples (English, Hinglish, Hindi, Bangla, Banglish, billing)
- `POST /api/tickets/import` (JSON): same validation + pipeline as the form
- Ticket numbers `HD-YYYY-NNNNNN` (derived from the primary key, unique by construction)
- One transaction saves ticket + first customer message + "created" audit event (with routing reason)
- Confirmation page, queue overview `/queues`, per-queue table `/queues/<slug>`
- Tests: tests/test_intake.py
- Known limitations: queue pages and confirmation pages are public until login arrives (Day 4);
  ticket numbers are sequential, so confirmation pages are guessable; no rate limiting yet.
- Status: written in a sandbox WITHOUT FastAPI installed; syntax-checked only. Confirm with pytest on your machine.
