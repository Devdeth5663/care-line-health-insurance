"""SQLite access and sample-data seeding."""
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import config

SCHEMA_FILE = config.BASE_DIR / "schema.sql"


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_conn(path: str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or config.DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(path: str | None = None) -> None:
    db_path = path or config.DATABASE_PATH
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = get_conn(db_path)
    try:
        conn.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
        if conn.execute("SELECT COUNT(*) FROM Employees").fetchone()[0] == 0:
            seed(conn)
        conn.commit()
    finally:
        conn.close()


EMPLOYEES = [
    ("devadathsb", "Devadath S B", "Claims Escalation"),
    ("cs-emp-102", "Anita Menon", "Cashless Desk"),
    ("cs-emp-103", "Rahul Varma", "Claims Settlement"),
    ("cs-emp-104", "Priya Nair", "Customer Service"),
    ("cs-emp-105", "Sanjay Iyer", "Policy Administration"),
]

# (customer, description, category, priority, assigned_to, status, hours_ago, resolution)
SAMPLE_COMPLAINTS = [
    ("Ref CUS-20481", "Cashless claim rejected during emergency cardiac treatment. Patient is in ICU and the hospital is asking for a deposit.",
     "Cashless Claim", "P1", "Cashless Desk", "In Progress", 2, None),
    ("Ref CUS-20517", "Hospital is waiting for urgent insurance authorisation for emergency surgery. Pre-auth submitted 3 hours ago, no reply.",
     "Cashless Claim", "P1", "Anita Menon", "Assigned", 6, None),
    ("Ref CUS-20222", "Reimbursement claim submitted 75 days ago is still pending with no update from the claims team.",
     "Claim Settlement", "P2", "Claims Settlement", "In Progress", 60, None),
    ("Ref CUS-20390", "Network hospital refuses cashless service for planned surgery citing an unresolved issue with the insurer.",
     "Cashless Claim", "P2", "Rahul Varma", "Waiting for Information", 30, None),
    ("Ref CUS-20077", "Premium was deducted twice for the same month; customer asks for the discrepancy to be corrected.",
     "Premium Payment", "P3", "Priya Nair", "Assigned", 80, None),
    ("Ref CUS-20304", "Claim partially settled; customer disputes the deduction of Rs 12,000 for room rent.",
     "Claim Settlement", "P3", "Rahul Varma", "In Progress", 50, None),
    ("Ref CUS-20560", "Policy document shows wrong date of birth for the spouse.",
     "Policy Details", "P3", None, "Registered", 10, None),
    ("Ref CUS-20012", "Customer asks for a duplicate copy of the policy document.",
     "Policy Document", "P4", "Priya Nair", "Registered", 100, None),
    ("Ref CUS-20599", "General enquiry about whether maternity cover is included in the Family Floater plan.",
     "General Enquiry", "P4", "Customer Service", "Registered", 5, None),
    ("Ref CUS-19990", "Customer wants to update the mobile number on the policy.",
     "Contact Update", "P4", "Priya Nair", "Closed", 200, "Contact number updated and confirmation SMS sent."),
    ("Ref CUS-19875", "Cashless approval delayed for emergency admission; approved by escalation desk after hospital call.",
     "Cashless Claim", "P1", "Anita Menon", "Closed", 300, "Authorisation issued within hours; hospital confirmed treatment started."),
    ("Ref CUS-19911", "Missing discharge summary for a claim; documents requested from the customer.",
     "Claim Documents", "P3", "Rahul Varma", "Resolved", 150, "Customer supplied documents; claim processed."),
]

SAMPLE_GUIDELINES = [
    ("Escalation Policy", "SAMPLE: Emergency cashless escalation",
     "Sample text: Emergency cashless rejections or pending authorisations are escalated immediately to the escalation desk.", "P1"),
    ("Escalation Policy", "SAMPLE: Serious unresolved complaints",
     "Sample text: Complaints unresolved beyond the long-delay threshold are escalated to a team lead for urgent attention.", "P2"),
    ("Claim Processing Guideline", "SAMPLE: Claim document checks",
     "Sample text: Missing documents are requested from the customer and the claim is marked Waiting for Information.", "P3"),
    ("Claim Processing Guideline", "SAMPLE: Routine requests",
     "Sample text: Duplicate documents, contact updates and general enquiries are handled in the routine queue.", "P4"),
    ("Resolution Timeline", "SAMPLE: Example response targets",
     "Sample text: Example targets P1 4h, P2 24h, P3 72h, P4 120h. These are demonstration values, not official deadlines.", None),
    ("Historical Decision", "SAMPLE: Previous emergency decision",
     "Sample text: A previous emergency cashless delay was classified P1 and resolved by the escalation desk.", "P1"),
]


def seed(conn: sqlite3.Connection) -> None:
    ts = now_str()
    for emp in EMPLOYEES:
        conn.execute("INSERT INTO Employees (employee_id, name, department) VALUES (?,?,?)", emp)
    for i, (cust, desc, cat, pri, assigned, status, hours, resolution) in enumerate(SAMPLE_COMPLAINTS, start=1):
        created = (datetime.now() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
        cid = f"CS{1000 + i}"
        resolved_at = created if status in ("Resolved", "Closed") else None
        closed_at = created if status == "Closed" else None
        conn.execute(
            """INSERT INTO Complaints (complaint_id, customer, description, category, priority,
               suggested_priority, assigned_to, status, resolution_notes, is_sample,
               created_at, updated_at, resolved_at, closed_at)
               VALUES (?,?,?,?,?,?,?,?,?,1,?,?,?,?)""",
            (cid, cust, desc, cat, pri, pri, assigned, status, resolution, created, created, resolved_at, closed_at))
        conn.execute("INSERT INTO PriorityHistory (complaint_id, old_priority, new_priority, reason, changed_by, changed_at) VALUES (?,?,?,?,?,?)",
                     (cid, None, pri, "Initial sample priority", "system", created))
        conn.execute("INSERT INTO StatusHistory (complaint_id, old_status, new_status, changed_by, changed_at) VALUES (?,?,?,?,?)",
                     (cid, None, "Registered", "system", created))
        if status != "Registered":
            conn.execute("INSERT INTO StatusHistory (complaint_id, old_status, new_status, changed_by, changed_at) VALUES (?,?,?,?,?)",
                         (cid, "Registered", status, "system", created))
        if resolution:
            conn.execute("INSERT INTO ComplaintNotes (complaint_id, note_type, note, author, created_at) VALUES (?,?,?,?,?)",
                         (cid, "resolution", resolution, "system", created))
    for src, title, content, level in SAMPLE_GUIDELINES:
        conn.execute("INSERT INTO CompanyGuidelines (source_type, title, content, priority_level, is_sample, created_at) VALUES (?,?,?,?,1,?)",
                     (src, title, content, level, ts))
