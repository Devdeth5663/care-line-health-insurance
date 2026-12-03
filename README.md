# CareShield Health Insurance – Complaint Prioritisation & Tracking

A simple, professional web application for the employees of **CareShield**, a *fictional* small health insurance company. It helps staff classify customer complaints into priority levels P1–P4, see what needs immediate attention, and track every complaint until it is resolved and formally closed.

> **Demonstration project.** The company, customers, complaints and guidelines are fictional sample data. Nothing here is real company data or an official policy.

## Objectives

- Let employees register complaints and get a clear, explained priority suggestion.
- Show unresolved complaints continuously, with reminders, until they are closed.
- Keep a full history of status changes, priority changes and notes.
- Provide a chatbot that answers questions from stored records and rules, without inventing facts.
- Stay small and understandable: Flask + SQLite, no external services required.

## Features

- Employee-only login (demo credentials), logout, all pages and APIs protected.
- Dashboard: total, P1–P4, unresolved, resolved and recently registered complaints.
- Complaint registration, search by ID, filters by priority and status, detail page.
- Status workflow: Registered → Assigned → In Progress → Waiting for Information → Resolved → Closed.
- Reassign, add progress notes, record resolution details, close after resolution.
- Priority override with a mandatory recorded reason.
- Pending-complaints page with age, next action and overdue flags; P1 banner on every page.
- Reminder after resolving/closing: *“Complaint CS1001 has been resolved. Reminder: You still have 2 pending complaints – 1 P2 High Priority and 1 P3 Medium Priority.”*
- Chatbot with rule-based classification and optional AI wording assistance.
- “Why Should You Trust CareShield?” page; add approved company documents later.

## Technologies

Python 3.12, Flask, SQLite (standard library `sqlite3`), Jinja templates, vanilla JavaScript and CSS, pytest. Optional: `anthropic` SDK.

## Folder structure

```
app.py                 Flask app, routes, auth, CSRF
config.py              Demo credentials, example response targets, AI settings
db.py / schema.sql     SQLite connection, 7 tables, sample data seeding
services/
  priority_rules.py    P1–P4 rules and classifier
  complaints.py        Registration, status, assignment, notes, overrides, stats
  reminders.py         Pending list, overdue logic, reminder messages
  chatbot.py           Intent routing + classification replies
  ai_client.py         Optional server-side AI wording assistance
templates/  static/    HTML templates, CSS, JS
tests/test_app.py      Automated tests
data/                  careshield.db is created here on first run (gitignored)
README.md  PROJECT_DOCUMENTATION.md  requirements.txt  .env.example
```

## Installation

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows   (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
```

## Running

```bash
python app.py
```
Open <http://127.0.0.1:5000>. The database and sample data are created automatically on first start.

## Demo login

| Employee ID | Password |
|-------------|----------|
| `devadathsb` | `5663` |

Only these credentials work. They are stored **server side** in `config.py` (overridable with environment variables) and are never sent to the browser.

> **Security warning:** this is a demonstration login. Production deployment requires proper authentication: hashed passwords (bcrypt/argon2), individual employee accounts, SSO/MFA, HTTPS, durable rate limiting, audit logging and a managed `SECRET_KEY`.

## Database

SQLite file `data/careshield.db`. Tables: `Employees`, `Complaints`, `PriorityHistory`, `StatusHistory`, `ComplaintNotes`, `CompanyGuidelines`, `ChatHistory`. Data persists across restarts; the seed runs only when the database is empty. Complaints are never deleted (no delete feature exists), and closed complaints stay in the database. To reset the demo, stop the app and delete `data/careshield.db`.

Sample complaints (CS1001–CS1012) and sample guidelines are flagged `is_sample` and shown with a **SAMPLE** label.

## Priority classification

| Level | Meaning | Examples |
|-------|---------|----------|
| **P1 Critical** – Immediate Attention | Emergency treatment affected | Cashless claim rejected during emergency treatment; hospital waiting for urgent authorisation; system failure affecting emergency approvals; multiple patients unable to access cashless treatment |
| **P2 High** – Urgent Attention | Serious delay or blocked service | Significant claim settlement delay; reimbursement pending a long time; hospital refusing cashless due to unresolved insurer issues; serious unresolved complaint |
| **P3 Medium** – Normal Attention | Correctable issue, no urgent impact | Incorrect policy details; partial settlement dispute; premium discrepancy; missing documents/information |
| **P4 Low** – Routine Attention | Routine request | Duplicate policy document; general enquiry; contact detail update; coverage information |

The classifier combines **circumstances** (emergency, hospital involvement, adverse outcome, number affected, duration pending), not single keywords. Every suggestion shows its category, reason, the rule applied, the next action, any missing information and the supporting guidelines/records found in the database. Employees can always override it; the reason is recorded.

## Chatbot

Open **AI Assistant**. It can:

- Take a complaint description and return category, suggested priority, explanation, next action and missing information, with a link to register it.
- List P1 / P2 / P3 / P4 complaints, those needing immediate attention, unresolved, waiting for action, and overdue.
- Explain the differences between P1–P4, explain why a complaint (e.g. “Why is CS1001 P1?”) has its priority, and recommend the next step.

Answers about records come from SQL queries; priorities come from the rules. If `ANTHROPIC_API_KEY` is set in `.env` (server side only), the AI only rewords the already-computed explanation and is discarded if it mentions a different priority or fails. Without a key the assistant works fully on rules.

## Testing

```bash
python -m pytest -q
```
Covers login, route protection, classifier levels, the full complaint lifecycle, validation, overrides, reminders, overdue logic, chatbot intents, AI fallback and persistence across restart.

Manual check: log in, register a complaint using the suggestion, resolve it and watch the reminder, ask the chatbot “Give me all P1 complaints”, restart the app and confirm data remains.

## Limitations and future improvements

- Single shared demo login; no per-employee accounts or roles.
- Response targets (P1 4h, P2 24h, P3 72h, P4 120h) are **example values**, not official deadlines.
- Rule-based classification is English-only and heuristic; unusual wording may fall back to P3 with a request for more information.
- Guidelines are shown and cited but are not parsed by the classifier; document upload/import and historical record import are future work.
- No email/SMS; reminders are in-app only.
- Future: real authentication, audit export, bulk import, attachments, semantic retrieval over company documents, reporting.
