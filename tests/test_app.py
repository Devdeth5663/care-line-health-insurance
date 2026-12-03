import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
from app import create_app  # noqa: E402
from services import chatbot, reminders  # noqa: E402
from services.priority_rules import classify  # noqa: E402


@pytest.fixture
def app(tmp_path):
    return create_app(str(tmp_path / "test.db"), testing=True)


@pytest.fixture
def client(app):
    return app.test_client()


def token(client):
    client.get("/login")
    with client.session_transaction() as s:
        return s["csrf"]


def login(client, emp="devadathsb", pw="5663"):
    return client.post("/login", data={"employee_id": emp, "password": pw, "csrf_token": token(client)})


@pytest.fixture
def auth(client):
    login(client)
    client.get("/dashboard")  # login rotates the session; the next page render issues a fresh CSRF token
    with client.session_transaction() as s:
        t = s["csrf"]
    return client, {"X-CSRF-Token": t}


# ------------------------------------------------------------------ login
def test_login_success_redirects_to_dashboard(client):
    r = login(client)
    assert r.status_code == 302 and r.headers["Location"].endswith("/dashboard")


@pytest.mark.parametrize("emp,pw", [("devadathsb", "wrong"), ("other", "5663"), ("", ""), ("devadathsb", "")])
def test_login_rejects_bad_credentials(client, emp, pw):
    r = login(client, emp, pw)
    assert r.status_code == 401 and b"Incorrect Employee ID or password" in r.data or r.status_code == 401
    assert client.get("/dashboard").status_code == 302


def test_login_requires_csrf(client):
    r = client.post("/login", data={"employee_id": "devadathsb", "password": "5663"})
    assert r.status_code == 400


def test_pages_and_api_are_protected(client):
    for path in ("/dashboard", "/complaints", "/pending", "/chat", "/trust", "/complaints/new"):
        assert client.get(path).status_code == 302
    assert client.get("/api/reminders").status_code == 401


def test_logout(auth):
    c, h = auth
    c.post("/logout", headers=h)
    assert c.get("/dashboard").status_code == 302


def test_login_lockout(client):
    t = token(client)
    for _ in range(5):
        client.post("/login", data={"employee_id": "x", "password": "y", "csrf_token": t})
    r = login(client)  # correct credentials but locked out
    assert r.status_code == 401 and b"Too many" in r.data


# --------------------------------------------------------------- classifier
@pytest.mark.parametrize("text,expected", [
    ("Cashless claim rejected during emergency treatment, patient in ICU", "P1"),
    ("Hospital is waiting for urgent insurance authorisation for surgery", "P1"),
    ("Insurance system down, hospitals cannot get emergency approvals", "P1"),
    ("Several patients at the hospital cannot access cashless treatment", "P1"),
    ("Reimbursement claim pending for 75 days with no update", "P2"),
    ("Hospital refusing cashless service for planned surgery", "P2"),
    ("Premium was charged twice this month", "P3"),
    ("Claim partially settled and customer disputes the deduction", "P3"),
    ("Wrong date of birth shown on policy details", "P3"),
    ("Missing discharge summary for the claim", "P3"),
    ("Please send a duplicate copy of my policy document", "P4"),
    ("I want to update my mobile number", "P4"),
    ("General enquiry: is maternity covered under the family plan?", "P4"),
])
def test_classifier_levels(text, expected):
    r = classify(text)
    assert r["priority"] == expected
    assert r["explanation"] and r["rule"] and r["next_action"]


def test_classifier_unknown_asks_for_more_info():
    r = classify("blah")
    assert r["priority"] == "P3" and not r["confident"] and r["missing_info"]


# ---------------------------------------------------------------- workflow
def make(c, h, **over):
    body = {"customer": "Ref CUS-1", "description": "Premium was charged twice this month", "category": "Premium Payment",
            "priority": "P3", "assigned_to": ""}
    body.update(over)
    return c.post("/api/complaints", json=body, headers=h)


def test_create_complaint_and_history(auth, app):
    c, h = auth
    r = make(c, h)
    assert r.status_code == 200
    cid = r.get_json()["complaint_id"]
    assert re.fullmatch(r"CS\d+", cid) and cid == "CS1013"  # 12 sample records exist
    conn = db.get_conn(app.config["DATABASE"])
    assert conn.execute("SELECT status FROM Complaints WHERE complaint_id=?", (cid,)).fetchone()[0] == "Registered"
    assert conn.execute("SELECT COUNT(*) FROM PriorityHistory WHERE complaint_id=?", (cid,)).fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM StatusHistory WHERE complaint_id=?", (cid,)).fetchone()[0] == 1


def test_create_validation(auth):
    c, h = auth
    assert make(c, h, customer="").status_code == 400
    assert make(c, h, description="short").status_code == 400
    assert make(c, h, priority="P9").status_code == 400
    assert make(c, h, category="Nope").status_code == 400


