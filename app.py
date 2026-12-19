from functools import wraps
import os
import pymysql
from pypdf import PdfReader
from flask import Flask, render_template, request, redirect, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from config import Config
import smtplib
import threading
from email.message import EmailMessage

app = Flask(__name__)
app.config.from_object(Config)

UPLOAD_FOLDER = os.path.join(app.root_path, "static", "uploads")
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024

app = Flask(__name__)
app.config.from_object(Config)


# ---------- DB helper ----------
def query(sql, args=(), one=False, commit=False):
    conn = pymysql.connect(
        host=Config.DB_HOST, user=Config.DB_USER, password=Config.DB_PASSWORD,
        database=Config.DB_NAME, cursorclass=pymysql.cursors.DictCursor)
    try:
        with conn.cursor() as cur:
            cur.execute(sql, args)
            if commit:
                conn.commit()
                return cur.lastrowid
            rows = cur.fetchall()
            return (rows[0] if rows else None) if one else rows
    finally:
        conn.close()

# ---------- Email helper (Day 6) ----------
def send_email(to, subject, body):
    
    """Send an email in the background. If it fails, the app keeps working."""
    
    if not Config.MAIL_ENABLED or not to:
        return

    def _send():
        try:
            msg = EmailMessage()
            msg["From"] = Config.MAIL_USER
            msg["To"] = to
            msg["Subject"] = subject
            msg.set_content(body)
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as server:
                server.login(Config.MAIL_USER, Config.MAIL_PASSWORD)
                server.send_message(msg)
        except Exception as e:
            print("Email failed:", e)

    threading.Thread(target=_send, daemon=True).start()

    


# ---------- Auth decorators ----------
def login_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if "user_id" not in session:
            flash("Please login first.", "warning")
            return redirect("/login")
        return f(*a, **kw)
    return wrapper


def role_required(role):
    def deco(f):
        @wraps(f)
        def wrapper(*a, **kw):
            if session.get("role") != role:
                flash("You are not allowed to view that page.", "danger")
                return redirect("/dashboard")
            return f(*a, **kw)
        return wrapper
    return deco


# ---------- Day 1 routes ----------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form["name"].strip()
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        role = request.form["role"]
        skills = request.form.get("skills", "").strip()

        if query("SELECT id FROM users WHERE email=%s", (email,), one=True):
            flash("Email already registered.", "danger")
            return redirect("/register")

        query("INSERT INTO users (name,email,password_hash,role,skills) VALUES (%s,%s,%s,%s,%s)",
              (name, email, generate_password_hash(password), role, skills), commit=True)
        flash("Registered! Please login.", "success")
        return redirect("/login")
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        user = query("SELECT * FROM users WHERE email=%s", (email,), one=True)
        if user and check_password_hash(user["password_hash"], request.form["password"]):
            session["user_id"] = user["id"]
            session["name"] = user["name"]
            session["role"] = user["role"]
            return redirect("/dashboard")
        flash("Invalid email or password.", "danger")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/")


@app.route("/dashboard")
@login_required
def dashboard():
    uid = session["user_id"]

    if session["role"] == "employer":
        stats = query("""SELECT
            (SELECT COUNT(*) FROM jobs WHERE employer_id=%s) AS jobs,
            (SELECT COUNT(*) FROM applications a JOIN jobs j ON a.job_id=j.id
               WHERE j.employer_id=%s) AS applicants,
            (SELECT COUNT(*) FROM applications a JOIN jobs j ON a.job_id=j.id
               WHERE j.employer_id=%s AND a.status='shortlisted') AS shortlisted""",
            (uid, uid, uid), one=True)
        recent = query("""SELECT u.name, j.id AS job_id, j.title, a.status, a.applied_at
                          FROM applications a
                          JOIN jobs j ON a.job_id=j.id
                          JOIN users u ON a.user_id=u.id
                          WHERE j.employer_id=%s
                          ORDER BY a.applied_at DESC LIMIT 5""", (uid,))
        return render_template("dashboard.html", stats=stats, recent=recent)

    # job seeker
    stats = query("""SELECT COUNT(*) AS applied,
                            COALESCE(SUM(status='shortlisted'),0) AS shortlisted,
                            COALESCE(SUM(status='rejected'),0) AS rejected
                     FROM applications WHERE user_id=%s""", (uid,), one=True)
    me = query("SELECT skills, resume_text FROM users WHERE id=%s", (uid,), one=True)
    has_profile = bool((me["skills"] or "").strip() or (me["resume_text"] or "").strip())
    jobs, scores = seeker_scores(uid)
    applied = {r["job_id"] for r in query("SELECT job_id FROM applications WHERE user_id=%s", (uid,))}
    top = []
    for j in jobs:
        s = scores[j["id"]]
        if s > 0 and j["id"] not in applied:
            top.append({"job": j, "score": round(s * 100)})
    top.sort(key=lambda r: r["score"], reverse=True)
    return render_template("dashboard.html", stats=stats, top=top[:3], has_profile=has_profile)

