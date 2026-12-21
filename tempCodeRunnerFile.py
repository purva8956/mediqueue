from flask import Flask, render_template, request, redirect, url_for
import sqlite3
import pandas as pd
import matplotlib.pyplot as plt
from datetime import datetime

app = Flask(__name__)

QR_SECRET = "hospital2026"

# 1. Configuration (Wait times per department)
DEPT_TIMES = {
    "General Medicine": 15,
    "Cardiology": 30,
    "Pediatrics": 20,
    "Orthopedic": 20,
    "ENT": 15
}

MAX_PATIENTS = 5

def get_current_slot():

    current_hour = datetime.now().hour

    # Morning Slot
    if 9 <= current_hour < 14:
        return "Morning"

    # Evening Slot
    elif 16 <= current_hour < 24:
        return "Evening"

    # Closed Time
    else:
        return "Closed"
# 2. Database Setup
def init_db():
    conn = sqlite3.connect('hospital.db') # Connect to SQLite database (or create it if it doesn't exist)
    cursor = conn.cursor() # Create a cursor object to execute SQL commands .it is a person handling files
# hospital is like cupboard and sqlite3 is to open it
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS patients (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT,
        age INTEGER,
        department TEXT,
        token TEXT,
        is_emergency TEXT,
        reg_time TEXT,
        status TEXT
    )
''')

    conn.commit()
    conn.close()

# Initialize database
init_db()

# 3. Token Generation Logic
def generate_token_id(dept):

    prefixes = {
        "General Medicine": "G",
        "Cardiology": "C",
        "Orthopedic": "O",
        "Pediatrics": "P",
        "ENT": "E"
    }

    prefix = prefixes.get(dept, "G")

    conn = sqlite3.connect('hospital.db')
    cursor = conn.cursor()

    cursor.execute(
        "SELECT COUNT(*) FROM patients WHERE department=?",
        (dept,)
    )

    count = cursor.fetchone()[0]

    conn.close()

    return f"{prefix}-{101 + count}"

# 4. Home Route
@app.route('/')
def index():
    return render_template('index.html')



# 5. Registration Route
@app.route('/registration/<key>', methods=['GET', 'POST'])
def registration(key):

    if key != QR_SECRET:
        return "<h1>Access Denied. Please scan hospital QR code.</h1>"

    if request.method == 'POST':

        # Get form data
        p_name = (request.form.get('name') or '').strip()
        p_age = (request.form.get('age') or '').strip()
        p_dept = (request.form.get('dept') or '').strip()
        p_emer_type = (request.form.get('emergency_type') or '').strip()

        # Validation
        if not p_name or not p_name.replace(" ", "").isalpha():
            return "<h1>Error: Name must contain only alphabets.</h1>", 400

        if not p_age.isdigit() or int(p_age) <= 0:
            return "<h1>Error: Age must be a positive whole number.</h1>", 400

        if not p_dept or p_dept not in DEPT_TIMES:
            return "<h1>Error: Valid department selection is required.</h1>", 400


        # ==============================
        # SLOT CHECKING SYSTEM
        # ==============================

        current_slot = get_current_slot()

        # Emergency patients always allowed
        if p_emer_type not in [
            'Heart Attack',
            'Accident',
            'Severe Bleeding'
        ]:

            # Hospital closed
            if current_slot == "Closed":

                return """
                <h1>
                Hospital OPD is currently closed.<br><br>

                Morning Slot: 9 AM - 2 PM<br>
                Evening Slot: 4 PM - 12 AM
                </h1>
                """

            conn = sqlite3.connect('hospital.db')
            cursor = conn.cursor()

            # Count patients in department
            cursor.execute(
                "SELECT COUNT(*) FROM patients WHERE department=?",
                (p_dept,)
            )

            patient_count = cursor.fetchone()[0]

            # Slot full
            if patient_count >= MAX_PATIENTS:

                conn.close()

                return f"""
                <h1>
                Today's {current_slot} slot for {p_dept} is full.<br><br>

                Please visit in next slot.
                </h1>
                """

            conn.close()


        # ==============================
        # DATABASE CONNECTION
        # ==============================

        conn = sqlite3.connect('hospital.db')
        cursor = conn.cursor()


        # ==============================
        # EMERGENCY LOGIC
        # ==============================

        is_critical = p_emer_type in [
            'Heart Attack',
            'Accident',
            'Severe Bleeding'
        ]

        if is_critical:

            total_wait_time = 0
            patients_ahead = 0

            display_msg = (
                "PRIORITY ENTRY: "
                "Please proceed to the ER immediately!"
            )

        else:

            cursor.execute(
                """
                SELECT COUNT(*) FROM patients
                WHERE department=? AND is_emergency='No'
                """,
                (p_dept,)
            )

            patients_ahead = cursor.fetchone()[0]

            total_wait_time = (
                patients_ahead * DEPT_TIMES.get(p_dept, 15)
            )

            display_msg = (
                f"Estimated wait: {total_wait_time} mins"
            )


        # ==============================
        # TOKEN GENERATION
        # ==============================

        p_token = generate_token_id(p_dept)

        p_time = datetime.now().strftime("%H:%M")
        p_status = "Waiting"

        p_emer_status = 'Yes' if is_critical else 'No'


        # ==============================
        # INSERT INTO DATABASE
        # ==============================

        cursor.execute('''
            INSERT INTO patients
            (name, age, department, token, is_emergency, reg_time, status)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (
            p_name,
            p_age,
            p_dept,
            p_token,
            p_emer_status,
            p_time,
            p_status
        ))

        conn.commit()
        conn.close()


        # ==============================
        # REDIRECT TO TOKEN PAGE
        # ==============================

        return redirect(url_for(
            'token_page',
            token=p_token,
            wait_time=total_wait_time,
            ahead=patients_ahead,
            msg=display_msg,
            dept=p_dept,
            name=p_name
        ))

    return render_template('registration.html')

