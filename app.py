from functools import wraps
import pymysql
from flask import Flask, render_template, request, redirect, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
from config import Config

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
    return render_template("dashboard.html")


# ---------- DAY 2 ROUTES GO HERE (paste above this line) ----------

if __name__ == "__main__":
    app.run(debug=True)