# ---------- Day 2 routes ----------
def alert_matching_seekers(job):
    seekers = query("SELECT name, email, skills, resume_text FROM users WHERE role='seeker'")
    docs = [f"{s['skills'] or ''} {s['skills'] or ''} {s['resume_text'] or ''}" for s in seekers]
    for s, score in zip(seekers, score_texts(job_text(job), docs)):
        if score >= 0.25:
            send_email(s["email"], f"New job for you: {job['title']}",
                       f"Hi {s['name']},\n\n"
                       f"A new job matches your profile ({round(score * 100)}% match):\n"
                       f"{job['title']} at {job['company']}, {job['location']}\n\n"
                       f"Log in to AI Job Portal to view and apply.\n\n- AI Job Portal")


@app.route("/post-job", methods=["GET", "POST"])
@login_required
@role_required("employer")
def post_job():
    if request.method == "POST":
        f = request.form
        new_id = query("""INSERT INTO jobs (employer_id,title,company,location,salary,skills_required,description)
                          VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                       (session["user_id"], f["title"], f["company"], f["location"],
                        f["salary"], f["skills_required"], f["description"]), commit=True)
        job = query("SELECT * FROM jobs WHERE id=%s", (new_id,), one=True)
        if job:
            alert_matching_seekers(job)
        flash("Job posted!", "success")
        return redirect("/my-jobs")
    return render_template("post_job.html")

@app.route("/jobs")
def jobs():
    q = request.args.get("q", "").strip()
    loc = request.args.get("location", "").strip()
    sql = "SELECT * FROM jobs WHERE 1=1"
    args = []
    if q:
        sql += " AND (title LIKE %s OR skills_required LIKE %s OR company LIKE %s)"
        args += [f"%{q}%"] * 3
    if loc:
        sql += " AND location LIKE %s"
        args.append(f"%{loc}%")
    sql += " ORDER BY created_at DESC"
    return render_template("jobs.html", jobs=query(sql, args), q=q, loc=loc)


@app.route("/jobs/<int:job_id>")
def job_detail(job_id):
    job = query("SELECT * FROM jobs WHERE id=%s", (job_id,), one=True)
    if not job:
        flash("Job not found.", "danger")
        return redirect("/jobs")
    applied, match, matched = False, None, []
    if session.get("role") == "seeker":
        applied = bool(query("SELECT id FROM applications WHERE job_id=%s AND user_id=%s",
                             (job_id, session["user_id"]), one=True))
        _, scores = seeker_scores(session["user_id"])
        match = round(scores.get(job_id, 0) * 100)
        me = query("SELECT skills FROM users WHERE id=%s", (session["user_id"],), one=True)
        matched = skill_overlap(me["skills"], job["skills_required"])
    return render_template("job_detail.html", job=job, applied=applied, match=match, matched=matched)


@app.route("/apply/<int:job_id>", methods=["POST"])
@login_required
@role_required("seeker")
def apply(job_id):
    try:
        query("INSERT INTO applications (job_id,user_id) VALUES (%s,%s)",
              (job_id, session["user_id"]), commit=True)
        flash("Application submitted!", "success")

        job = query("SELECT title, company FROM jobs WHERE id=%s", (job_id,), one=True)
        me = query("SELECT name, email FROM users WHERE id=%s", (session["user_id"],), one=True)
        if job and me:
            send_email(me["email"], f"Application received: {job['title']}",
                       f"Hi {me['name']},\n\n"
                       f"Your application for {job['title']} at {job['company']} was submitted successfully.\n"
                       f"You will get another email when the employer updates your status.\n\n"
                       f"- AI Job Portal")
    except pymysql.err.IntegrityError:
        flash("You already applied to this job.", "warning")
    return redirect(f"/jobs/{job_id}")


@app.route("/my-applications")
@login_required
@role_required("seeker")
def my_applications():
    apps = query("""SELECT a.status, a.applied_at, j.id AS job_id, j.title, j.company
                    FROM applications a JOIN jobs j ON a.job_id=j.id
                    WHERE a.user_id=%s ORDER BY a.applied_at DESC""", (session["user_id"],))
    return render_template("my_applications.html", apps=apps)


@app.route("/my-jobs")
@login_required
@role_required("employer")
def my_jobs():
    rows = query("""SELECT j.*, (SELECT COUNT(*) FROM applications a WHERE a.job_id=j.id) AS total
                    FROM jobs j WHERE j.employer_id=%s ORDER BY j.created_at DESC""",
                 (session["user_id"],))
    return render_template("my_jobs.html", jobs=rows)


@app.route("/jobs/<int:job_id>/applicants")
@login_required
@role_required("employer")
def applicants(job_id):
    job = query("SELECT * FROM jobs WHERE id=%s AND employer_id=%s",
                (job_id, session["user_id"]), one=True)
    if not job:
        flash("Job not found.", "danger")
        return redirect("/my-jobs")
    rows = query("""SELECT a.id AS app_id, a.status, a.applied_at, u.name, u.email,
                           u.skills, u.resume_text, u.resume_file
                    FROM applications a JOIN users u ON a.user_id=u.id
                    WHERE a.job_id=%s""", (job_id,))
    docs = [f"{r['skills'] or ''} {r['skills'] or ''} {r['resume_text'] or ''}" for r in rows]
    for r, s in zip(rows, score_texts(job_text(job), docs)):
        r["score"] = round(float(s) * 100)
    rows.sort(key=lambda r: r["score"], reverse=True)
    return render_template("applicants.html", job=job, rows=rows)


@app.route("/application/<int:app_id>/status", methods=["POST"])
@login_required
@role_required("employer")
def update_status(app_id):
    status = request.form["status"]
    row = query("""SELECT a.job_id, a.status AS old_status, u.name, u.email, j.title, j.company
                   FROM applications a
                   JOIN jobs j ON a.job_id=j.id
                   JOIN users u ON a.user_id=u.id
                   WHERE a.id=%s AND j.employer_id=%s""",
                (app_id, session["user_id"]), one=True)
    if row and status in ("applied", "shortlisted", "rejected"):
        query("UPDATE applications SET status=%s WHERE id=%s", (status, app_id), commit=True)
        if status != row["old_status"]:
            send_email(row["email"], f"Application update: {row['title']}",
                       f"Hi {row['name']},\n\n"
                       f"Your application for {row['title']} at {row['company']} is now: {status.upper()}.\n\n"
                       f"Log in to AI Job Portal to see details.\n\n- AI Job Portal")
        flash("Status updated.", "success")
        return redirect(f"/jobs/{row['job_id']}/applicants")
    return redirect("/my-jobs")

# ---------- AI helpers (Day 3) ----------
def job_text(j):
    # skills repeated so they count more than the description
    s = j["skills_required"] or ""
    return f"{j['title']} {s} {s} {j['description']}"


def score_texts(query_text, docs):
    """Return a cosine-similarity score (0 to 1) of query_text against each doc."""
    if not docs or not (query_text or "").strip():
        return [0.0] * len(docs)
    try:
        vec = TfidfVectorizer(stop_words="english", token_pattern=r"[a-zA-Z0-9+#]+")
        matrix = vec.fit_transform([d.lower() for d in docs] + [query_text.lower()])
        return list(cosine_similarity(matrix[-1], matrix[:-1]).flatten())
    except ValueError:  # empty vocabulary
        return [0.0] * len(docs)


def skill_overlap(a, b):
    sa = {s.strip().lower() for s in (a or "").split(",") if s.strip()}
    sb = {s.strip().lower() for s in (b or "").split(",") if s.strip()}
    return sorted(sa & sb)


def seeker_scores(user_id):
    """Score every job against this seeker's profile. Returns (jobs, {job_id: score})."""
    me = query("SELECT skills, resume_text FROM users WHERE id=%s", (user_id,), one=True)
    skills = me["skills"] or ""
    profile_text = f"{skills} {skills} {me['resume_text'] or ''}"
    jobs = query("SELECT * FROM jobs")
    scores = score_texts(profile_text, [job_text(j) for j in jobs])
    return jobs, {j["id"]: float(s) for j, s in zip(jobs, scores)}

# ---------- Day 3 routes ----------
@app.route("/profile", methods=["GET", "POST"])
@login_required
@role_required("seeker")
def profile():
    uid = session["user_id"]
    if request.method == "POST":
        skills = request.form["skills"].strip()
        resume_text = request.form["resume_text"].strip()
        resume_file = None

        f = request.files.get("resume")
        if f and f.filename:
            if not f.filename.lower().endswith(".pdf"):
                flash("Only PDF files are allowed.", "danger")
                return redirect("/profile")
            os.makedirs(UPLOAD_FOLDER, exist_ok=True)
            resume_file = f"resume_{uid}.pdf"
            path = os.path.join(UPLOAD_FOLDER, resume_file)
            f.save(path)
            try:
                reader = PdfReader(path)
                text = " ".join((p.extract_text() or "") for p in reader.pages).strip()
                if text:
                    resume_text = text
                else:
                    flash("PDF saved, but no text could be read from it.", "warning")
            except Exception:
                flash("PDF saved, but its text could not be read.", "warning")

        if resume_file:
            query("UPDATE users SET skills=%s, resume_text=%s, resume_file=%s WHERE id=%s",
                  (skills, resume_text, resume_file, uid), commit=True)
        else:
            query("UPDATE users SET skills=%s, resume_text=%s WHERE id=%s",
                  (skills, resume_text, uid), commit=True)
        flash("Profile updated!", "success")
        return redirect("/recommended")

    me = query("SELECT skills, resume_text, resume_file FROM users WHERE id=%s", (uid,), one=True)
    return render_template("profile.html", me=me)


@app.route("/recommended")
@login_required
@role_required("seeker")
def recommended():
    me = query("SELECT skills, resume_text FROM users WHERE id=%s", (session["user_id"],), one=True)
    has_profile = bool((me["skills"] or "").strip() or (me["resume_text"] or "").strip())
    jobs, scores = seeker_scores(session["user_id"])
    applied = {r["job_id"] for r in query("SELECT job_id FROM applications WHERE user_id=%s",
                                          (session["user_id"],))}
    results = []
    for j in jobs:
        s = scores[j["id"]]
        if s > 0 and j["id"] not in applied:
            results.append({"job": j, "score": round(s * 100),
                            "matched": skill_overlap(me["skills"], j["skills_required"])})
    results.sort(key=lambda r: r["score"], reverse=True)
    return render_template("recommended.html", results=results[:10], has_profile=has_profile)


# ---------- Day 4 routes ----------
@app.route("/jobs/<int:job_id>/edit", methods=["GET", "POST"])
@login_required
@role_required("employer")
def edit_job(job_id):
    job = query("SELECT * FROM jobs WHERE id=%s AND employer_id=%s",
                (job_id, session["user_id"]), one=True)
    if not job:
        flash("Job not found.", "danger")
        return redirect("/my-jobs")
    if request.method == "POST":
        f = request.form
        query("""UPDATE jobs SET title=%s, company=%s, location=%s, salary=%s,
                 skills_required=%s, description=%s WHERE id=%s AND employer_id=%s""",
              (f["title"], f["company"], f["location"], f["salary"],
               f["skills_required"], f["description"], job_id, session["user_id"]), commit=True)
        flash("Job updated!", "success")
        return redirect("/my-jobs")
    return render_template("post_job.html", job=job)

@app.route("/jobs/<int:job_id>/delete", methods=["POST"])
@login_required
@role_required("employer")
def delete_job(job_id):
    query("DELETE FROM jobs WHERE id=%s AND employer_id=%s",
          (job_id, session["user_id"]), commit=True)
    flash("Job deleted.", "success")
    return redirect("/my-jobs")


# ---------- Day 5: error pages ----------
@app.errorhandler(404)
def not_found(e):
    return render_template("404.html"), 404


@app.errorhandler(413)
def file_too_large(e):
    flash("File is too large. Maximum size is 2 MB.", "danger")
    return redirect("/profile")

if __name__ == "__main__":
    app.run(debug=True)