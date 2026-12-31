import os
import sqlite3
from datetime import datetime
from functools import wraps
from contextlib import contextmanager
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # Render has no desktop display
import matplotlib.pyplot as plt
import pandas as pd
from flask import (
    Flask, render_template, request, redirect, url_for,
    session, abort
)
from markupsafe import escape

# -------------------------------------------------
# APP CONFIGURATION
# -------------------------------------------------
app = Flask(__name__)

def required_env(name):
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(
            f"Missing environment variable: {name}. "
            "Add it in Render > Environment."
        )
    return value

app.secret_key = required_env("SECRET_KEY")
QR_SECRET = required_env("QR_SECRET")
ADMIN_PASSWORD = required_env("ADMIN_PASSWORD")

# Department passwords are stored in Render environment variables.
DEPARTMENT_PASSWORDS = {
    "General Medicine": required_env("GENERAL_MEDICINE_PASSWORD"),
    "Cardiology": required_env("CARDIOLOGY_PASSWORD"),
    "Pediatrics": required_env("PEDIATRICS_PASSWORD"),
    "Orthopedic": required_env("ORTHOPEDIC_PASSWORD"),
    "ENT": required_env("ENT_PASSWORD"),
}

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "true").lower() == "true",
    MAX_CONTENT_LENGTH=2 * 1024 * 1024,
)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
STATIC_DIR.mkdir(exist_ok=True)

# On Render, set DATABASE_PATH to a path on a mounted persistent disk
# if you have one. Otherwise SQLite data is temporary on the free instance.
DATABASE_PATH = os.environ.get("DATABASE_PATH", str(BASE_DIR / "hospital.db"))

# -------------------------------------------------
# QUEUE CONFIGURATION
# -------------------------------------------------
DEPT_TIMES = {
    "General Medicine": 15,
    "Cardiology": 30,
    "Pediatrics": 20,
    "Orthopedic": 20,
    "ENT": 15,
}

MORNING_LIMITS = {
    "General Medicine": 20,
    "Cardiology": 10,
    "Pediatrics": 15,
    "Orthopedic": 12,
    "ENT": 8,
}

EVENING_LIMITS = {
    "General Medicine": 25,
    "Cardiology": 2,
    "Pediatrics": 18,
    "Orthopedic": 15,
    "ENT": 10,
}

