# Multilingual AI Helpdesk

A helpdesk application that accepts support tickets in Hindi (Devanagari), Bangla (Bengali script), English, romanised Hindi (Hinglish), romanised Bangla (Banglish), and mixed-language messages. It detects the language, classifies the category and urgency, routes each ticket to a queue, and gives agents tools to manage it through to resolution.

It is built for a demonstration and assessment. It is not a production helpdesk.

---

## 1. Honest summary (read this first)

| Area | What works | What does not |
|---|---|---|
| Language detection | 99.6% on the five core languages, on the held-out set (run once). | Measured on synthetic data written by one author. Hindi and Bangla wording has not been reviewed by a native speaker. |
| Category and urgency | Works end to end. Routes tickets and records the reason for each decision. | On unseen wording, category accuracy is about 54–57% across three clean tests. |
| Critical security (hacked account, ransomware, unauthorised access) | Deterministic keyword rules always send these to Security as urgent. A semantic layer adds coverage. | On a fresh set of critical tickets written without trigger words, 12 of 17 were missed. Critical security is **not reliably caught** on wording the system has not seen. |
| Routing, queues, audit trail, reroute | Works and is tested. | |
| Agent workspace, notes, status, SLA timers | Works and is tested. | |
| AI reply drafting | Works with a local template in five languages. Optional LLM endpoint. | Templates are written by one author and not reviewed by a native speaker. The LLM path is tested only against a mock server. |

The headline accuracy figure for dev (99.4%) is **not** a measure of real performance. The rules were written by looking at the dev tickets. The honest figures are in section 14.

---

## 2. Features

- Public ticket form with six clickable examples, and a confirmation page with the ticket number.
- JSON import endpoint: `POST /api/tickets/import`, running through the same pipeline as the form.
- Language and script detection, with a confidence score and an explanation.
- Category (billing, technical, security, account, other) and urgency (low, medium, high, urgent), each with a confidence score and an explanation.
- Automatic routing to six queues: Billing, Technical, Security, Account, Other, and Triage.
- Editable routing rules for admins, with a "Try it" preview that changes nothing.
- Agent workspace: dashboard, queue pages, ticket detail with conversation thread, internal notes, status changes, reroute with a required reason, category and urgency corrections, and assignment.
- SLA timers (urgent 1h, high 4h, medium 24h, low 72h by default, configurable).
- Reply drafting: a suggested reply in the customer's language, editable by the agent, sent only after the agent presses Send.
- Reports for admins: volume by language, category, urgency and queue; accuracy by language for language detection, category and urgency, shown separately for the held-out and dev splits; first-response and resolution times; routing corrections; routing accuracy.
- Login with admin and agent roles, and an audit trail of every change.

---

## 3. Architecture

The application is one FastAPI process that serves Jinja2 pages and a small JSON API, backed by SQLite.

Business logic lives in `app/services/`, separate from HTTP and HTML:

- `language_detection.py`: script detection by Unicode range, then vocabulary scoring for romanised text.
- `classification.py`: weighted keyword rules for category and urgency, with deterministic critical-security rules that nothing can downgrade.
- `semantic.py`: optional. Scores a ticket against category descriptions with a local sentence-transformer model (`all-MiniLM-L6-v2`), loaded once per process.
- `hybrid.py`: combines the keyword and semantic results. Escalates uncertain security-related tickets. Never lowers a critical result.
- `routing.py`: reads the routing rules from the database on every ticket. Applies, in order: the critical-security override, the fail-safe for security wording, the triage threshold, admin rules, and finally triage if nothing matches.
- `pipeline.py`: runs language detection, classification, the semantic layer and routing for one ticket. Writes nothing.
- `reply_generation.py`: local templates, with an optional LLM endpoint.
- `sla.py`, `analytics.py`: timers and report calculations.

Routers in `app/routers/` handle the HTTP layer: public form, authentication, tickets, queues, reports, admin, and the import API.

Routing rules and settings are rows in the database, not code, so an admin edit applies to the next ticket with no restart.

---

## 4. Technology stack

- Python 3.11 or newer (tested on Python 3.14, Windows)
- FastAPI, Uvicorn, Jinja2
- SQLAlchemy with SQLite
- Pydantic for validation
- bcrypt for password hashing
- pytest for tests
- sentence-transformers (optional, for the semantic layer)

---

## 5. Prerequisites

