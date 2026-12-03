"""Chatbot: intent routing over the database + rule-based classification.

Answers about records come straight from SQL. Classification comes from the rule engine.
Optional AI only rephrases the already-computed explanation (see ai_client).
"""
import re

from db import now_str
from services import ai_client, complaints, reminders
from services.priority_rules import PRIORITIES, classify

ID_RE = re.compile(r"\bCS\d{3,}\b", re.I)

HELP = ("I can help you classify and track complaints. Try:\n"
        "• Paste a complaint description and I will suggest a priority\n"
        "• “Show me all P1 complaints”\n"
        "• “Which complaints require immediate attention?”\n"
        "• “Which complaints are still unresolved / waiting for action / overdue?”\n"
        "• “Why is CS1001 P1?” or “What should I do next for CS1001?”\n"
        "• “What are the differences between P1, P2, P3 and P4?”")


def evidence_for(conn, result: dict) -> dict:
    """Supporting guidelines and similar past complaints from the database."""
    guides = [dict(r) for r in conn.execute(
        "SELECT source_type, title, content, is_sample FROM CompanyGuidelines WHERE priority_level = ?",
        (result["priority"],))]
    similar = conn.execute(
        """SELECT COUNT(*) n, SUM(is_sample) s FROM Complaints WHERE category = ? AND priority = ?""",
        (result["category"], result["priority"])).fetchone()
    return {"guidelines": guides, "similar_count": similar["n"] or 0, "similar_sample": bool(similar["s"])}


def suggest(conn, text: str) -> dict:
    result = classify(text)
    result["evidence"] = evidence_for(conn, result)
    return result


def _items(rows):
    return [{"complaint_id": r["complaint_id"], "priority": r["priority"], "status": r["status"],
             "description": r["description"][:110], "assigned_to": r["assigned_to"] or "Unassigned",
             "age": r["age_text"], "overdue": r["overdue"], "next_action": r["next_action"]} for r in rows]


def _list_reply(title, rows, empty):
    if not rows:
        return {"reply": empty, "items": []}
    return {"reply": f"{title} ({len(rows)}):", "items": _items(rows)}


def differences() -> str:
    lines = []
    for p, d in PRIORITIES.items():
        lines.append(f"{p} – {d['label'].upper()} ({d['attention']}):\n" + "\n".join("  • " + e for e in d["examples"]))
    return "\n\n".join(lines)


def _classification_reply(conn, text: str) -> dict:
    s = suggest(conn, text)
    lines = [
        f"Category: {s['category']}",
        f"Suggested priority: {s['priority']} – {s['label']} ({s['attention']})",
        f"Why: {s['explanation']}",
        f"Rule applied: {s['rule']}",
        f"Recommended next action: {s['next_action']}",
    ]
    if s["missing_info"]:
        lines.append("More information needed:\n" + "\n".join("  • " + m for m in s["missing_info"]))
    else:
        lines.append("More information needed: none identified.")
    lines.append("This is a suggestion. You can review it and override it with a recorded reason.")
    reply = "\n".join(lines)
    ai_text = ai_client.rephrase(
        f"Category: {s['category']}. Priority: {s['priority']} ({s['label']}). Reason: {s['explanation']} "
        f"Rule: {s['rule']}. Next action: {s['next_action']}. Missing information: {'; '.join(s['missing_info']) or 'none'}.",
        allowed_priority=s["priority"])
    return {"reply": reply, "suggestion": s, "ai_summary": ai_text}


def _complaint_reply(conn, cid: str, q: str) -> dict:
    try:
        d = complaints.detail(conn, cid)
    except LookupError:
        return {"reply": f"I could not find complaint {cid.upper()} in the database."}
    c = d["complaint"]
    if re.search(r"\bwhy\b|explain|reason", q):
        s = suggest(conn, c["description"])
        hist = d["priority_history"][0] if d["priority_history"] else None
        lines = [f"{c['complaint_id']} is {c['priority']} ({PRIORITIES[c['priority']]['label']}).",
                 f"Rule-based assessment of the description: {s['priority']} – {s['explanation']}",
                 f"Rule: {s['rule']}"]
        if s["priority"] != c["priority"]:
            lines.append(f"Note: the saved priority ({c['priority']}) differs from the current rule suggestion ({s['priority']}); check the priority history for the recorded reason.")
        if hist:
            lines.append(f"Latest recorded decision: {hist['new_priority']} by {hist['changed_by']} – {hist['reason']}")
        if c["is_sample"]:
            lines.append("(This is a SAMPLE record.)")
        return {"reply": "\n".join(lines), "ai_summary": None}
    if re.search(r"next|what should i do|action", q):
        extra = f" Status: {c['status']}." + (" This complaint is OVERDUE against the example target." if c["overdue"] else "")
        return {"reply": f"Next step for {c['complaint_id']}: {c['next_action']}{extra}"}
    return {"reply": (f"{c['complaint_id']} – {c['priority']} – {c['status']}\nCustomer: {c['customer']}\n"
                      f"Category: {c['category']}\nAssigned to: {c['assigned_to'] or 'Unassigned'}\n"
                      f"Open for: {c['age_text']}\nDescription: {c['description']}\nNext action: {c['next_action']}")}


