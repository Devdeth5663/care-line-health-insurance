"""Complaint registration, tracking and history. No delete operation exists by design."""
import config
from db import now_str
from services.priority_rules import CATEGORIES, classify
from services import reminders


class ValidationError(ValueError):
    pass


TRANSITIONS = {
    "Registered": {"Assigned", "In Progress", "Waiting for Information"},
    "Assigned": {"In Progress", "Waiting for Information", "Resolved"},
    "In Progress": {"Assigned", "Waiting for Information", "Resolved"},
    "Waiting for Information": {"Assigned", "In Progress", "Resolved"},
    "Resolved": {"Closed", "In Progress"},  # In Progress = reopen
    "Closed": set(),
}


def _clean(value, name, max_len, required=True):
    value = (value or "").strip()
    if required and not value:
        raise ValidationError(f"{name} is required.")
    if len(value) > max_len:
        raise ValidationError(f"{name} must be at most {max_len} characters.")
    return value


def get(conn, complaint_id: str):
    row = conn.execute("SELECT * FROM Complaints WHERE complaint_id = ?", (complaint_id.upper(),)).fetchone()
    if not row:
        raise LookupError(f"Complaint {complaint_id} not found.")
    return row


def next_id(conn) -> str:
    row = conn.execute("SELECT MAX(CAST(SUBSTR(complaint_id, 3) AS INTEGER)) FROM Complaints").fetchone()
    return f"CS{(row[0] or 1000) + 1}"


def create(conn, data: dict, user: str) -> dict:
    customer = _clean(data.get("customer"), "Customer name or reference", 120)
    description = _clean(data.get("description"), "Description", 2000)
    if len(description) < 10:
        raise ValidationError("Description must be at least 10 characters.")
    category = _clean(data.get("category"), "Category", 60)
    if category not in CATEGORIES:
        raise ValidationError("Unknown category.")
    priority = (data.get("priority") or "").strip()
    if priority not in ("P1", "P2", "P3", "P4"):
        raise ValidationError("Priority must be P1, P2, P3 or P4.")
    assigned = _clean(data.get("assigned_to"), "Assigned employee/department", 80, required=False) or None

    suggestion = classify(description)
    override_reason = _clean(data.get("override_reason"), "Override reason", 500, required=False)
    if priority != suggestion["priority"] and not override_reason:
        raise ValidationError(
            f"Suggested priority is {suggestion['priority']}. A reason is required to assign {priority}.")

    ts = now_str()
    status = "Assigned" if assigned else "Registered"
    cid = next_id(conn)
    conn.execute(
        """INSERT INTO Complaints (complaint_id, customer, description, category, priority,
           suggested_priority, assigned_to, status, is_sample, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,0,?,?)""",
        (cid, customer, description, category, priority, suggestion["priority"], assigned, status, ts, ts))
    reason = override_reason or "Accepted rule-based suggestion"
    conn.execute("INSERT INTO PriorityHistory (complaint_id, old_priority, new_priority, reason, changed_by, changed_at) VALUES (?,?,?,?,?,?)",
                 (cid, None, priority, reason, user, ts))
    conn.execute("INSERT INTO StatusHistory (complaint_id, old_status, new_status, changed_by, changed_at) VALUES (?,?,?,?,?)",
                 (cid, None, "Registered", user, ts))
    if status == "Assigned":
        conn.execute("INSERT INTO StatusHistory (complaint_id, old_status, new_status, changed_by, changed_at) VALUES (?,?,?,?,?)",
                     (cid, "Registered", "Assigned", user, ts))
    conn.commit()
    return {"complaint_id": cid, "reminder": reminders.summary_text(
        [p for p in reminders.pending(conn) if p["complaint_id"] != cid])}


def list_complaints(conn, search="", priority="", status="") -> list[dict]:
    sql, args = "SELECT * FROM Complaints WHERE 1=1", []
    if search:
        sql += " AND (complaint_id LIKE ? OR customer LIKE ?)"
        args += [f"%{search.strip()}%"] * 2
    if priority:
        sql += " AND priority = ?"
        args.append(priority)
    if status:
        sql += " AND status = ?"
        args.append(status)
    sql += " ORDER BY created_at DESC, id DESC"
    return [reminders.decorate(r) for r in conn.execute(sql, args).fetchall()]


def detail(conn, complaint_id: str) -> dict:
    row = get(conn, complaint_id)
    cid = row["complaint_id"]
    q = lambda t: [dict(r) for r in conn.execute(f"SELECT * FROM {t} WHERE complaint_id = ? ORDER BY id DESC", (cid,))]
    return {
        "complaint": reminders.decorate(row),
        "notes": q("ComplaintNotes"),
        "status_history": q("StatusHistory"),
        "priority_history": q("PriorityHistory"),
        "next_statuses": sorted(TRANSITIONS[row["status"]]),
    }


def _touch(conn, cid, ts):
    conn.execute("UPDATE Complaints SET updated_at = ? WHERE complaint_id = ?", (ts, cid))