- Python 3.11 or newer.
- About 1 GB of free disk space if you install the optional semantic layer, because PyTorch is large.
- Internet access during installation only. The application needs no paid API key.
- For the semantic layer: the model folder `all-MiniLM-L6-v2`, downloaded from the official HuggingFace page. The application never downloads it at runtime.

---

## 6. Installation

Open a terminal in the project folder. On Windows, the Python launcher is `py` if `python` is not recognised.

```
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

On macOS or Linux, use `python3 -m venv .venv`, `source .venv/bin/activate` and `cp .env.example .env`.

To install the optional semantic layer:

```
pip install sentence-transformers
```

---

## 7. Configuration

All settings are in `.env`, copied from `.env.example`. Never commit `.env`.

| Setting | Default | Meaning |
|---|---|---|
| `ENVIRONMENT` | development | Set to anything other than `development` for a real deployment. The app refuses to start with the placeholder `SECRET_KEY` outside development. |
| `SECRET_KEY` | placeholder | Session signing key. Replace it with a long random string for any real use. |
| `DATABASE_URL` | `sqlite:///./data/helpdesk.db` | Database location. |
| `TRIAGE_CONFIDENCE_THRESHOLD` | 0.55 | A ticket below this confidence goes to Triage. |
| `SLA_URGENT_HOURS` / `SLA_HIGH_HOURS` / `SLA_MEDIUM_HOURS` / `SLA_LOW_HOURS` | 1 / 4 / 24 / 72 | Response-time targets. |
| `SEMANTIC_MODEL_PATH` | blank | Folder containing the local `all-MiniLM-L6-v2` model. Blank means keyword-only. |
| `SEMANTIC_ENABLED` | 1 | Set to 0 to turn the semantic layer off. |
| `HYBRID_SEC_CRITICAL` | 0.55 | Semantic similarity above which a ticket is treated as a critical security incident. Chosen on the dev split and frozen for the demo. |
| `LLM_PROVIDER` | blank | Optional. Must be `openai` or `openai_compatible`. See section 11. |
| `LLM_MODEL` | blank | Model name for the LLM. Required together with `LLM_PROVIDER`. |
| `LLM_API_KEY` or `LLM_BASE_URL` | blank | One of these is required when `LLM_PROVIDER` is set. |

**Note on the SLA and threshold settings:** they are read from `.env` at startup, and changing the file takes effect after a restart. They are not yet editable in the browser.

---

## 8. Database setup

The database is SQLite, at the path set by `DATABASE_URL`. Create it and the default queues and routing rules with:

```
python -m scripts.init_db
```

Expected output: `Database ready. Queues: [...]. Routing rules: 6.`

The command is safe to run more than once. It only inserts what is missing. Tables are created by SQLAlchemy at startup; no migration tool is used. To start again from empty, stop the server and delete `data\helpdesk.db`.

---

## 9. Sample data

Generate the labelled sample dataset:

```
python -m scripts.generate_dataset
python -m scripts.validate_dataset
```

This writes 769 labelled tickets to `data/`: 499 in the dev split (for development and tuning) and 270 in the held-out split (for measurement only). The generator uses a fixed random seed, so it produces the same files every time.

**Loading the sample tickets into the application:**

```
python -m scripts.load_samples
```

This creates all 769 sample tickets in the database, through the same ticket pipeline as the form and the import API. Use `--dev-only` to load only the 499 dev tickets. Running it again creates no duplicates. The sample tickets then appear in the queues and the Reports page, so the queue counts include them.

---

## 10. Running the application

```
uvicorn app.main:app --reload
```

Wait for `Application startup complete`, then open:

- Ticket form: http://127.0.0.1:8000
- Staff sign-in: http://127.0.0.1:8000/login
- Health check: http://127.0.0.1:8000/health

Stop the server with Ctrl+C.

---

## 11. Demo accounts and LLM setup

**Demo accounts (development only).** Create them with:

```
python -m scripts.create_demo_users
```

This creates `admin@example.com` and `agent@example.com`. The default passwords are for development only. The script refuses to run unless `ENVIRONMENT=development`. To choose your own passwords, set `DEMO_ADMIN_PASSWORD` and `DEMO_AGENT_PASSWORD` before running it. For real accounts, use `python -m scripts.create_user`.