def test_priority_differing_from_suggestion_requires_reason(auth):
    c, h = auth
    assert make(c, h, priority="P1").status_code == 400
    r = make(c, h, priority="P1", override_reason="Customer is hospitalised")
    assert r.status_code == 200


def test_full_lifecycle_and_close_rules(auth, app):
    c, h = auth
    cid = make(c, h).get_json()["complaint_id"]
    assert c.post(f"/api/complaints/{cid}/status", json={"status": "Closed"}, headers=h).status_code == 400
    assert c.post(f"/api/complaints/{cid}/assign", json={"assigned_to": "Priya Nair"}, headers=h).status_code == 200
    assert c.post(f"/api/complaints/{cid}/status", json={"status": "In Progress"}, headers=h).status_code == 200
    assert c.post(f"/api/complaints/{cid}/note", json={"note": "Called customer"}, headers=h).status_code == 200
    # Resolve needs details
    assert c.post(f"/api/complaints/{cid}/status", json={"status": "Resolved"}, headers=h).status_code == 400
    r = c.post(f"/api/complaints/{cid}/status", json={"status": "Resolved", "resolution": "Refund issued"}, headers=h)
    assert r.status_code == 200 and "has been resolved. Reminder:" in r.get_json()["reminder"]
    r = c.post(f"/api/complaints/{cid}/status", json={"status": "Closed"}, headers=h)
    assert r.status_code == 200
    conn = db.get_conn(app.config["DATABASE"])
    row = conn.execute("SELECT status, closed_at, resolution_notes FROM Complaints WHERE complaint_id=?", (cid,)).fetchone()
    assert row["status"] == "Closed" and row["closed_at"] and row["resolution_notes"] == "Refund issued"
    hist = [r[0] for r in conn.execute("SELECT new_status FROM StatusHistory WHERE complaint_id=? ORDER BY id", (cid,))]
    assert hist == ["Registered", "Assigned", "In Progress", "Resolved", "Closed"]
    # closed complaints stay in the database and cannot be moved on
    assert c.post(f"/api/complaints/{cid}/status", json={"status": "In Progress"}, headers=h).status_code == 400


def test_priority_override_requires_reason_and_is_recorded(auth, app):
    c, h = auth
    cid = make(c, h).get_json()["complaint_id"]
    assert c.post(f"/api/complaints/{cid}/priority", json={"priority": "P2", "reason": ""}, headers=h).status_code == 400
    assert c.post(f"/api/complaints/{cid}/priority", json={"priority": "P2", "reason": "Customer escalated"}, headers=h).status_code == 200
    conn = db.get_conn(app.config["DATABASE"])
    row = conn.execute("SELECT * FROM PriorityHistory WHERE complaint_id=? ORDER BY id DESC", (cid,)).fetchone()
    assert (row["old_priority"], row["new_priority"], row["reason"]) == ("P3", "P2", "Customer escalated")


def test_unknown_complaint_404(auth):
    c, h = auth
    assert c.post("/api/complaints/CS9999/note", json={"note": "x"}, headers=h).status_code == 404
    assert c.get("/complaints/CS9999").status_code == 404


def test_search_and_filters(auth):
    c, _ = auth
    assert b"CS1001" in c.get("/complaints?q=CS1001").data
    r = c.get("/complaints?priority=P1&status=Closed")
    assert b"CS1011" in r.data and b"CS1001<" not in r.data


def test_csrf_enforced_on_api(auth):
    c, _ = auth
    assert c.post("/api/classify", json={"description": "x" * 20}).status_code == 400


def test_html_is_escaped(auth):
    c, h = auth
    cid = make(c, h, customer="<script>alert(1)</script>").get_json()["complaint_id"]
    page = c.get(f"/complaints/{cid}").data
    assert b"<script>alert(1)</script>" not in page


# --------------------------------------------------------------- reminders
def test_reminder_message_format(app):
    conn = db.get_conn(app.config["DATABASE"])
    # Close out everything except one P2 and one P3, then resolve a P1 and compare to the spec wording.
    conn.execute("UPDATE Complaints SET status='Closed'")
    conn.execute("UPDATE Complaints SET status='In Progress' WHERE complaint_id IN ('CS1001','CS1003','CS1005')")
    conn.commit()
    msg = reminders.completion_reminder(conn, "CS1001", "resolved")
    assert msg == ("Complaint CS1001 has been resolved. Reminder: You still have 2 pending complaints – "
                   "1 P2 High Priority and 1 P3 Medium Priority.")


def test_pending_excludes_resolved_and_closed(app):
    conn = db.get_conn(app.config["DATABASE"])
    ids = {p["complaint_id"] for p in reminders.pending(conn)}
    assert "CS1010" not in ids and "CS1012" not in ids and "CS1001" in ids


def test_overdue_uses_configurable_targets(app):
    conn = db.get_conn(app.config["DATABASE"])
    p = {x["complaint_id"]: x for x in reminders.pending(conn)}
    assert p["CS1001"]["overdue"] is False  # 2h old, P1 target 4h
    assert p["CS1002"]["overdue"] is True   # 6h old
    assert p["CS1003"]["overdue"] is True   # 60h old, P2 target 24h


