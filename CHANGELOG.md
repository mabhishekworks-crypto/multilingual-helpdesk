# Changelog

All dates are the date of the change. Only implemented features are listed.

## [0.1.0] - 2026-12-20 (demonstration release)

### Added
- FastAPI application with Jinja2 pages, SQLite database, and a `/health` check.
- Database tables: users, queues, routing rules, tickets, messages, ticket events (audit), agent corrections, application settings.
- Default queues (Billing, Technical, Security, Account, Other, Triage) and six default routing rules, created by `python -m scripts.init_db`.
- Language and script detection for English, Hindi (Devanagari), Bangla (Bengali script), Hinglish, Banglish, and mixed messages, with confidence and an explanation.
- Category (billing, technical, security, account, other) and urgency (low, medium, high, urgent) classification, with confidence and an explanation.
- Deterministic critical-security rules for hacked accounts, ransomware, unauthorised access, and stolen credentials. These always route to Security as urgent.
- Routing engine: critical-security override, a fail-safe that sends low-confidence security-related tickets to Security, the triage threshold, editable routing rules, and triage when no rule matches. Every decision records a reason.
- Public ticket form with six clickable examples, a confirmation page, and unique ticket numbers.
- JSON import endpoint: `POST /api/tickets/import`.
- Queue pages with live counts.
- Staff sign-in with admin and agent roles, bcrypt password hashing, and protected pages.
- Rate limiting: the ticket form (60 submissions a minute per address) and failed sign-in attempts (20 a minute per address). Successful sign-ins are never blocked.
- Demo accounts created by `python -m scripts.create_demo_users` (development only).
- Ticket detail page: conversation thread, customer details, classification with explanation, SLA timer, and History table.
- Agent actions: internal notes, status changes, reroute with a required reason, category and urgency correction, and assignment. Each change writes an audit event. Reroutes and corrections are recorded for the reports.
- Reply drafting with 25 local templates (five languages by five categories), and an optional OpenAI-compatible LLM endpoint (`openai` or `openai_compatible`). The agent must press Send.
- Replies are saved in the ticket thread and set the first-response time.
- Dashboard with ticket counts and urgent open tickets.
- Reports page (admin only): volume by language, category, urgency and queue; accuracy by language for language detection, category and urgency, on the held-out and dev splits, read from the saved evaluation files; first-response and resolution times; routing corrections; routing accuracy over all tickets and over agent-handled tickets.
- Routing rules page (admin only): edit, enable or disable, add, and a "Try it" preview that saves nothing.
- SLA timers with configurable targets (urgent 1h, high 4h, medium 24h, low 72h), read from `.env`.
- Labelled synthetic dataset: 769 tickets split into 499 dev and 270 held-out, with a generator, a validator, and a fixed seed.
- Sample loader: `python -m scripts.load_samples` creates the sample tickets in the database, idempotently, through the normal ticket pipeline.
- Semantic layer (optional): the local sentence-transformer `all-MiniLM-L6-v2`, loaded once per process. It compares each ticket with category descriptions using cosine similarity. It is disabled when no model folder is configured.
- Hybrid decision: keyword and semantic results combined. Escalates uncertain security-related tickets to Security. Never lowers a critical result.
- Evaluation scripts: `evaluate_language`, `evaluate_classification`, `evaluate_security`, `sweep_critical_threshold` (dev only), and one-run held-out scripts with a lock file.
- Automated tests: 406 passing on the author's Windows machine.
- Documentation: README, this CHANGELOG, `docs/CLASSIFIER_EVALUATION.md`, `SEMANTIC_SETUP.md`.

### Changed
- Language detection: text where no single script reaches 80% of letters is reported as mixed.
- Keyword classifier: additional phrasings for unauthorised access, phishing and credential requests, unfamiliar-location logins, and common symptoms, including Hindi and Bangla forms.
- Triage threshold: the default is 0.55 (set in `.env`).
- Critical semantic threshold: `HYBRID_SEC_CRITICAL=0.55`, chosen on the dev split and frozen.

### Fixed
- A refused login ("not allowed in") was treated as an unauthorised transaction. It is no longer.
- Short Indic words matched inside longer words (for example, the Bangla for "leak" inside the word for "list").
- Hindi file-lock patterns missed plural forms.
- Low-confidence tickets with security wording could sit in Triage. They now go to Security.

### Known limitations
- Classification accuracy on unseen wording is about 54–57% across three clean tests. The keyword rules and the semantic layer do not reliably recognise every security incident.
- Critical security tickets are not reliably caught on wording the system has not seen. On a fresh set of 17 critical tickets, 12 were missed.
- The semantic layer is English only. Hindi and Bangla classification uses the keyword rules alone.
- Hindi and Bangla vocabulary and reply templates have not been reviewed by a native speaker.
- Accuracy figures on the dev split are tuned and are not a measure of performance.

### Not included
- A settings screen. SLA hours and the triage threshold are set in `.env`.
- CSRF tokens and rate limiting on the public form and sign-in. The session cookie's SameSite setting is the only protection.
- Staff management in the browser. Accounts are created from the command line.
- Docker files.
- Sending email. "Sent" means saved in the ticket thread.