**Configuring an LLM endpoint (optional).** Reply drafting uses local templates by default, so no key is needed. The LLM is used only when all of these are set in `.env`: `LLM_PROVIDER` (either `openai` or `openai_compatible`), `LLM_MODEL`, and either `LLM_API_KEY` or `LLM_BASE_URL`. Any other provider name is rejected with an error. Restart the server after changing `.env`. If the call fails for any reason, the agent sees the local template and a note explaining why. The key is never sent to the browser.

---

## 12. Using the application

**Submitting a ticket.** Open the home page, fill in name, email, subject and message, and submit. Any supported language works. The confirmation page shows the ticket number, the detected language, the classification, and the queue with the reason.

**Submitting by API.**

```
POST /api/tickets/import
Content-Type: application/json

{"name": "Asha", "email": "asha@example.com", "subject": "...", "body": "..."}
```

The response includes the ticket number, language, category, urgency, queue and routing reason.

**The agent workspace.** Sign in, then use the Dashboard, the queue pages, and the ticket page. On a ticket you can add an internal note, change its status, reroute it with a required reason, correct its category or urgency, assign it, and write a reply. A suggested reply can be generated and edited before sending. Every change appears in the History table.

**Editing routing rules.** Admins open Routing rules. They can change a rule's destination queue, enable or disable it, and add a rule. Use "Try it" to see where a message would go without saving anything. Critical security tickets always stay in Security, even if a rule is edited to send them elsewhere.

**Reports.** Admins open Reports to see volumes, response times, routing corrections and routing accuracy. Routing accuracy is shown two ways: over all tickets, and over tickets an agent actually handled. The second figure is the fairer one.

---

## 13. Running the tests

```
pytest -q
```

Expected: about 406 tests pass. The run takes around two minutes, because each login test runs a real password hash.

---

## 14. Evaluating accuracy

Every figure below comes from a file in `reports/`. Read the status column before quoting a number.

| Measure | Split | Result | Status |
|---|---|---|---|
| Language detection, core languages | Held-out (270 rows), run once | 99.6% | Clean, measured once |
| Category, classification | Dev (499 rows) | 99.4% | **Tuned on this split. Not a measure of performance.** |
| Category, classification | Held-out v1 (270 rows), run once | 54.1% | Clean, measured once |
| Category, classification | Held-out v3 (120 rows), run once | 54.2% | Clean, measured once |
| Category, classification | Held-out v4 (120 rows), run once, after fail-safe | 56.7% | Clean, measured once |
| Security recall, keyword only | Semantic test (86 rows, English) | 29.3% | Clean, measured once |
| Security recall, hybrid | Semantic test (86 rows, English) | 65.9% | Clean, measured once |
| Critical tickets missed, keyword only | Semantic test (17 critical) | 12 of 17 | Clean, measured once |
| Critical tickets missed, hybrid | Semantic test (17 critical) | 12 of 17 | Clean, measured once |

Commands:

```
python -m scripts.evaluate_language
python -m scripts.evaluate_classification
python -m scripts.evaluate_security
```

Held-out runs (`--final`, `run_heldout_v3`, `run_heldout_v4`, and the held-out language run) can be run only once. The application refuses a second run of the held-out scripts that write a lock file. Do not re-run them after changing the rules.

**Limitations of these measurements.**
- All datasets were written by one author, in the same style. Real customer messages are likely to score lower.
- Hindi and Bangla wording has not been reviewed by a native speaker.
- The held-out sets are small. A few tickets change a per-language figure by several points.
- The semantic test set is English only. The sentence model used (`all-MiniLM-L6-v2`) is an English model.
- The critical-security count is out of 17. One ticket changes it by about 6 points.

---

## 15. Troubleshooting

- **`python` is not recognised on Windows.** Use `py` instead, or re-open the terminal after installing Python.
- **`ModuleNotFoundError: No module named 'app'`.** You are in the wrong folder. Open the terminal in the folder that contains `requirements.txt` and `app`.
- **Port 8000 already in use.** Another server is running. Close its window, or press Ctrl+C in it.
- **"This site can't be reached".** The server is not running. Start it with `uvicorn app.main:app --reload`.
- **Hindi or Bangla shows as boxes.** Check that the file or page is saved as UTF-8. The application itself stores and displays both scripts correctly.
- **"semantic layer unavailable" in the output.** Set `SEMANTIC_MODEL_PATH` to the model folder in the same terminal, and check that the folder contains `model.safetensors`.
- **Excel cannot save an evaluation CSV.** Close the file in Excel and run the script again.

---