# 6. Token Page
@app.route('/token')
def token_page():

    token = request.args.get('token')
    wait_time = request.args.get('wait_time')
    ahead = request.args.get('ahead')
    msg = request.args.get('msg')
    dept = request.args.get('dept')
    name = request.args.get('name')

    return render_template(
        'token.html',
        token=token,
        wait_time=wait_time,
        ahead=ahead,
        msg=msg,
        dept=dept,
        name=name
    )


# 7. Admin Dashboard
@app.route('/admin')
def admin_panel():

    conn = sqlite3.connect('hospital.db')

    cursor = conn.cursor()

    # Total patients
    cursor.execute("SELECT COUNT(*) FROM patients")
    total_patients = cursor.fetchone()[0]

    # Emergency patients
    cursor.execute(
        "SELECT COUNT(*) FROM patients WHERE is_emergency='Yes'"
    )
    emergency_count = cursor.fetchone()[0]

    # Department counts
    cursor.execute("""
        SELECT department, COUNT(*)
        FROM patients
        GROUP BY department
    """)
    dept_data = cursor.fetchall()
    dept_labels = []
    # Graph Data
    # ==============================
    # MODERN DONUT CHART
    # ==============================

    departments = []
    counts = []

    for dept, count in dept_data:
        departments.append(dept)
        counts.append(count)

    # Create figure
    plt.figure(figsize=(8, 8))

    # Create donut chart
    plt.pie(
        counts,
        labels=departments,
        autopct='%1.1f%%',
        startangle=90,
        wedgeprops={'width': 0.4},
        textprops={'fontsize': 12}
    )

    # Title
    plt.title(
        "Department Wise Patients",
        fontsize=18,
        fontweight='bold'
    )


    # Save graph
    plt.savefig(
        'static/department_graph.png',
        bbox_inches='tight',
        transparent=True
    )

    plt.close()

    # Patient table
    df = pd.read_sql_query(
        "SELECT * FROM patients ORDER BY id DESC",
        conn
    )


    conn.close()

    dept_html = ""

    for dept, count in dept_data:
       dept_html += f"""
    <div class="bg-blue-100 p-4 rounded-2xl shadow">

    <h3 class="text-lg font-bold text-slate-700">
        {dept}
    </h3>

    <p class="text-3xl font-black text-blue-700">
        {count}
    </p>

    <a href="/call_next/{dept}"
       class="mt-3 inline-block bg-green-600 text-white px-4 py-2 rounded-xl font-bold hover:bg-green-700">
       Call Next
    </a>

    </div>
        """

    html = f"""
    <html>


    <head>
        <title>MediQueue Dashboard</title>
        <script src="https://cdn.tailwindcss.com"></script>
    </head>

    <body class="bg-slate-100 p-8 font-Montserrat">


        <h1 class="text-4xl font-black text-times new roman-800 mb-8">
            MediQueue Dashboard
        </h1>


        <!-- Top Cards -->
        <div class="grid grid-cols-1 md:grid-cols-2 gap-6 mb-8">

            <div class="bg-white p-6 rounded-3xl shadow-xl">
                <h2 class="text-xl font-bold text-times new roman-600">
                    Total Patients
                </h2>

                <p class="text-5xl font-black text-blue-700 mt-3">
                    {total_patients}
                </p>
            </div>

            <div class="bg-white p-6 rounded-3xl shadow-xl">
                <h2 class="text-xl font-bold text-slate-600">
                    Emergency Cases
                </h2>

                <p class="text-5xl font-black text-red-600 mt-3">
                    {emergency_count}
                </p>
            </div>

        </div>

        <!-- Department Stats -->
        <h2 class="text-2xl font-black text-Montserrat-800 mb-4">
            Department Queue
        </h2>

        <div class="grid grid-cols-2 md:grid-cols-3 gap-5 mb-10">
            {dept_html}
        </div>

        <!-- Department Graph -->

<div class="bg-white p-6 rounded-3xl shadow-xl mb-10">

    <h2 class="text-2xl font-black text-slate-800 mb-5">
        Department Analytics
    </h2>

    <img
        src="/static/department_graph.png"
        class="rounded-2xl shadow-lg w-full"
    >

</div>

        <!-- Live Queue Table -->
        <div class="bg-white p-6 rounded-3xl shadow-xl overflow-auto">

            <h2 class="text-2xl font-black text-slate-800 mb-5">
                Live Patient Queue
            </h2>

            {df.to_html(classes='w-full text-left border-collapse', index=False)}

        </div>

        <!-- Buttons -->
        <div class="mt-8 flex gap-5">

            <a href="/clear"
               class="bg-red-600 text-white px-6 py-3 rounded-2xl font-bold shadow-lg hover:bg-red-700">
               Clear History
            </a>

            <a href="/"
               class="bg-blue-600 text-white px-6 py-3 rounded-2xl font-bold shadow-lg hover:bg-blue-700">
               Home
            </a>

        </div>

    </body>

    </html>
    """
