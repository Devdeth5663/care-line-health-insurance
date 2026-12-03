# CareShield – Project Documentation

## 1. System architecture

A single Flask process serving server-rendered pages plus a small JSON API, backed by one SQLite file.

```
Browser (Jinja pages + vanilla JS)
   │  HTML pages          JSON (fetch, CSRF header)
   ▼
app.py  ── login_required / CSRF / error handling
   ├── services/complaints.py   workflow, validation, history writes
   ├── services/reminders.py    pending list, overdue, reminder text
   ├── services/priority_rules.py  rule-based classifier (authoritative)
   ├── services/chatbot.py      intent router → SQL / classifier
   └── services/ai_client.py    optional wording assistance (server side)
   ▼
db.py ── SQLite (data/careshield.db), seeded once with SAMPLE data
```

Security basics: server-side session; credentials compared in constant time; five failed logins lock out an IP for 60 seconds (in memory, demo level); CSRF token on every POST; parameterised SQL; Jinja autoescaping and escaped DOM insertion in JavaScript; no secrets in frontend code. **Demo credentials only – production requires real authentication.**

## 2. Database tables

| Table | Purpose |
|-------|---------|
| `Employees` | Employee ID, name, department; used for assignment lists |
| `Complaints` | Complaint ID (`CS1001…`), customer, description, category, priority, suggested priority, assignee, status, resolution notes, `is_sample`, timestamps |
| `PriorityHistory` | Every priority assignment/change with old value, new value, reason, who, when |
| `StatusHistory` | Every status transition with who and when |
| `ComplaintNotes` | Progress, resolution, assignment and override notes |
| `CompanyGuidelines` | Escalation policies, claim guidelines, resolution timelines, historical decisions; `is_sample` = 1 for demo text, 0 for company documents added later |
| `ChatHistory` | Chat messages (user and assistant) |

Nothing is ever deleted by the application. Closed complaints remain queryable.

## 3. Complaint workflow

Statuses: Registered, Assigned, In Progress, Waiting for Information, Resolved, Closed.

```
Registered ─► Assigned ─► In Progress ◄─► Waiting for Information
                              │
                              ▼
                          Resolved ─► Closed        (Resolved can be reopened to In Progress)
```

- Registering with an assignee starts at *Assigned*; assigning a *Registered* complaint moves it to *Assigned*.
- Resolving requires resolution details. Closing is only allowed from *Resolved* and requires recorded resolution notes.
- Closed complaints cannot change status, priority or assignee; notes can still be added.
- Every change writes to the history tables.

## 4. Priority rules

Implemented in `services/priority_rules.py` using extracted *signals* (emergency, cashless/authorisation, hospital, adverse outcome, refusal, system failure, multiple patients, duration, serious/escalated, claim, premium, incorrect details, missing documents, duplicate request, contact update, enquiry). Rules are evaluated in order, most urgent first:

- **P1:** system failure + emergency/hospital; multiple patients + hospital + cashless/adverse; emergency + hospital/cashless + adverse (rejection or waiting); hospital waiting for urgent authorisation.
- **P2:** hospital refusing cashless (no emergency); claim pending ≥ 30 days or described as long delayed; serious/escalated unresolved complaint; emergency with a claim issue.
- **P3:** missing documents; premium discrepancy; partial settlement dispute; incorrect policy details; default when nothing matches (with a request for more information).
- **P4:** duplicate document; contact update; general enquiry/coverage information.

Each result returns category, priority, rule text, explanation, next action, missing information and the signals detected. At registration, choosing a priority different from the suggestion requires an override reason. Priority can be changed later with a reason.

## 5. Reminder mechanism

`services/reminders.py` computes everything on demand from the database:

- **Pending** = status not Resolved/Closed, ordered by priority then age.
- **Age** = now − registration time. **Overdue** = age > example target for the priority (`RESPONSE_TARGET_HOURS` in `config.py`, env overrides `SLA_P1_HOURS` … `SLA_P4_HOURS`). Targets are demonstration values, not official deadlines.
- **Waiting for action** = Registered or Assigned (not started); **waiting for information** = status Waiting for Information.
- **Completion reminder:** after resolve/close, the API returns *“Complaint CS1001 has been resolved. Reminder: You still have 2 pending complaints – 1 P2 High Priority and 1 P3 Medium Priority.”* The page shows it as a toast and a banner that survives the reload.
- Persistent UI: sidebar pending count, red banner for open P1 complaints on every page, dashboard overdue/waiting alerts, and the Pending page. The counts update immediately because they are recalculated each request.

## 6. AI integration

- The **rule engine decides** the priority; AI never does.
- `services/ai_client.py` runs only if `ANTHROPIC_API_KEY` is set on the server (`.env`, never in frontend code). It sends the already-computed result and asks for a rewording using only those facts.
- Responses are rejected if they mention a priority level other than the rule-based one, and any error/timeout returns nothing, so the rule-based reply is shown. The assistant answers record questions strictly from SQL results.
- The trust page and each suggestion show the rule, similar records and guidelines on file, labelled **SAMPLE** when they are sample data.

## 7. Data integrity and adding real data

Sample complaints and guidelines are flagged `is_sample = 1` and labelled throughout. Real approved documents can be added on the *Why Trust CareShield?* page (stored with `is_sample = 0`) or inserted into `CompanyGuidelines`/`Complaints` directly; real historical complaints can be imported into `Complaints` with `is_sample = 0` and will then count as supporting records. The classifier does not read guideline text; guidelines are cited as supporting information.