def answer(conn, message: str, context_id: str | None = None) -> dict:
    message = (message or "").strip()
    q = message.lower()
    now = now_str()
    conn.execute("INSERT INTO ChatHistory (role, message, created_at) VALUES ('user',?,?)", (message, now))
    out = _route(conn, message, q, context_id)
    out.setdefault("items", [])
    conn.execute("INSERT INTO ChatHistory (role, message, created_at) VALUES ('assistant',?,?)", (out["reply"], now_str()))
    conn.commit()
    return out


def _route(conn, message: str, q: str, context_id: str | None) -> dict:
    m = ID_RE.search(message)
    ref = m.group(0).upper() if m else None
    level = re.search(r"\bp([1-4])\b", q)
    # List/lookup intents only fire for question or command phrasing, so a pasted complaint
    # description such as "Hospital waiting for urgent authorisation" is classified instead.
    is_query = bool(re.match(r"\s*(show|give|list|which|what|who|how many|are there|display|tell|any|do we|have)\b", q)) \
        or q.endswith("?")

    if re.search(r"differen|compare|what (are|is) (the )?(p1|priority|priorit)|explain (the )?priorit", q) and not ref:
        return {"reply": differences()}
    if ref and re.search(r"\bwhy\b|explain|next|what should i do|action|details|status|show|tell", q):
        return _complaint_reply(conn, ref, q)
    if not ref and context_id and re.search(r"\bthis complaint\b|\bwhy is (it|this)\b|what should i do next", q):
        return _complaint_reply(conn, context_id, q)
    if re.search(r"why .*\bp([1-4])\b", q) and not ref:
        p = "P" + re.search(r"\bp([1-4])\b", q).group(1)
        d = PRIORITIES[p]
        return {"reply": f"{p} is {d['label']} – {d['attention']}. A complaint is {p} when it matches circumstances such as:\n"
                         + "\n".join("  • " + e for e in d["examples"])
                         + "\nGive me a complaint ID (e.g. CS1001) and I will explain why that specific complaint has its priority."}
    if level and re.search(r"\b(all|show|list|give|display|which|what)\b", q) and re.search(r"complaint|p[1-4]", q) \
            and is_query:
        p = "P" + level.group(1)
        rows = complaints.list_complaints(conn, priority=p)
        return _list_reply(f"{p} {PRIORITIES[p]['label']} complaints", rows, f"There are no {p} complaints.")
    if re.search(r"immediate attention|need.*attention|require.*attention|most urgent|urgent", q) and is_query:
        items = reminders.pending(conn)
        rows = [i for i in items if i["priority"] == "P1"] or [i for i in items if i["priority"] == "P2"]
        label = "P1 complaints needing immediate attention" if any(i["priority"] == "P1" for i in rows) \
            else "No open P1 complaints. Open P2 complaints needing urgent attention"
        return _list_reply(label, rows, "Nothing needs immediate attention right now.")
    if re.search(r"overdue|late|past (the )?target|breach", q) and is_query:
        rows = [i for i in reminders.pending(conn) if i["overdue"]]
        return _list_reply("Overdue complaints (against the example response targets)", rows, "No complaints are overdue.")
    if re.search(r"waiting for (action|information|info|response)|awaiting|not started", q) and is_query:
        rows = [i for i in reminders.pending(conn) if i["waiting_for_action"] or i["status"] == "Waiting for Information"]
        return _list_reply("Complaints waiting for action or information", rows, "No complaints are waiting for action.")
    if re.search(r"unresolved|pending|open complaints|still open|outstanding", q) and is_query:
        rows = reminders.pending(conn)
        return _list_reply("Unresolved complaints", rows, "There are no unresolved complaints.")
    if re.search(r"what priority|which priority|assign .*priority|priority should", q) and is_query:
        return {"reply": "Paste the complaint description (what happened, who is affected, whether treatment is ongoing, how long it has been pending) and I will suggest a priority with the reason."}
    if re.search(r"^(hi|hello|hey|help|thanks|thank you)\b", q) and len(q.split()) <= 4:
        return {"reply": HELP}
    if len(message.split()) >= 5:
        return _classification_reply(conn, message)
    return {"reply": "I didn't understand that.\n\n" + HELP}