@contextmanager
def get_db():
    conn = sqlite3.connect(DATABASE_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS patients (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                age INTEGER NOT NULL,
                department TEXT NOT NULL,
                token TEXT NOT NULL,
                is_emergency TEXT NOT NULL,
                reg_time TEXT NOT NULL,
                status TEXT NOT NULL,
                visit_date TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_patients_date_dept
            ON patients(visit_date, department)
        """)

init_db()

def get_current_slot():
    hour = datetime.now().hour
    if 9 <= hour < 14:
        return "Morning"
    if 16 <= hour < 24:
        return "Evening"
    return "Closed"

def generate_token_id(department, conn):
    prefixes = {
        "General Medicine": "G",
        "Cardiology": "C",
        "Pediatrics": "P",
        "Orthopedic": "O",
        "ENT": "E",
    }
    prefix = prefixes.get(department, "X")
    today = datetime.now().strftime("%Y-%m-%d")
    row = conn.execute(
        "SELECT COUNT(*) AS total FROM patients WHERE department=? AND visit_date=?",
        (department, today),
    ).fetchone()
    return f"{prefix}-{101 + row['total']}"

def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped

def doctor_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        logged_department = session.get("doctor_department")
        requested_department = kwargs.get("dept")
        if not logged_department or (
            requested_department and requested_department != logged_department
        ):
            return redirect(url_for("doctor_login"))
        return view(*args, **kwargs)
    return wrapped

# -------------------------------------------------
# HOME AND PATIENT REGISTRATION
# -------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")

@app.route("/registration/<key>", methods=["GET", "POST"])
def registration(key):
    if key != QR_SECRET:
        abort(403, description="Access denied. Please scan the hospital QR code.")

    if request.method == "GET":
        return render_template("registration.html")

    p_name = (request.form.get("name") or "").strip()
    p_age = (request.form.get("age") or "").strip()
    p_dept = (request.form.get("dept") or "").strip()
    p_emer_type = (request.form.get("emergency_type") or "").strip()

    if not p_name or not p_name.replace(" ", "").isalpha():
        return "<h1>Error: Name must contain only alphabets.</h1>", 400
    if not p_age.isdigit() or int(p_age) <= 0 or int(p_age) > 120:
        return "<h1>Error: Enter a valid age.</h1>", 400
    if p_dept not in DEPT_TIMES:
        return "<h1>Error: Valid department selection is required.</h1>", 400

    is_critical = p_emer_type in ["Heart Attack", "Accident", "Severe Bleeding"]
    current_slot = get_current_slot()

    if not is_critical and current_slot == "Closed":
        return f"""
        <!doctype html><html><head><title>Hospital Closed</title>
        <script src="https://cdn.tailwindcss.com"></script></head>
        <body class="min-h-screen flex items-center justify-center bg-slate-100 p-4">
        <div class="bg-white rounded-3xl shadow-xl p-7 max-w-md w-full text-center">
          <div class="text-5xl mb-4">🏥</div>
          <h1 class="text-3xl font-bold text-slate-800">OPD Closed</h1>
          <p class="text-slate-500 mt-2">Registration is currently unavailable.</p>
          <div class="mt-6 bg-slate-50 rounded-2xl p-5 text-left">
            <p class="mb-3">Morning: <b>9 AM - 2 PM</b></p>
            <p>Evening: <b>4 PM - 12 AM</b></p>
          </div>
          <div class="mt-5 border rounded-2xl p-5 text-left">
            <p><b>Name:</b> {escape(p_name)}</p>
            <p><b>Department:</b> {escape(p_dept)}</p>
            <p><b>Expected wait:</b> Approx. 2 Hours</p>
          </div>
          <a href="/" class="inline-block mt-6 bg-blue-600 text-white px-6 py-3 rounded-xl">Back to Home</a>
        </div></body></html>
        """

    today = datetime.now().strftime("%Y-%m-%d")

    with get_db() as conn:
        existing = conn.execute("""
            SELECT token FROM patients
            WHERE lower(name)=lower(?) AND age=? AND department=? AND visit_date=?
            LIMIT 1
        """, (p_name, int(p_age), p_dept, today)).fetchone()

        if existing:
            return f"""
            <!doctype html><html><head><script src="https://cdn.tailwindcss.com"></script></head>
            <body class="bg-slate-100 flex items-center justify-center min-h-screen">
            <div class="bg-white p-8 rounded-3xl shadow-xl text-center max-w-md">
              <h1 class="text-2xl font-bold text-red-600 mb-4">Patient Already Registered</h1>
              <p class="text-slate-600 mb-5">A token is already generated for this patient today.</p>
              <div class="bg-blue-50 p-5 rounded-2xl mb-5">
                <p><b>Name:</b> {escape(p_name)}</p><p><b>Age:</b> {int(p_age)}</p>
                <p><b>Department:</b> {escape(p_dept)}</p><p><b>Existing Token:</b> {escape(existing['token'])}</p>
              </div><a href="/" class="bg-blue-600 text-white px-6 py-3 rounded-xl">Back to Home</a>
            </div></body></html>
            """

        if not is_critical:
            row = conn.execute("""
                SELECT COUNT(*) AS total FROM patients
                WHERE department=? AND visit_date=? AND is_emergency='No'
            """, (p_dept, today)).fetchone()
            patient_count = row["total"]
            department_limit = (
                MORNING_LIMITS[p_dept] if current_slot == "Morning"
                else EVENING_LIMITS[p_dept]
            )
            if patient_count >= department_limit:
                return f"""
                <!doctype html><html><head><script src="https://cdn.tailwindcss.com"></script></head>
                <body class="bg-slate-100 flex items-center justify-center min-h-screen">
                <div class="bg-white p-8 rounded-3xl shadow-xl text-center max-w-md">
                  <h1 class="text-2xl font-bold text-red-600 mb-4">{current_slot} Slot Full</h1>
                  <p class="text-slate-600 mb-5">Today's {current_slot.lower()} slot for <b>{escape(p_dept)}</b> is full.</p>
                  <p class="text-slate-500 mb-6">Maximum limit: <b>{department_limit}</b> patients</p>
                  <a href="/" class="bg-blue-600 text-white px-6 py-3 rounded-xl">Back to Home</a>
                </div></body></html>
                """, 429

            ahead_row = conn.execute("""
                SELECT COUNT(*) AS total FROM patients
                WHERE department=? AND is_emergency='No' AND visit_date=?
            """, (p_dept, today)).fetchone()
            patients_ahead = ahead_row["total"]
            total_wait_time = patients_ahead * DEPT_TIMES[p_dept]
            display_msg = f"Estimated wait: {total_wait_time} mins"
        else:
            total_wait_time = 0
            patients_ahead = 0
            display_msg = "PRIORITY ENTRY: Please proceed to the ER immediately!"

        p_token = generate_token_id(p_dept, conn)
        p_time = datetime.now().strftime("%H:%M")
        p_emer_status = "Yes" if is_critical else "No"

        conn.execute("""
            INSERT INTO patients
            (name, age, department, token, is_emergency, reg_time, status, visit_date)
            VALUES (?, ?, ?, ?, ?, ?, 'Waiting', ?)
        """, (p_name, int(p_age), p_dept, p_token, p_emer_status, p_time, today))

    return redirect(url_for(
        "token_page", token=p_token, wait_time=total_wait_time,
        ahead=patients_ahead, msg=display_msg, dept=p_dept, name=p_name
    ))

# -------------------------------------------------
# TOKEN PAGE AND TOKEN STATUS
# -------------------------------------------------
@app.route("/token")
def token_page():
    token = request.args.get("token", "")
    wait_time = request.args.get("wait_time", "0")
    ahead = request.args.get("ahead", "0")
    msg = request.args.get("msg", "")
    patient_dept = request.args.get("dept", "")
    name = request.args.get("name", "")

    with get_db() as conn:
        current_tokens = {}
        for department in DEPT_TIMES:
            row = conn.execute("""
                SELECT token FROM patients
                WHERE department=? AND status='Called'
                ORDER BY id DESC LIMIT 1
            """, (department,)).fetchone()
            current_tokens[department] = row["token"] if row else "Waiting..."

    return render_template(
        "token.html", token=token, wait_time=wait_time, ahead=ahead,
        msg=msg, dept=patient_dept, name=name,
        current_tokens=current_tokens,
        is_emergency="Yes" if msg.startswith("PRIORITY") else "No"
    )

@app.route("/check_token", methods=["GET", "POST"])
def check_token():
    if request.method == "POST":
        token = (request.form.get("token") or "").strip().upper()
        with get_db() as conn:
            patient = conn.execute("""
                SELECT name, department, status FROM patients WHERE token=?
                ORDER BY id DESC LIMIT 1
            """, (token,)).fetchone()

        if patient:
            return f"""
            <!doctype html><html><head><script src="https://cdn.tailwindcss.com"></script></head>
            <body class="bg-slate-100 min-h-screen flex items-center justify-center">
            <div class="bg-white p-8 rounded-3xl shadow-xl text-center max-w-md">
              <h1 class="text-3xl font-black text-slate-800 mb-4">Token Status</h1>
              <p class="text-xl font-bold text-blue-600 mb-4">{escape(token)}</p>
              <p><b>Name:</b> {escape(patient['name'])}</p>
              <p><b>Department:</b> {escape(patient['department'])}</p>
              <p><b>Status:</b> {escape(patient['status'])}</p>
              <a href="/" class="inline-block mt-5 bg-blue-600 text-white px-6 py-3 rounded-xl">Home</a>
            </div></body></html>
            """
        return "<h2 style='text-align:center;margin-top:100px'>Token not found.<br><a href='/check_token'>Try Again</a></h2>", 404

    return """
    <!doctype html><html><head><script src="https://cdn.tailwindcss.com"></script></head>
    <body class="bg-slate-100 min-h-screen flex items-center justify-center">
    <div class="bg-white p-8 rounded-3xl shadow-xl max-w-md w-full">
      <h1 class="text-3xl font-black text-slate-800 mb-5 text-center">Check Token Status</h1>
      <form method="POST">
        <input name="token" placeholder="Enter token e.g. G-101" class="w-full p-4 border rounded-xl mb-5" required>
        <button class="w-full bg-blue-600 text-white py-3 rounded-xl font-bold">Check Status</button>
      </form>
      <a href="/" class="block text-center mt-5 text-blue-600 font-semibold">Back to Home</a>
    </div></body></html>
    """

# -------------------------------------------------
# DOCTOR LOGIN AND DEPARTMENT DASHBOARD
# -------------------------------------------------
@app.route("/doctor_login", methods=["GET", "POST"])
def doctor_login():
    if request.method == "POST":
        department = request.form.get("department", "")
        password = request.form.get("password", "")
        if department in DEPARTMENT_PASSWORDS and DEPARTMENT_PASSWORDS[department] == password:
            session.clear()
            session["doctor_department"] = department
            return redirect(url_for("department_dashboard", dept=department))
        return "<h2 style='color:red;text-align:center;margin-top:50px'>Invalid department or password</h2><p style='text-align:center'><a href='/doctor_login'>Try Again</a></p>", 401

    return """
    <!doctype html><html><head><title>Doctor Login</title><script src="https://cdn.tailwindcss.com"></script></head>
    <body class="bg-slate-100 min-h-screen flex items-center justify-center">
    <div class="bg-white p-8 rounded-3xl shadow-xl w-full max-w-md">
      <h1 class="text-3xl font-black text-slate-800 mb-6 text-center">Doctor Login</h1>
      <form method="POST" class="space-y-5">
        <div><label class="font-semibold text-slate-600">Department</label>
          <select name="department" class="w-full mt-2 p-3 border rounded-xl">
            <option>General Medicine</option><option>Cardiology</option>
            <option>Pediatrics</option><option>Orthopedic</option><option>ENT</option>
          </select>
        </div>
        <div><label class="font-semibold text-slate-600">Password</label>
          <input type="password" name="password" required class="w-full mt-2 p-3 border rounded-xl">
        </div>
        <button class="w-full bg-blue-600 text-white py-3 rounded-xl font-bold">Login</button>
      </form>
      <a href="/" class="block text-center mt-5 text-blue-600 font-semibold">Back to Home</a>
    </div></body></html>
    """

@app.route("/department/<dept>")
@doctor_required
def department_dashboard(dept):
    if dept not in DEPT_TIMES:
        abort(404)

    with get_db() as conn:
        total_patients = conn.execute(
            "SELECT COUNT(*) AS n FROM patients WHERE department=?", (dept,)
        ).fetchone()["n"]
        waiting_count = conn.execute(
            "SELECT COUNT(*) AS n FROM patients WHERE department=? AND status='Waiting'", (dept,)
        ).fetchone()["n"]
        called_count = conn.execute(
            "SELECT COUNT(*) AS n FROM patients WHERE department=? AND status='Called'", (dept,)
        ).fetchone()["n"]
        df = pd.read_sql_query("""
            SELECT id, name, age, token, is_emergency, reg_time, status
            FROM patients WHERE department=? ORDER BY id ASC
        """, conn, params=(dept,))

    graph_path = STATIC_DIR / f"department_{DEPT_TIMES[dept]}_status_graph.png"
    # Use a department-specific filename so departments do not overwrite one another.
    safe_dept = "".join(c.lower() if c.isalnum() else "_" for c in dept)
    graph_path = STATIC_DIR / f"{safe_dept}_status_graph.png"

    plt.figure(figsize=(5, 5))
    if waiting_count + called_count:
        plt.pie(
            [waiting_count, called_count], labels=["Waiting", "Called"],
            autopct="%1.1f%%", startangle=90,
            wedgeprops={"width": 0.4}, textprops={"fontsize": 11}
        )
    else:
        plt.text(0.5, 0.5, "No Data", ha="center", va="center", fontsize=16)
        plt.axis("off")
    plt.title(f"{dept} Patient Status", fontsize=14, fontweight="bold")
    plt.savefig(graph_path, bbox_inches="tight", transparent=True)
    plt.close()

    table_html = df.to_html(
        classes="table-auto w-full border-collapse text-sm",
        index=False, border=0, escape=True
    )
    return f"""
    <!doctype html><html><head><meta http-equiv="refresh" content="5">
    <title>{escape(dept)} Dashboard</title><script src="https://cdn.tailwindcss.com"></script>
    <style>table{{width:100%;border-collapse:collapse}}th{{background:#2563eb;color:white;padding:12px;text-align:left}}td{{padding:12px;border-bottom:1px solid #e5e7eb}}tr:nth-child(even){{background:#f8fafc}}</style>
    </head><body class="bg-slate-100 p-8 font-sans">
      <h1 class="text-4xl font-black text-slate-800 mb-3">{escape(dept)} Doctor Dashboard</h1>
      <p class="text-sm text-slate-500 mb-4">Auto-refreshing every 5 seconds</p>
      <div class="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
        <div class="bg-white p-6 rounded-3xl shadow-xl"><h2 class="text-slate-500 font-bold">Total Patients</h2><p class="text-5xl font-black text-blue-700 mt-3">{total_patients}</p></div>
        <div class="bg-white p-6 rounded-3xl shadow-xl"><h2 class="text-slate-500 font-bold">Waiting</h2><p class="text-5xl font-black text-yellow-600 mt-3">{waiting_count}</p></div>
        <div class="bg-white p-6 rounded-3xl shadow-xl"><h2 class="text-slate-500 font-bold">Called</h2><p class="text-5xl font-black text-green-600 mt-3">{called_count}</p></div>
      </div>
      <div class="bg-white p-6 rounded-3xl shadow-xl mb-8">
        <h2 class="text-2xl font-black text-slate-800 mb-5">Department Status Graph</h2>
        <img src="/static/{safe_dept}_status_graph.png" class="w-full max-w-md mx-auto">
      </div>
      <div class="bg-white p-6 rounded-3xl shadow-xl mb-8 overflow-auto">
        <div class="flex justify-between items-center mb-5">
          <h2 class="text-2xl font-black text-slate-800">Patient Details</h2>
          <form method="POST" action="/call_next/{dept}">
            <button class="bg-green-600 text-white px-6 py-3 rounded-xl font-bold">Call Next Patient</button>
          </form>
        </div>
        {table_html}
      </div>
      <div class="flex gap-4 flex-wrap">
        <a href="/logout" class="bg-slate-700 text-white px-6 py-3 rounded-xl font-bold">Logout</a>
        <a href="/" class="bg-blue-600 text-white px-6 py-3 rounded-xl font-bold">Home</a>
      </div>
    </body></html>
    """

@app.route("/call_next/<dept>", methods=["POST"])
@doctor_required
def call_next(dept):
    if dept not in DEPT_TIMES:
        abort(404)
    with get_db() as conn:
        patient = conn.execute("""
            SELECT id FROM patients
            WHERE department=? AND status='Waiting'
            ORDER BY CASE WHEN is_emergency='Yes' THEN 0 ELSE 1 END, id ASC
            LIMIT 1
        """, (dept,)).fetchone()
        if patient:
            conn.execute("UPDATE patients SET status='Called' WHERE id=?", (patient["id"],))
    return redirect(url_for("department_dashboard", dept=dept))

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

# -------------------------------------------------
# ADMIN LOGIN AND DASHBOARD
# -------------------------------------------------
@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        if request.form.get("password", "") == ADMIN_PASSWORD:
            session.clear()
            session["is_admin"] = True
            return redirect(url_for("admin_panel"))
        return "<h2>Wrong Password</h2><a href='/admin_login'>Try Again</a>", 401

    return """
    <!doctype html><html><head><script src="https://cdn.tailwindcss.com"></script></head>
    <body class="bg-slate-100 min-h-screen flex items-center justify-center">
    <div class="bg-white p-8 rounded-3xl shadow-xl max-w-md w-full">
      <h1 class="text-3xl font-black mb-5 text-center">Admin Login</h1>
      <form method="POST">
        <input type="password" name="password" placeholder="Enter admin password"
          class="w-full p-4 border rounded-xl mb-5" required>
        <button class="w-full bg-blue-600 text-white py-3 rounded-xl font-bold">Login</button>
      </form>
      <a href="/" class="block text-center mt-5 text-blue-600 font-semibold">Back to Home</a>
    </div></body></html>
    """

@app.route("/admin")
@admin_required
def admin_panel():
    with get_db() as conn:
        total_patients = conn.execute("SELECT COUNT(*) AS n FROM patients").fetchone()["n"]
        emergency_count = conn.execute(
            "SELECT COUNT(*) AS n FROM patients WHERE is_emergency='Yes'"
        ).fetchone()["n"]
        dept_data = conn.execute("""
            SELECT department, COUNT(*) FROM patients GROUP BY department
        """).fetchall()
        df = pd.read_sql_query("SELECT * FROM patients ORDER BY id DESC", conn)
        current_tokens = {}
        for dept in DEPT_TIMES:
            row = conn.execute("""
                SELECT token FROM patients WHERE department=? AND status='Called'
                ORDER BY id DESC LIMIT 1
            """, (dept,)).fetchone()
            current_tokens[dept] = row["token"] if row else "Waiting..."

    departments = [row[0] for row in dept_data]
    counts = [row[1] for row in dept_data]
    plt.figure(figsize=(8, 8))
    if counts and sum(counts):
        plt.pie(
            counts, labels=departments, autopct="%1.1f%%", startangle=90,
            wedgeprops={"width": 0.4}, textprops={"fontsize": 12}
        )
    else:
        plt.text(0.5, 0.5, "No patient data", ha="center", va="center", fontsize=16)
        plt.axis("off")
    plt.title("Department Wise Patients", fontsize=18, fontweight="bold")
    plt.savefig(STATIC_DIR / "department_graph.png", bbox_inches="tight", transparent=True)
    plt.close()

    dept_html = "".join(
        f'<div class="bg-blue-100 p-4 rounded-2xl shadow"><h3 class="text-lg font-bold text-slate-700">{escape(row[0])}</h3><p class="text-3xl font-black text-blue-700">{row[1]}</p></div>'
        for row in dept_data
    )
    table_html = df.to_html(
        classes="table-auto w-full border-collapse text-sm",
        index=False, border=0, escape=True
    )
    return f"""
    <!doctype html><html><head><title>MediQueue Dashboard</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <style>table{{width:100%;border-collapse:collapse}}th{{background:#2563eb;color:white;padding:14px;text-align:left}}td{{padding:12px;border-bottom:1px solid #e5e7eb}}tr:nth-child(even){{background:#f8fafc}}tr:hover{{background:#dbeafe}}</style>
    </head><body class="bg-slate-100 p-8 font-sans">
      <h1 class="text-4xl font-black text-slate-800 mb-8">MediQueue Dashboard</h1>
      <div class="grid grid-cols-1 md:grid-cols-2 gap-6 mb-8">
        <div class="bg-white p-6 rounded-3xl shadow-xl"><h2 class="text-xl font-bold text-slate-600">Total Patients</h2><p class="text-5xl font-black text-blue-700 mt-3">{total_patients}</p></div>
        <div class="bg-white p-6 rounded-3xl shadow-xl"><h2 class="text-xl font-bold text-slate-600">Emergency Cases</h2><p class="text-5xl font-black text-red-600 mt-3">{emergency_count}</p></div>
      </div>
      <h2 class="text-2xl font-black text-slate-800 mb-4">Department Queue</h2>
      <div class="grid grid-cols-2 md:grid-cols-3 gap-5 mb-10">{dept_html}</div>
      <div class="bg-white p-6 rounded-3xl shadow-xl mb-10">
        <h2 class="text-2xl font-black text-slate-800 mb-5">Department Analytics</h2>
        <img src="/static/department_graph.png" class="rounded-2xl shadow-lg w-full">
      </div>
      <div class="bg-white p-6 rounded-3xl shadow-xl overflow-auto">
        <h2 class="text-2xl font-black text-slate-800 mb-5">Live Patient Queue</h2>{table_html}
      </div>
      <div class="mt-8 flex gap-5 flex-wrap">
        <a href="/doctor_login" class="bg-green-600 text-white px-6 py-3 rounded-2xl font-bold">Doctor Login</a>
        <a href="/clear" class="bg-red-600 text-white px-6 py-3 rounded-2xl font-bold">Clear History</a>
        <a href="/logout" class="bg-slate-700 text-white px-6 py-3 rounded-2xl font-bold">Logout</a>
        <a href="/" class="bg-blue-600 text-white px-6 py-3 rounded-2xl font-bold">Home</a>
      </div>
    </body></html>
    """

@app.route("/clear", methods=["GET", "POST"])
@admin_required
def clear_database():
    if request.method == "POST":
        with get_db() as conn:
            conn.execute("DELETE FROM patients")
            conn.execute("DELETE FROM sqlite_sequence WHERE name='patients'")
        return """
        <!doctype html><html><head><script src="https://cdn.tailwindcss.com"></script></head>
        <body class="bg-slate-100 flex items-center justify-center min-h-screen">
        <div class="bg-white p-8 rounded-3xl shadow-xl text-center">
          <h1 class="text-3xl font-bold text-green-600 mb-4">History Cleared</h1>
          <p class="text-slate-600 mb-5">Database reset successfully.</p>
          <a href="/admin" class="bg-blue-600 text-white px-6 py-3 rounded-xl">Back to Dashboard</a>
        </div></body></html>
        """
    return """
    <!doctype html><html><head><script src="https://cdn.tailwindcss.com"></script></head>
    <body class="bg-slate-100 flex items-center justify-center min-h-screen">
    <div class="bg-white p-8 rounded-3xl shadow-xl text-center max-w-md">
      <h2 class="text-2xl font-bold text-red-600 mb-4">Delete All Patient History?</h2>
      <p class="text-slate-500 mb-6">This action cannot be undone.</p>
      <form method="POST"><button type="submit" class="bg-red-600 text-white px-6 py-3 rounded-xl font-semibold">Clear Database</button></form>
      <a href="/admin" class="block mt-5 text-blue-600">Cancel</a>
    </div></body></html>
    """

@app.errorhandler(403)
def forbidden(error):
    return f"<h1>403 - Access denied</h1><p>{escape(error.description)}</p><a href='/'>Home</a>", 403

@app.errorhandler(404)
def not_found(error):
    return "<h1>404 - Page not found</h1><a href='/'>Home</a>", 404

if __name__ == "__main__":
    # Local development only. Render starts the app with Gunicorn.
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