# ----------------------------------------------------------------- chatbot
def ask(c, h, msg, ctx=None):
    r = c.post("/api/chat", json={"message": msg, "context_id": ctx}, headers=h)
    assert r.status_code == 200
    return r.get_json()


def test_chatbot_lists_by_priority(auth):
    c, h = auth
    r = ask(c, h, "Give me all P1 complaints")
    assert {i["priority"] for i in r["items"]} == {"P1"} and len(r["items"]) == 3
    assert {i["priority"] for i in ask(c, h, "Show me all P2 complaints")["items"]} == {"P2"}


def test_chatbot_queries(auth):
    c, h = auth
    assert "P1 – CRITICAL" in ask(c, h, "What are the differences between P1, P2, P3 and P4?")["reply"]
    imm = ask(c, h, "Which complaints require immediate attention?")
    assert imm["items"] and all(i["priority"] == "P1" and i["status"] not in ("Resolved", "Closed") for i in imm["items"])
    unresolved = ask(c, h, "Which complaints are still unresolved?")
    assert all(i["status"] not in ("Resolved", "Closed") for i in unresolved["items"])
    assert ask(c, h, "Which complaints are waiting for action?")["items"]
    assert all(i["overdue"] for i in ask(c, h, "Show me the complaints that are overdue")["items"])


def test_chatbot_classifies_description(auth):
    c, h = auth
    r = ask(c, h, "Hospital is waiting for urgent insurance authorisation for emergency surgery")
    s = r["suggestion"]
    assert s["priority"] == "P1" and s["explanation"] and s["next_action"] and "missing_info" in s
    assert "Suggested priority: P1" in r["reply"]


def test_chatbot_description_not_mistaken_for_list_query(auth):
    c, h = auth
    r = ask(c, h, "Reimbursement pending for 75 days")
    assert r.get("suggestion") and r["suggestion"]["priority"] == "P2"


def test_chatbot_complaint_questions(auth):
    c, h = auth
    assert "CS1001 is P1" in ask(c, h, "Why is CS1001 P1?")["reply"]
    assert "Next step for CS1001" in ask(c, h, "What should I do next for CS1001?")["reply"]
    assert "Next step for CS1002" in ask(c, h, "What should I do next for this complaint?", ctx="CS1002")["reply"]
    assert "could not find" in ask(c, h, "Why is CS9999 P1?")["reply"]


def test_chat_history_saved(auth, app):
    c, h = auth
    ask(c, h, "Give me all P1 complaints")
    conn = db.get_conn(app.config["DATABASE"])
    assert conn.execute("SELECT COUNT(*) FROM ChatHistory").fetchone()[0] == 2


def test_ai_failure_falls_back(monkeypatch, app):
    import config
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "bad-key")
    conn = db.get_conn(app.config["DATABASE"])
    r = chatbot.answer(conn, "Hospital is waiting for urgent insurance authorisation for emergency surgery")
    assert r["suggestion"]["priority"] == "P1" and r["ai_summary"] is None


def test_ai_output_with_other_priority_is_rejected(monkeypatch):
    import config
    from services import ai_client

    class Block:
        type, text = "text", "This should be P4."

    class Msg:
        content = [Block()]

    class Client:
        def __init__(self, **kw):
            self.messages = self

        def create(self, **kw):
            return Msg()

    import types
    fake = types.SimpleNamespace(Anthropic=Client)
    monkeypatch.setitem(sys.modules, "anthropic", fake)
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "k")
    assert ai_client.rephrase("facts", allowed_priority="P1") is None
    assert ai_client.rephrase("facts", allowed_priority="P4") == "This should be P4."


# ------------------------------------------------------------ persistence
def test_data_persists_after_restart(tmp_path):
    path = str(tmp_path / "p.db")
    app1 = create_app(path, testing=True)
    c = app1.test_client()
    login(c)
    c.get("/dashboard")
    with c.session_transaction() as s:
        h = {"X-CSRF-Token": s["csrf"]}
    cid = make(c, h).get_json()["complaint_id"]
    app2 = create_app(path, testing=True)  # simulated restart, must not reseed or wipe
    conn = db.get_conn(path)
    assert conn.execute("SELECT COUNT(*) FROM Complaints").fetchone()[0] == 13
    assert conn.execute("SELECT 1 FROM Complaints WHERE complaint_id=?", (cid,)).fetchone()


def test_guidelines_add_and_trust_page(auth):
    c, h = auth
    r = c.post("/api/guidelines", json={"source_type": "Escalation Policy", "title": "Real policy", "content": "Text", "priority_level": "P1"}, headers=h)
    assert r.status_code == 200
    page = c.get("/trust").data
    assert b"Why Should You Trust CareShield?" in page and b"We Use Actual Company Data" in page and b"Real policy" in page
    assert c.post("/api/guidelines", json={"source_type": "Bad", "title": "t", "content": "c"}, headers=h).status_code == 400