# ==============================
# CALL NEXT PATIENT
# ==============================

@app.route('/call_next/<dept>')
def call_next(dept):

    conn = sqlite3.connect('hospital.db')
    cursor = conn.cursor()

    # Find next waiting patient
    cursor.execute("""
        SELECT id FROM patients
        WHERE department=? AND status='Waiting'
        ORDER BY id ASC
        LIMIT 1
    """, (dept,))

    patient = cursor.fetchone()

    if patient:

        patient_id = patient[0]

        # Update status
        cursor.execute("""
            UPDATE patients
            SET status='Called'
            WHERE id=?
        """, (patient_id,))

        conn.commit()

    conn.close()

    return redirect('/admin')

#clear the admin panel
@app.route('/clear', methods=['GET', 'POST'])
def clear_database():

    if request.method == 'POST':

        conn = sqlite3.connect('hospital.db')
        cursor = conn.cursor()

        cursor.execute("DELETE FROM patients")

        conn.commit()
        conn.close()

        return """
        <h1>✅ Admin History Cleared Successfully!</h1>
        <br>
        <a href="/admin">Go Back to Admin Panel</a>
        """

    return """
    <html>
        <head>
            <title>Clear Database</title>
        </head>

        <body style="font-family: Arial; text-align:center; padding-top:100px;">

            <h2>Are you sure you want to delete all patient history?</h2>

            <form method="POST">
                <button type="submit"
                        style="
                            padding:12px 25px;
                            background:red;
                            color:white;
                            border:none;
                            border-radius:10px;
                            font-size:16px;
                            cursor:pointer;
                        ">
                    Clear Admin History
                </button>
            </form>

        </body>
    </html>
    """

# 8. Run Flask App
if __name__ == '__main__':

    app.run(
        host='0.0.0.0',
        port=5000,
        debug=True
    )