## 16. Uninstalling

Stop the server with Ctrl+C. Then delete the project folder, which removes the application, the database and the virtual environment. If you installed the semantic layer, nothing else on your computer needs changing. Keep the model folder if you want to reuse it.

---

## 17. Known limitations

**Classification.** On unseen wording, category accuracy is about 54–57%. Keyword rules recognise the wording they were written for, and the semantic layer adds coverage but is not complete.

**Critical security.** Critical security tickets are not reliably caught on wording the system has not seen. On a fresh set of 17 critical tickets written without trigger words, 12 were missed. The deterministic rules and the semantic layer reduce the risk, but they do not eliminate it. Treat this application as a triage aid for security, not a replacement for a security team.

**Languages.** The semantic layer is English-only. Hindi and Bangla classification depends on the keyword rules alone.

**Reply templates.** Hindi, Bangla and romanised templates are written by one author and have not been checked by a native speaker.

**Dataset.** The 769-ticket dataset is synthetic. It is loaded into the application with `scripts/load_samples.py`, and the tickets are routed by the live system, not by their labels.

**Settings in the browser.** SLA hours and the triage threshold are set in `.env`, not from the settings screen.

**Accuracy by language in the application.** The Reports page shows accuracy by language for two splits. The held-out block is the honest figure. The dev block is labelled as tuned and must not be quoted as performance. The held-out classification figure shown is the first held-out run only (54.1%); later held-out runs are recorded in the evaluation document, not on the page.

**Security controls.** There is no CSRF token, and no rate limiting on the public form or login. The session cookie's SameSite setting is the current protection. Staff accounts are created from the command line, not in the browser.

**Deployment.** Docker files are not included. The application is designed for local demonstration, not for public deployment.

**Email.** "Sent" means the reply is saved in the ticket's conversation. No email is actually sent.

---

## 18. API endpoints

| Method | Path | Who | Purpose |
|---|---|---|---|
| GET | `/` | public | Ticket form |
| POST | `/submit` | public | Submit a ticket from the form |
| GET | `/confirmation/{ticket_number}` | public | Confirmation page |
| POST | `/api/tickets/import` | public | Submit a ticket as JSON |
| GET | `/health` | public | Health check |
| GET | `/login` | public | Sign-in page |
| POST | `/login` | public | Sign in |
| POST | `/logout` | signed in | Sign out |
| GET | `/dashboard` | staff | Dashboard |
| GET | `/queues` | staff | Queue overview |
| GET | `/queues/{slug}` | staff | One queue |
| GET | `/tickets/{ticket_number}` | staff | Ticket detail |
| POST | `/tickets/{ticket_number}/note` | staff | Add an internal note |
| POST | `/tickets/{ticket_number}/status` | staff | Change status |
| POST | `/tickets/{ticket_number}/reroute` | staff | Reroute with a reason |
| POST | `/tickets/{ticket_number}/category` | staff | Correct the category |
| POST | `/tickets/{ticket_number}/urgency` | staff | Correct the urgency |
| POST | `/tickets/{ticket_number}/assign` | staff | Assign to an agent |
| POST | `/tickets/{ticket_number}/draft` | staff | Generate a suggested reply |
| POST | `/tickets/{ticket_number}/reply` | staff | Send the reply into the thread |
| GET | `/reports` | admin | Reports |
| GET | `/admin/users` | admin | Staff accounts |
| GET | `/admin/rules` | admin | Routing rules |
| POST | `/admin/rules/preview` | admin | Preview a message against the rules |
| POST | `/admin/rules/new` | admin | Add a rule |
| POST | `/admin/rules/{rule_id}` | admin | Edit a rule |
| POST | `/admin/rules/{rule_id}/toggle` | admin | Enable or disable a rule |

FastAPI also serves interactive documentation at `/docs` and `/redoc`.

---

## 19. Project structure

```
app/
  main.py                 application entry point
  config.py, database.py  settings and database
  models/                 database tables
  routers/                HTTP routes
  services/               language, classification, semantic, hybrid,
                          routing, pipeline, reply generation, SLA, analytics
  templates/, static/     pages and styles
scripts/                  dataset, evaluation and setup commands
tests/                    automated tests
data/                     datasets and the database
reports/                  evaluation results
docs/                     evaluation record
```

---

## 20. Changelog and status

See `CHANGELOG.md` for what was added and when, and `BUILD_STATUS.md` for the current state of each feature.