def change_status(conn, complaint_id: str, new_status: str, user: str, resolution: str = "") -> dict:
    row = get(conn, complaint_id)
    cid, old = row["complaint_id"], row["status"]
    if new_status not in config.STATUSES:
        raise ValidationError("Unknown status.")
    if new_status not in TRANSITIONS[old]:
        raise ValidationError(f"Cannot move from '{old}' to '{new_status}'.")
    ts = now_str()
    if new_status == "Resolved":
        resolution = _clean(resolution, "Resolution details", 2000)
        conn.execute("UPDATE Complaints SET resolution_notes = ?, resolved_at = ? WHERE complaint_id = ?", (resolution, ts, cid))
        conn.execute("INSERT INTO ComplaintNotes (complaint_id, note_type, note, author, created_at) VALUES (?,?,?,?,?)",
                     (cid, "resolution", resolution, user, ts))
    if new_status == "Closed":
        if not row["resolution_notes"]:
            raise ValidationError("Record resolution details before closing.")
        conn.execute("UPDATE Complaints SET closed_at = ? WHERE complaint_id = ?", (ts, cid))
    if old == "Resolved" and new_status == "In Progress":  # reopen
        conn.execute("UPDATE Complaints SET resolved_at = NULL WHERE complaint_id = ?", (cid,))
    conn.execute("UPDATE Complaints SET status = ? WHERE complaint_id = ?", (new_status, cid))
    conn.execute("INSERT INTO StatusHistory (complaint_id, old_status, new_status, changed_by, changed_at) VALUES (?,?,?,?,?)",
                 (cid, old, new_status, user, ts))
    _touch(conn, cid, ts)
    conn.commit()
    result = {"complaint_id": cid, "status": new_status}
    if new_status in ("Resolved", "Closed"):
        result["reminder"] = reminders.completion_reminder(conn, cid, new_status.lower())
    else:
        result["reminder"] = reminders.summary_text(reminders.pending(conn))
    return result


def assign(conn, complaint_id: str, assignee: str, user: str) -> dict:
    row = get(conn, complaint_id)
    if row["status"] == "Closed":
        raise ValidationError("A closed complaint cannot be reassigned.")
    assignee = _clean(assignee, "Assigned employee/department", 80)
    cid, ts = row["complaint_id"], now_str()
    conn.execute("UPDATE Complaints SET assigned_to = ? WHERE complaint_id = ?", (assignee, cid))
    conn.execute("INSERT INTO ComplaintNotes (complaint_id, note_type, note, author, created_at) VALUES (?,?,?,?,?)",
                 (cid, "assignment", f"Assigned from '{row['assigned_to'] or 'Unassigned'}' to '{assignee}'", user, ts))
    if row["status"] == "Registered":
        conn.execute("UPDATE Complaints SET status = 'Assigned' WHERE complaint_id = ?", (cid,))
        conn.execute("INSERT INTO StatusHistory (complaint_id, old_status, new_status, changed_by, changed_at) VALUES (?,?,?,?,?)",
                     (cid, "Registered", "Assigned", user, ts))
    _touch(conn, cid, ts)
    conn.commit()
    return {"complaint_id": cid, "assigned_to": assignee}


def add_note(conn, complaint_id: str, note: str, user: str) -> dict:
    row = get(conn, complaint_id)
    note = _clean(note, "Note", 2000)
    ts = now_str()
    conn.execute("INSERT INTO ComplaintNotes (complaint_id, note_type, note, author, created_at) VALUES (?,?,?,?,?)",
                 (row["complaint_id"], "progress", note, user, ts))
    _touch(conn, row["complaint_id"], ts)
    conn.commit()
    return {"complaint_id": row["complaint_id"]}


def override_priority(conn, complaint_id: str, new_priority: str, reason: str, user: str) -> dict:
    row = get(conn, complaint_id)
    if new_priority not in ("P1", "P2", "P3", "P4"):
        raise ValidationError("Priority must be P1, P2, P3 or P4.")
    if row["status"] == "Closed":
        raise ValidationError("A closed complaint cannot be changed.")
    if new_priority == row["priority"]:
        raise ValidationError("Priority is already " + new_priority + ".")
    reason = _clean(reason, "Reason for priority change", 500)
    cid, ts = row["complaint_id"], now_str()
    conn.execute("UPDATE Complaints SET priority = ? WHERE complaint_id = ?", (new_priority, cid))
    conn.execute("INSERT INTO PriorityHistory (complaint_id, old_priority, new_priority, reason, changed_by, changed_at) VALUES (?,?,?,?,?,?)",
                 (cid, row["priority"], new_priority, reason, user, ts))
    conn.execute("INSERT INTO ComplaintNotes (complaint_id, note_type, note, author, created_at) VALUES (?,?,?,?,?)",
                 (cid, "override", f"Priority changed {row['priority']} → {new_priority}: {reason}", user, ts))
    _touch(conn, cid, ts)
    conn.commit()
    return {"complaint_id": cid, "priority": new_priority}


def stats(conn) -> dict:
    c = lambda sql, *a: conn.execute(sql, a).fetchone()[0]
    result = {
        "total": c("SELECT COUNT(*) FROM Complaints"),
        "unresolved": c("SELECT COUNT(*) FROM Complaints WHERE status NOT IN ('Resolved','Closed')"),
        "resolved": c("SELECT COUNT(*) FROM Complaints WHERE status IN ('Resolved','Closed')"),
    }
    for p in ("P1", "P2", "P3", "P4"):
        result[p] = c("SELECT COUNT(*) FROM Complaints WHERE priority = ?", p)
        result[p + "_open"] = c("SELECT COUNT(*) FROM Complaints WHERE priority = ? AND status NOT IN ('Resolved','Closed')", p)
    result["recent"] = [reminders.decorate(r) for r in conn.execute(
        "SELECT * FROM Complaints ORDER BY created_at DESC, id DESC LIMIT 5")]
    return result
