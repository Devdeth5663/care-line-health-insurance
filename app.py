"""CareShield Health Insurance – employee complaint prioritisation app (Flask + SQLite)."""
import hmac
import secrets
import time
from functools import wraps

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template, request,
                   session, url_for)

import config
import db
from services import chatbot, complaints, reminders
from services.priority_rules import CATEGORIES, PRIORITIES

MAX_FAILED_LOGINS = 5
LOCKOUT_SECONDS = 60


def create_app(db_path: str | None = None, testing: bool = False) -> Flask:
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=config.SECRET_KEY,
        DATABASE=db_path or config.DATABASE_PATH,
        TESTING=testing,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    db.init_db(app.config["DATABASE"])
    failed = {}  # ip -> (count, first_failure_time); in-memory demo throttle

    # ------------------------------------------------------------------ helpers
    def conn():
        if "db" not in g:
            g.db = db.get_conn(app.config["DATABASE"])
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        c = g.pop("db", None)
        if c is not None:
            c.close()

    def login_required(view):
        @wraps(view)
        def wrapped(*a, **kw):
            if not session.get("employee_id"):
                if request.path.startswith("/api/"):
                    return jsonify(error="Authentication required."), 401
                return redirect(url_for("login", next=request.path))
            return view(*a, **kw)
        return wrapped

    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        return session["csrf"]

    @app.before_request
    def check_csrf():
        if request.method == "POST":
            sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
            if not sent or not hmac.compare_digest(sent, session.get("csrf", "")):
                if request.path.startswith("/api/"):
                    return jsonify(error="Invalid or missing security token. Reload the page."), 400
                abort(400)

    @app.after_request
    def security_headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.context_processor
    def inject_globals():
        ctx = {"csrf_token": csrf_token, "priorities": PRIORITIES, "statuses": config.STATUSES,
               "current_user": session.get("employee_id"), "user_name": session.get("name")}
        if session.get("employee_id"):
            items = reminders.pending(conn())
            ctx["pending_count"] = len(items)
            ctx["p1_open_count"] = sum(1 for i in items if i["priority"] == "P1")
            ctx["overdue_count"] = sum(1 for i in items if i["overdue"])
        return ctx

    def employees():
        return [dict(r) for r in conn().execute("SELECT employee_id, name, department FROM Employees WHERE active=1 ORDER BY name")]

    def assignees():
        names = [e["name"] for e in employees()]
        depts = sorted({e["department"] for e in employees()})
        return names + depts

    def json_body():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise complaints.ValidationError("Request body must be JSON.")
        return data

    def api(fn):
        """Wrap API handlers: translate service errors into JSON responses."""
        @wraps(fn)
        @login_required
        def wrapped(*a, **kw):
            try:
                return jsonify(fn(*a, **kw))
            except complaints.ValidationError as e:
                return jsonify(error=str(e)), 400
            except LookupError as e:
                return jsonify(error=str(e)), 404
        return wrapped

    # --------------------------------------------------------------------- auth
    @app.route("/")
    def index():
        return redirect(url_for("dashboard" if session.get("employee_id") else "login"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if session.get("employee_id"):
            return redirect(url_for("dashboard"))
        error = None
        if request.method == "POST":
            ip = request.remote_addr or "?"
            count, first = failed.get(ip, (0, 0))
            if count >= MAX_FAILED_LOGINS and time.time() - first < LOCKOUT_SECONDS:
                error = "Too many failed attempts. Please wait a minute and try again."
            else:
                emp = request.form.get("employee_id", "").strip()
                pw = request.form.get("password", "")
                ok = (hmac.compare_digest(emp.encode(), config.DEMO_EMPLOYEE_ID.encode())
                      & hmac.compare_digest(pw.encode(), config.DEMO_PASSWORD.encode()))
                if ok:
                    failed.pop(ip, None)
                    row = conn().execute("SELECT name FROM Employees WHERE employee_id = ?", (emp,)).fetchone()
                    session.clear()
                    session["employee_id"] = emp
                    session["name"] = row["name"] if row else emp
                    nxt = request.args.get("next", "")
                    return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("dashboard"))
                if count == 0 or time.time() - first >= LOCKOUT_SECONDS:
                    count, first = 0, time.time()
                failed[ip] = (count + 1, first)
                error = "Incorrect Employee ID or password."
        return render_template("login.html", error=error), (401 if error else 200)

    @app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        session.clear()
        flash("You have been logged out.")
        return redirect(url_for("login"))

    # -------------------------------------------------------------------- pages
    @app.route("/dashboard")
    @login_required
    def dashboard():
        return render_template("dashboard.html", stats=complaints.stats(conn()), rem=reminders.reminders(conn()))

    @app.route("/complaints")
    @login_required
    def complaint_list():
        f = {k: request.args.get(k, "").strip() for k in ("q", "priority", "status")}
        rows = complaints.list_complaints(conn(), f["q"], f["priority"], f["status"])
        return render_template("complaints.html", rows=rows, f=f)

    @app.route("/complaints/new")
    @login_required
    def complaint_new():
        return render_template("complaint_new.html", categories=CATEGORIES, assignees=assignees())

    @app.route("/complaints/<cid>")
    @login_required
    def complaint_detail(cid):
        try:
            d = complaints.detail(conn(), cid)
        except LookupError:
            abort(404)
        suggestion = chatbot.suggest(conn(), d["complaint"]["description"])
        return render_template("complaint_detail.html", d=d, suggestion=suggestion, assignees=assignees())

    @app.route("/pending")
    @login_required
    def pending_page():
        return render_template("pending.html", rem=reminders.reminders(conn()), items=reminders.pending(conn()))

    @app.route("/chat")
    @login_required
    def chat_page():
        history = [dict(r) for r in conn().execute("SELECT role, message FROM ChatHistory ORDER BY id DESC LIMIT 20")][::-1]
        return render_template("chat.html", history=history, ai_enabled=bool(config.ANTHROPIC_API_KEY),
                               context_id=request.args.get("complaint", ""))

    @app.route("/trust")
    @login_required
    def trust():
        guides = [dict(r) for r in conn().execute("SELECT * FROM CompanyGuidelines ORDER BY source_type, id")]
        counts = conn().execute("SELECT COUNT(*) n, SUM(is_sample) s FROM Complaints").fetchone()
        real_guides = sum(1 for gd in guides if not gd["is_sample"])
        return render_template("trust.html", guides=guides, complaint_total=counts["n"], complaint_sample=counts["s"] or 0,
                               real_guides=real_guides, source_types=["Escalation Policy", "Claim Processing Guideline",
                                                                      "Resolution Timeline", "Historical Decision"])

    # ---------------------------------------------------------------------- API
    @app.route("/api/reminders")
    @api
    def api_reminders():
        return reminders.reminders(conn())

    @app.route("/api/classify", methods=["POST"])
    @api
    def api_classify():
        text = (json_body().get("description") or "").strip()
        if len(text) < 10:
            raise complaints.ValidationError("Enter a description of at least 10 characters.")
        return chatbot.suggest(conn(), text[:2000])

    @app.route("/api/complaints", methods=["POST"])
    @api
    def api_create():
        return complaints.create(conn(), json_body(), session["employee_id"])

    @app.route("/api/complaints/<cid>/status", methods=["POST"])
    @api
    def api_status(cid):
        d = json_body()
        return complaints.change_status(conn(), cid, d.get("status", ""), session["employee_id"], d.get("resolution", ""))

    @app.route("/api/complaints/<cid>/assign", methods=["POST"])
    @api
    def api_assign(cid):
        return complaints.assign(conn(), cid, json_body().get("assigned_to", ""), session["employee_id"])

    @app.route("/api/complaints/<cid>/note", methods=["POST"])
    @api
    def api_note(cid):
        return complaints.add_note(conn(), cid, json_body().get("note", ""), session["employee_id"])

    @app.route("/api/complaints/<cid>/priority", methods=["POST"])
    @api
    def api_priority(cid):
        d = json_body()
        return complaints.override_priority(conn(), cid, d.get("priority", ""), d.get("reason", ""), session["employee_id"])

    @app.route("/api/chat", methods=["POST"])
    @api
    def api_chat():
        d = json_body()
        msg = (d.get("message") or "").strip()
        if not msg:
            raise complaints.ValidationError("Type a message first.")
        if len(msg) > 2000:
            raise complaints.ValidationError("Message is too long (max 2000 characters).")
        ctx = d.get("context_id")
        return chatbot.answer(conn(), msg, ctx if isinstance(ctx, str) else None)

    @app.route("/api/guidelines", methods=["POST"])
    @api
    def api_add_guideline():
        d = json_body()
        title, content = (d.get("title") or "").strip(), (d.get("content") or "").strip()
        source = (d.get("source_type") or "").strip()
        level = (d.get("priority_level") or "").strip() or None
        if source not in ("Escalation Policy", "Claim Processing Guideline", "Resolution Timeline", "Historical Decision"):
            raise complaints.ValidationError("Choose a valid source type.")
        if not title or not content or len(title) > 150 or len(content) > 3000:
            raise complaints.ValidationError("Title and content are required (title ≤150, content ≤3000 characters).")
        if level not in (None, "P1", "P2", "P3", "P4"):
            raise complaints.ValidationError("Invalid priority level.")
        c = conn()
        c.execute("INSERT INTO CompanyGuidelines (source_type, title, content, priority_level, is_sample, created_at) VALUES (?,?,?,?,0,?)",
                  (source, title, content, level, db.now_str()))
        c.commit()
        return {"ok": True}

    @app.errorhandler(404)
    def not_found(_e):
        if request.path.startswith("/api/"):
            return jsonify(error="Not found."), 404
        return render_template("error.html", code=404, message="Page not found."), 404

    @app.errorhandler(400)
    def bad_request(_e):
        return render_template("error.html", code=400, message="Bad request. Please reload the page and try again."), 400

    @app.errorhandler(413)
    def too_large(_e):
        return jsonify(error="Request too large."), 413

    @app.errorhandler(500)
    def server_error(_e):
        if request.path.startswith("/api/"):
            return jsonify(error="Something went wrong on the server."), 500
        return render_template("error.html", code=500, message="Something went wrong."), 500

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000, debug=False)
