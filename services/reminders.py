"""Pending-complaint listing, overdue detection and reminder messages."""
from datetime import datetime

import config
from services.priority_rules import PRIORITIES

FMT = "%Y-%m-%d %H:%M:%S"

STATUS_ACTIONS = {
    "Registered": "Assign this complaint to an employee or department.",
    "Assigned": "Assignee should start work and move it to In Progress.",
    "Waiting for Information": "Follow up with the customer/hospital for the requested information.",
}


def age_hours(created_at: str, now: datetime | None = None) -> float:
    now = now or datetime.now()
    return max((now - datetime.strptime(created_at, FMT)).total_seconds() / 3600, 0)


def format_age(hours: float) -> str:
    if hours < 1:
        return f"{int(hours * 60)} min"
    if hours < 48:
        return f"{hours:.0f} h"
    return f"{hours / 24:.0f} days"


def next_action(row) -> str:
    if row["status"] in STATUS_ACTIONS:
        return STATUS_ACTIONS[row["status"]]
    if row["status"] == "In Progress":
        return "Continue work; " + {
            "P1": "escalate immediately and confirm authorisation.",
            "P2": "give the customer a dated update today.",
            "P3": "verify details and respond within target.",
            "P4": "send the requested document/information.",
        }[row["priority"]]
    if row["status"] == "Resolved":
        return "Review the resolution notes and formally close the complaint."
    return "None"


def decorate(row) -> dict:
    d = dict(row)
    hours = age_hours(row["created_at"])
    target = config.RESPONSE_TARGET_HOURS[row["priority"]]
    d["age_hours"] = round(hours, 1)
    d["age_text"] = format_age(hours)
    d["target_hours"] = target
    d["overdue"] = row["status"] not in ("Resolved", "Closed") and hours > target
    d["next_action"] = next_action(row)
    d["waiting_for_action"] = row["status"] in ("Registered", "Assigned")
    return d


def pending(conn) -> list[dict]:
    """All unresolved complaints (Resolved/Closed excluded), most urgent first."""
    rows = conn.execute(
        """SELECT * FROM Complaints WHERE status NOT IN ('Resolved','Closed')
           ORDER BY priority, created_at"""
    ).fetchall()
    return [decorate(r) for r in rows]


def summary_text(items: list[dict]) -> str:
    if not items:
        return "You have no pending complaints."
    counts = {}
    for it in items:
        counts[it["priority"]] = counts.get(it["priority"], 0) + 1
    parts = [f"{n} {p} {PRIORITIES[p]['label']} Priority" for p, n in sorted(counts.items())]
    total = len(items)
    noun = "complaint" if total == 1 else "complaints"
    return f"You still have {total} pending {noun} – " + " and ".join(
        [", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts) + "."


def completion_reminder(conn, complaint_id: str, verb: str) -> str:
    """Message shown after a complaint is resolved/closed."""
    others = [p for p in pending(conn) if p["complaint_id"] != complaint_id]
    return f"Complaint {complaint_id} has been {verb}. Reminder: {summary_text(others)}"


def reminders(conn) -> dict:
    items = pending(conn)
    return {
        "pending_count": len(items),
        "summary": summary_text(items),
        "p1_open": [i for i in items if i["priority"] == "P1"],
        "overdue": [i for i in items if i["overdue"]],
        "waiting_for_action": [i for i in items if i["waiting_for_action"]],
        "waiting_for_information": [i for i in items if i["status"] == "Waiting for Information"],
        "targets": config.RESPONSE_TARGET_HOURS,
    }
