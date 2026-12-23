"""
app.py
Main Flask application for the AI-Based Question Paper Generator.
Serves both the frontend HTML/CSS/JS pages and the backend REST API
from the same origin (http://127.0.0.1:5000) so session cookies work cleanly.
"""

import json
import os
import random
import secrets
import sqlite3
from datetime import datetime

from flask import (
    Flask,
    jsonify,
    redirect,
    request,
    send_file,
    send_from_directory,
)
from werkzeug.exceptions import HTTPException
from werkzeug.utils import secure_filename

from auth import (
    authenticate_user,
    can_register_admin,
    clear_user_session,
    count_admins,
    create_user_session,
    get_admin_setup_code,
    get_current_user,
    login_required_api,
    register_user,
    role_required_api,
    role_required_page,
)
from database import (
    BASE_DIR,
    DATABASE_DIR,
    GENERATED_PAPERS_DIR,
    IS_VERCEL,
    PAPERS_UPLOAD_DIR,
    SYLLABUS_UPLOAD_DIR,
    ensure_directories,
    get_db_connection,
    get_or_create_college,
    get_or_create_subject,
    init_db,
)
from paper_generator import (
    build_question_paper_pdf,
    calculate_equal_distribution,
    generate_question_paper,
    validate_paper_marks,
)
from pdf_extractor import (
    extract_text_from_file,
    parse_questions_text,
    parse_syllabus_text,
)
from question_analyzer import (
    estimate_difficulty,
    match_question_to_unit,
    normalize_text,
    recalculate_subject_frequencies,
)

FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")


def load_or_create_secret_key():
    """Load SECRET_KEY from environment or persist a random local key."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    # On Vercel serverless, avoid random per-container keys so sessions stay consistent.
    if IS_VERCEL:
        import hashlib
        seed = os.environ.get("VERCEL_PROJECT_ID") or os.environ.get("VERCEL_URL") or "aiqg-vercel"
        print("[WARN] SECRET_KEY env var not set on Vercel. Set SECRET_KEY in Vercel Project Settings.")
        return hashlib.sha256(f"aiqg-fallback-{seed}".encode("utf-8")).hexdigest()
    ensure_directories()
    key_file = os.path.join(DATABASE_DIR, ".secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as f:
            key = f.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    try:
        with open(key_file, "w", encoding="utf-8") as f:
            f.write(key)
    except OSError as exc:
        print(f"[WARN] Could not persist .secret_key ({exc}); using ephemeral key.")
    return key


def create_app(test_config=None):
    """Create and configure the Flask application."""
    app = Flask(__name__, static_folder=None)

    app.config["SECRET_KEY"] = load_or_create_secret_key()
    # Vercel serverless functions have a 4.5 MB request body limit
    app.config["MAX_CONTENT_LENGTH"] = (4 if IS_VERCEL else 16) * 1024 * 1024
    # Session cookie settings: HTTPS-only on Vercel, HTTP allowed for local development
    app.config["SESSION_COOKIE_NAME"] = "aiqg_session"
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = IS_VERCEL
    app.config["DB_PATH"] = None  # Uses default database/questions.db (or /tmp/aiqg/... on Vercel)

    if test_config:
        app.config.update(test_config)

    ensure_directories()
    init_db(app.config["DB_PATH"])

    def db():
        return get_db_connection(app.config["DB_PATH"])

    def get_json_body():
        """Safely parse JSON request body (also supports form data fallback)."""
        if request.is_json:
            return request.get_json(silent=True) or {}
        if request.form:
            return request.form.to_dict()
        return {}

    def allowed_file(filename, extensions):
        return "." in filename and filename.rsplit(".", 1)[1].lower() in extensions

    def save_uploaded_file(file_storage, target_dir, prefix):
        """Save an uploaded file safely with a unique timestamp prefix."""
        original_name = secure_filename(file_storage.filename)
        if not original_name:
            raise ValueError("Invalid file name.")
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        saved_name = f"{prefix}_{timestamp}_{original_name}"
        full_path = os.path.join(target_dir, saved_name)
        file_storage.save(full_path)
        return original_name, full_path

    def fetch_units_with_topics(conn, syllabus_id):
        """Return ordered list of units and their topics for a syllabus."""
        unit_rows = conn.execute(
            "SELECT id, unit_number, unit_name FROM units WHERE syllabus_id = ? ORDER BY unit_number ASC",
            (syllabus_id,),
        ).fetchall()
        units = []
        for u in unit_rows:
            topic_rows = conn.execute(
                "SELECT topic_name FROM unit_topics WHERE unit_id = ? ORDER BY id ASC",
                (u["id"],),
            ).fetchall()
            q_count = conn.execute(
                "SELECT COUNT(*) AS cnt FROM questions WHERE unit_id = ?", (u["id"],)
            ).fetchone()["cnt"]
            units.append({
                "id": u["id"],
                "unit_number": u["unit_number"],
                "unit_name": u["unit_name"],
                "topics": [t["topic_name"] for t in topic_rows],
                "question_count": q_count,
            })
        return units

    def get_latest_syllabus_for_subject(conn, subject_id, require_processed=True):
        """Fetch the most recent syllabus for a subject."""
        if require_processed:
            row = conn.execute(
                """
                SELECT * FROM syllabuses
                WHERE subject_id = ? AND status = 'Processed'
                ORDER BY id DESC LIMIT 1
                """,
                (subject_id,),
            ).fetchone()
            if row:
                return row
        return conn.execute(
            "SELECT * FROM syllabuses WHERE subject_id = ? ORDER BY id DESC LIMIT 1",
            (subject_id,),
        ).fetchone()

    def build_and_store_paper_pdf(conn, paper_id):
        """Generate (or regenerate) the PDF file for a stored generated_papers row."""
        row = conn.execute(
            """
            SELECT gp.*, c.name AS college_name, s.subject_name, s.subject_code
            FROM generated_papers gp
            JOIN colleges c ON gp.college_id = c.id
            JOIN subjects s ON gp.subject_id = s.id
            WHERE gp.id = ?
            """,
            (paper_id,),
        ).fetchone()
        if not row:
            return None, None

        paper_units = json.loads(row["questions_json"])
        meta = {
            "college_name": row["college_name"],
            "subject_name": row["subject_name"],
            "subject_code": row["subject_code"],
            "branch": row["branch"],
            "academic_year": row["academic_year"],
            "semester": row["semester"],
            "exam_type": row["exam_type"],
            "total_marks": row["total_marks"],
            "duration_hours": row["duration_hours"],
        }

        # Reuse filename if already created, otherwise generate a new one
        existing_name = row["pdf_filename"] or None
        pdf_filename, pdf_path = build_question_paper_pdf(meta, paper_units, output_filename=existing_name)

        conn.execute(
            "UPDATE generated_papers SET pdf_filename = ?, pdf_path = ? WHERE id = ?",
            (pdf_filename, pdf_path, paper_id),
        )
        conn.commit()
        return pdf_filename, pdf_path

    # =========================================================================
    # Global Error Handlers & Security Headers
    # =========================================================================

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(413)
    def handle_file_too_large(_error):
        limit_mb = 4 if IS_VERCEL else 16
        return jsonify({"error": f"File is too large. Maximum allowed size is {limit_mb} MB."}), 413

    @app.errorhandler(404)
    def handle_not_found(_error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Requested API endpoint was not found."}), 404
        return send_from_directory(FRONTEND_DIR, "index.html"), 404

    @app.errorhandler(Exception)
    def handle_unexpected_error(error):
        if isinstance(error, HTTPException):
            if request.path.startswith("/api/"):
                return jsonify({"error": error.description}), error.code
            return error
        print(f"[SERVER ERROR] {request.method} {request.path}: {error}")
        if request.path.startswith("/api/"):
            return jsonify({"error": "An internal server error occurred. Please check the Flask terminal."}), 500
        return "Internal Server Error", 500

    # =========================================================================
    # Static Assets & HTML Page Routes
    # =========================================================================

    @app.route("/css/<path:filename>")
    def serve_css(filename):
        return send_from_directory(os.path.join(FRONTEND_DIR, "css"), filename)

    @app.route("/js/<path:filename>")
    def serve_js(filename):
        return send_from_directory(os.path.join(FRONTEND_DIR, "js"), filename)

    @app.route("/")
    @app.route("/index.html")
    def home_page():
        return send_from_directory(FRONTEND_DIR, "index.html")

    @app.route("/teacher-login")
    @app.route("/teacher_login.html")
    def teacher_login_page():
        user = get_current_user()
        if user and user["role"] == "teacher":
            return redirect("/dashboard.html")
        return send_from_directory(FRONTEND_DIR, "teacher_login.html")

    @app.route("/teacher-register")
    @app.route("/teacher_register.html")
    def teacher_register_page():
        user = get_current_user()
        if user and user["role"] == "teacher":
            return redirect("/dashboard.html")
        return send_from_directory(FRONTEND_DIR, "teacher_register.html")

    @app.route("/admin-login")
    @app.route("/admin_login.html")
    def admin_login_page():
        user = get_current_user()
        if user and user["role"] == "admin":
            return redirect("/admin.html")
        if user and user["role"] == "teacher":
            return redirect("/dashboard.html?error=access_denied")
        return send_from_directory(FRONTEND_DIR, "admin_login.html")

    @app.route("/admin-register")
    @app.route("/admin_register.html")
    def admin_register_page():
        # Strictly prevent teachers from opening admin registration page
        user = get_current_user()
        if user and user["role"] == "teacher":
            return redirect("/dashboard.html?error=access_denied")
        return send_from_directory(FRONTEND_DIR, "admin_register.html")

    @app.route("/dashboard")
    @app.route("/dashboard.html")
    @role_required_page("teacher", "/teacher_login.html")
    def teacher_dashboard_page():
        return send_from_directory(FRONTEND_DIR, "dashboard.html")

    @app.route("/generate")
    @app.route("/generate.html")
    @role_required_page("teacher", "/teacher_login.html")
    def generate_paper_page():
        return send_from_directory(FRONTEND_DIR, "generate.html")

    @app.route("/admin")
    @app.route("/admin.html")
    @role_required_page("admin", "/admin_login.html")
    def admin_dashboard_page():
        return send_from_directory(FRONTEND_DIR, "admin.html")

    # =========================================================================
    # Authentication API Routes
    # =========================================================================

    @app.route("/api/auth/me", methods=["GET"])
    def auth_me():
        user = get_current_user()
        if not user:
            return jsonify({"authenticated": False, "user": None}), 200
        return jsonify({"authenticated": True, "user": user}), 200

    @app.route("/api/auth/admin-setup-status", methods=["GET"])
    def admin_setup_status():
        user = get_current_user()
        has_admin = count_admins(app.config["DB_PATH"]) > 0
        return jsonify({
            "has_admin": has_admin,
            "is_admin_logged_in": bool(user and user["role"] == "admin"),
            "is_teacher_logged_in": bool(user and user["role"] == "teacher"),
        }), 200

    @app.route("/api/auth/teacher/register", methods=["POST"])
    def teacher_register_api():
        data = get_json_body()
        success, message, status_code, user = register_user(
            full_name=data.get("full_name", ""),
            email=data.get("email", ""),
            username=data.get("username", ""),
            password=data.get("password", ""),
            confirm_password=data.get("confirm_password", ""),
            role="teacher",
            db_path=app.config["DB_PATH"],
        )
        if not success:
            return jsonify({"error": message}), status_code
        return jsonify({
            "message": message,
            "user": user,
            "redirect": "/teacher_login.html?registered=1",
        }), status_code

    @app.route("/api/auth/teacher/login", methods=["POST"])
    def teacher_login_api():
        data = get_json_body()
        identifier = data.get("identifier") or data.get("username") or data.get("email") or ""
        password = data.get("password", "")

        success, message, status_code, user = authenticate_user(
            identifier=identifier,
            password=password,
            required_role="teacher",
            db_path=app.config["DB_PATH"],
        )
        if not success:
            return jsonify({"error": message}), status_code

        create_user_session(user)
        return jsonify({
            "message": message,
            "user": user,
            "redirect": "/dashboard.html",
        }), 200

    @app.route("/api/auth/admin/register", methods=["POST"])
    def admin_register_api():
        data = get_json_body()
        admin_code = data.get("admin_code", "")

        allowed, auth_message = can_register_admin(
            admin_code=admin_code,
            db_path=app.config["DB_PATH"],
        )
        if not allowed:
            return jsonify({"error": auth_message}), 403

        success, message, status_code, user = register_user(
            full_name=data.get("full_name", ""),
            email=data.get("email", ""),
            username=data.get("username", ""),
            password=data.get("password", ""),
            confirm_password=data.get("confirm_password", ""),
            role="admin",
            db_path=app.config["DB_PATH"],
        )
        if not success:
            return jsonify({"error": message}), status_code

        return jsonify({
            "message": "Administrator account created successfully. Please log in.",
            "user": user,
            "redirect": "/admin_login.html?registered=1",
        }), status_code

    @app.route("/api/auth/admin/login", methods=["POST"])
    def admin_login_api():
        data = get_json_body()
        identifier = data.get("username") or data.get("identifier") or data.get("email") or ""
        password = data.get("password", "")

        success, message, status_code, user = authenticate_user(
            identifier=identifier,
            password=password,
            required_role="admin",
            db_path=app.config["DB_PATH"],
        )
        if not success:
            return jsonify({"error": message}), status_code

        create_user_session(user)
        return jsonify({
            "message": message,
            "user": user,
            "redirect": "/admin.html",
        }), 200

    @app.route("/api/auth/logout", methods=["POST"])
    def logout_api():
        clear_user_session()
        return jsonify({"message": "Logged out successfully.", "redirect": "/index.html"}), 200

    # =========================================================================
    # Shared Academic Data Routes (Logged-in Teachers & Admins)
    # =========================================================================

    @app.route("/api/academic/options", methods=["GET"])
    @login_required_api
    def academic_options():
        conn = db()
        try:
            colleges = [
                dict(r) for r in conn.execute("SELECT id, name FROM colleges ORDER BY name ASC").fetchall()
            ]
            rows = conn.execute(
                """
                SELECT
                    s.id,
                    s.college_id,
                    c.name AS college_name,
                    s.branch,
                    s.academic_year,
                    s.semester,
                    s.subject_name,
                    s.subject_code,
                    (SELECT COUNT(*) FROM syllabuses sy WHERE sy.subject_id = s.id AND sy.status = 'Processed') AS syllabus_count,
                    (SELECT id FROM syllabuses sy WHERE sy.subject_id = s.id AND sy.status = 'Processed' ORDER BY id DESC LIMIT 1) AS syllabus_id,
                    (SELECT COUNT(*) FROM questions q WHERE q.subject_id = s.id) AS question_count
                FROM subjects s
                JOIN colleges c ON s.college_id = c.id
                ORDER BY c.name, s.branch, s.semester, s.subject_name
                """
            ).fetchall()

            subjects = []
            for r in rows:
                item = dict(r)
                if item["syllabus_id"]:
                    unit_cnt = conn.execute(
                        "SELECT COUNT(*) AS cnt FROM units WHERE syllabus_id = ?", (item["syllabus_id"],)
                    ).fetchone()["cnt"]
                else:
                    unit_cnt = 0
                item["unit_count"] = unit_cnt
                subjects.append(item)

            return jsonify({"colleges": colleges, "subjects": subjects}), 200
        finally:
            conn.close()

    @app.route("/api/subjects/<int:subject_id>/syllabus", methods=["GET"])
    @login_required_api
    def get_subject_syllabus(subject_id):
        conn = db()
        try:
            subj = conn.execute(
                """
                SELECT s.*, c.name AS college_name
                FROM subjects s
                JOIN colleges c ON s.college_id = c.id
                WHERE s.id = ?
                """,
                (subject_id,),
            ).fetchone()
            if not subj:
                return jsonify({"error": "Subject not found."}), 404

            syllabus = get_latest_syllabus_for_subject(conn, subject_id, require_processed=True)
            if not syllabus:
                return jsonify({
                    "error": "No processed syllabus found for this subject. Please ask the administrator to upload and save the syllabus first."
                }), 404

            units = fetch_units_with_topics(conn, syllabus["id"])
            total_questions = conn.execute(
                "SELECT COUNT(*) AS cnt FROM questions WHERE subject_id = ?", (subject_id,)
            ).fetchone()["cnt"]
            assigned_questions = conn.execute(
                "SELECT COUNT(*) AS cnt FROM questions WHERE subject_id = ? AND unit_id IS NOT NULL", (subject_id,)
            ).fetchone()["cnt"]

            return jsonify({
                "subject": dict(subj),
                "syllabus": {
                    "id": syllabus["id"],
                    "file_name": syllabus["file_name"],
                    "upload_year": syllabus["upload_year"],
                    "status": syllabus["status"],
                },
                "units": units,
                "unit_count": len(units),
                "total_questions": total_questions,
                "assigned_questions": assigned_questions,
            }), 200
        finally:
            conn.close()

    @app.route("/api/subjects/<int:subject_id>/distribution", methods=["POST"])
    @login_required_api
    def calculate_subject_distribution(subject_id):
        data = get_json_body()
        try:
            total_marks = int(data.get("total_marks", 0))
        except (TypeError, ValueError):
            return jsonify({"error": "Total marks must be a valid number."}), 400

        conn = db()
        try:
            syllabus = get_latest_syllabus_for_subject(conn, subject_id, require_processed=True)
            if not syllabus:
                return jsonify({"error": "No processed syllabus found for this subject."}), 404

            units = fetch_units_with_topics(conn, syllabus["id"])
            if not units:
                return jsonify({"error": "This syllabus has no units saved yet."}), 400

            distribution = calculate_equal_distribution(total_marks, units)
            return jsonify({
                "total_marks": total_marks,
                "unit_count": len(units),
                "distribution": distribution,
                "sum_check": sum(d["allocated_marks"] for d in distribution),
            }), 200
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        finally:
            conn.close()

    # =========================================================================
    # Administrator-Only API Routes (Strict Role Verification)
    # =========================================================================

    @app.route("/api/admin/stats", methods=["GET"])
    @role_required_api("admin")
    def admin_stats():
        conn = db()
        try:
            return jsonify({
                "subjects": conn.execute("SELECT COUNT(*) AS cnt FROM subjects").fetchone()["cnt"],
                "syllabuses": conn.execute("SELECT COUNT(*) AS cnt FROM syllabuses").fetchone()["cnt"],
                "previous_papers": conn.execute("SELECT COUNT(*) AS cnt FROM previous_papers").fetchone()["cnt"],
                "questions": conn.execute("SELECT COUNT(*) AS cnt FROM questions").fetchone()["cnt"],
                "teachers": conn.execute("SELECT COUNT(*) AS cnt FROM users WHERE role = 'teacher'").fetchone()["cnt"],
                "generated_papers": conn.execute("SELECT COUNT(*) AS cnt FROM generated_papers").fetchone()["cnt"],
            }), 200
        finally:
            conn.close()

    @app.route("/api/admin/subjects", methods=["GET"])
    @role_required_api("admin")
    def admin_subjects():
        conn = db()
        try:
            rows = conn.execute(
                """
                SELECT s.*, c.name AS college_name,
                       (SELECT COUNT(*) FROM syllabuses sy WHERE sy.subject_id = s.id AND sy.status = 'Processed') AS has_syllabus
                FROM subjects s
                JOIN colleges c ON s.college_id = c.id
                ORDER BY s.subject_name ASC
                """
            ).fetchall()
            return jsonify({"subjects": [dict(r) for r in rows]}), 200
        finally:
            conn.close()

    @app.route("/api/admin/syllabus/upload", methods=["POST"])
    @role_required_api("admin")
    def admin_upload_syllabus():
        college_name = (request.form.get("college_name") or "").strip()
        branch = (request.form.get("branch") or "").strip()
        academic_year = (request.form.get("academic_year") or "").strip()
        semester = (request.form.get("semester") or "").strip()
        subject_name = (request.form.get("subject_name") or "").strip()
        subject_code = (request.form.get("subject_code") or "").strip()
        uploaded_file = request.files.get("file")

        # Validate fields
        missing = []
        if not college_name:
            missing.append("College Name")
        if not branch:
            missing.append("Branch")
        if not academic_year:
            missing.append("Academic Year")
        if not semester:
            missing.append("Semester")
        if not subject_name:
            missing.append("Subject Name")
        if not subject_code:
            missing.append("Subject Code")
        if not uploaded_file or not uploaded_file.filename:
            missing.append("Syllabus PDF file")

        if missing:
            return jsonify({"error": f"Please provide: {', '.join(missing)}."}), 400

        if not allowed_file(uploaded_file.filename, {"pdf"}):
            return jsonify({"error": "Only PDF files are allowed for syllabus upload."}), 400

        try:
            orig_name, file_path = save_uploaded_file(uploaded_file, SYLLABUS_UPLOAD_DIR, "syllabus")
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        # Extract text using PyMuPDF
        try:
            raw_text = extract_text_from_file(file_path)
        except ValueError as exc:
            if os.path.exists(file_path):
                os.remove(file_path)
            return jsonify({"error": str(exc)}), 400

        parsed = parse_syllabus_text(raw_text)
        user = get_current_user()
        upload_year = academic_year or str(datetime.now().year)

        conn = db()
        try:
            college_id = get_or_create_college(conn, college_name)
            subject_id = get_or_create_subject(
                conn, college_id, branch, academic_year, semester, subject_name, subject_code
            )
            cursor = conn.execute(
                """
                INSERT INTO syllabuses (subject_id, file_name, file_path, raw_text, uploaded_by, upload_year, status)
                VALUES (?, ?, ?, ?, ?, ?, 'Pending Review')
                """,
                (subject_id, orig_name, file_path, raw_text, user["id"], upload_year),
            )
            syllabus_id = cursor.lastrowid
            conn.commit()

            return jsonify({
                "message": f"Syllabus uploaded! Detected {parsed['unit_count']} unit(s). Please review and edit before saving.",
                "syllabus_id": syllabus_id,
                "subject_id": subject_id,
                "subject_name": subject_name,
                "subject_code": subject_code.upper(),
                "college_name": college_name,
                "branch": branch,
                "academic_year": academic_year,
                "semester": semester,
                "file_name": orig_name,
                "extracted_units": parsed["units"],
                "unit_count": parsed["unit_count"],
                "notes": parsed["notes"],
                "raw_text_preview": raw_text[:4000],
            }), 201
        except sqlite3.Error as exc:
            print(f"[DB ERROR] admin_upload_syllabus: {exc}")
            if os.path.exists(file_path):
                os.remove(file_path)
            return jsonify({"error": "Database error while saving syllabus."}), 500
        finally:
            conn.close()

    @app.route("/api/admin/syllabus/<int:syllabus_id>", methods=["GET"])
    @role_required_api("admin")
    def admin_get_syllabus(syllabus_id):
        conn = db()
        try:
            row = conn.execute(
                """
                SELECT sy.*, s.subject_name, s.subject_code, s.branch, s.academic_year, s.semester,
                       c.name AS college_name
                FROM syllabuses sy
                JOIN subjects s ON sy.subject_id = s.id
                JOIN colleges c ON s.college_id = c.id
                WHERE sy.id = ?
                """,
                (syllabus_id,),
            ).fetchone()
            if not row:
                return jsonify({"error": "Syllabus not found."}), 404

            units = fetch_units_with_topics(conn, syllabus_id)
            notes = []
            # If no units saved yet, re-parse raw text so the admin can review & save
            if not units and row["raw_text"]:
                parsed = parse_syllabus_text(row["raw_text"])
                units = parsed["units"]
                notes = parsed["notes"]

            return jsonify({
                "syllabus": {
                    "id": row["id"],
                    "subject_id": row["subject_id"],
                    "college_name": row["college_name"],
                    "subject_name": row["subject_name"],
                    "subject_code": row["subject_code"],
                    "branch": row["branch"],
                    "academic_year": row["academic_year"],
                    "semester": row["semester"],
                    "file_name": row["file_name"],
                    "upload_year": row["upload_year"],
                    "status": row["status"],
                    "raw_text_preview": (row["raw_text"] or "")[:4000],
                },
                "units": units,
                "unit_count": len(units),
                "notes": notes,
            }), 200
        finally:
            conn.close()

    @app.route("/api/admin/syllabus/<int:syllabus_id>/save-units", methods=["POST"])
    @role_required_api("admin")
    def admin_save_syllabus_units(syllabus_id):
        data = get_json_body()
        units_payload = data.get("units", [])

        if not isinstance(units_payload, list) or len(units_payload) == 0:
            return jsonify({"error": "Please include at least one unit before saving."}), 400

        # Validate units payload
        cleaned_units = []
        seen_numbers = set()
        for idx, u in enumerate(units_payload, start=1):
            try:
                unit_num = int(u.get("unit_number", idx))
            except (TypeError, ValueError):
                return jsonify({"error": f"Invalid unit number at row {idx}."}), 400
            if unit_num <= 0:
                return jsonify({"error": f"Unit number must be positive at row {idx}."}), 400
            if unit_num in seen_numbers:
                return jsonify({"error": f"Duplicate unit number {unit_num}. Each unit must have a unique number."}), 400
            seen_numbers.add(unit_num)

            unit_name = (u.get("unit_name") or "").strip()
            if not unit_name:
                return jsonify({"error": f"Unit {unit_num} must have a unit name."}), 400

            topics_raw = u.get("topics", [])
            if isinstance(topics_raw, str):
                topics = [t.strip() for t in topics_raw.replace(";", "\n").splitlines() if t.strip()]
            elif isinstance(topics_raw, list):
                topics = [str(t).strip() for t in topics_raw if str(t).strip()]
            else:
                topics = []

            cleaned_units.append({
                "unit_number": unit_num,
                "unit_name": unit_name,
                "topics": topics,
            })

        conn = db()
        try:
            syl = conn.execute("SELECT * FROM syllabuses WHERE id = ?", (syllabus_id,)).fetchone()
            if not syl:
                return jsonify({"error": "Syllabus not found."}), 404

            subject_id = syl["subject_id"]

            # Preserve existing unit_id mapping by unit_number where possible so linked questions aren't lost
            existing_units = {
                row["unit_number"]: row["id"]
                for row in conn.execute(
                    "SELECT id, unit_number FROM units WHERE syllabus_id = ?", (syllabus_id,)
                ).fetchall()
            }

            kept_unit_numbers = set()
            for u in sorted(cleaned_units, key=lambda x: x["unit_number"]):
                kept_unit_numbers.add(u["unit_number"])
                if u["unit_number"] in existing_units:
                    unit_id = existing_units[u["unit_number"]]
                    conn.execute(
                        "UPDATE units SET unit_name = ? WHERE id = ?",
                        (u["unit_name"], unit_id),
                    )
                    conn.execute("DELETE FROM unit_topics WHERE unit_id = ?", (unit_id,))
                else:
                    cursor = conn.execute(
                        "INSERT INTO units (syllabus_id, unit_number, unit_name) VALUES (?, ?, ?)",
                        (syllabus_id, u["unit_number"], u["unit_name"]),
                    )
                    unit_id = cursor.lastrowid

                for topic in u["topics"]:
                    conn.execute(
                        "INSERT INTO unit_topics (unit_id, topic_name) VALUES (?, ?)",
                        (unit_id, topic),
                    )

            # Remove any deleted units
            for old_num, old_id in existing_units.items():
                if old_num not in kept_unit_numbers:
                    conn.execute("DELETE FROM units WHERE id = ?", (old_id,))

            conn.execute(
                "UPDATE syllabuses SET status = 'Processed' WHERE id = ?", (syllabus_id,)
            )
            conn.commit()

            # Automatically match any previously unassigned questions for this subject
            saved_units = fetch_units_with_topics(conn, syllabus_id)
            unassigned = conn.execute(
                "SELECT id, question_text FROM questions WHERE subject_id = ? AND unit_id IS NULL",
                (subject_id,),
            ).fetchall()
            newly_matched = 0
            for q in unassigned:
                matched_id, _score = match_question_to_unit(q["question_text"], saved_units)
                if matched_id:
                    conn.execute("UPDATE questions SET unit_id = ? WHERE id = ?", (matched_id, q["id"]))
                    newly_matched += 1
            if newly_matched:
                conn.commit()

            return jsonify({
                "message": f"Saved {len(saved_units)} unit(s) successfully!"
                + (f" Auto-matched {newly_matched} existing question(s) to units." if newly_matched else ""),
                "syllabus_id": syllabus_id,
                "units": saved_units,
                "unit_count": len(saved_units),
            }), 200
        except sqlite3.Error as exc:
            print(f"[DB ERROR] save_syllabus_units: {exc}")
            return jsonify({"error": "Database error while saving syllabus units."}), 500
        finally:
            conn.close()

    def _process_previous_paper_questions(conn, paper_row):
        """Extract/re-extract questions from a previous paper, match units, and update frequencies."""
        raw_text = paper_row["raw_text"]
        if not raw_text:
            raw_text = extract_text_from_file(paper_row["file_path"])
            conn.execute("UPDATE previous_papers SET raw_text = ? WHERE id = ?", (raw_text, paper_row["id"]))

        extracted = parse_questions_text(raw_text)

        # Remove old questions belonging to this paper before inserting fresh ones
        conn.execute("DELETE FROM questions WHERE paper_id = ?", (paper_row["id"],))

        syllabus = get_latest_syllabus_for_subject(conn, paper_row["subject_id"], require_processed=True)
        units = fetch_units_with_topics(conn, syllabus["id"]) if syllabus else []

        matched_count = 0
        for q_item in extracted:
            unit_id, _score = match_question_to_unit(
                q_item["question_text"], units, unit_hint=q_item.get("unit_hint")
            )
            if unit_id is not None:
                matched_count += 1
            marks = int(q_item.get("marks") or 5)
            difficulty = estimate_difficulty(q_item["question_text"], marks)
            norm = normalize_text(q_item["question_text"])

            conn.execute(
                """
                INSERT INTO questions (
                    college_id, subject_id, paper_id, unit_id, exam_year,
                    marks, difficulty, question_text, normalized_text, frequency
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    paper_row["college_id"],
                    paper_row["subject_id"],
                    paper_row["id"],
                    unit_id,
                    paper_row["exam_year"],
                    marks,
                    difficulty,
                    q_item["question_text"],
                    norm,
                ),
            )

        status = "Processed" if extracted else "No Questions Found"
        conn.execute("UPDATE previous_papers SET status = ? WHERE id = ?", (status, paper_row["id"]))
        conn.commit()

        # Recalculate repeated-question frequencies across the whole subject
        repeated_groups = recalculate_subject_frequencies(paper_row["subject_id"], app.config["DB_PATH"])
        return {
            "extracted_count": len(extracted),
            "matched_count": matched_count,
            "unassigned_count": len(extracted) - matched_count,
            "repeated_groups": repeated_groups,
            "status": status,
            "has_syllabus": bool(syllabus),
        }

    @app.route("/api/admin/previous-paper/upload", methods=["POST"])
    @role_required_api("admin")
    def admin_upload_previous_paper():
        college_name = (request.form.get("college_name") or "").strip()
        branch = (request.form.get("branch") or "").strip()
        semester = (request.form.get("semester") or "").strip()
        subject_id_raw = (request.form.get("subject_id") or "").strip()
        subject_name = (request.form.get("subject_name") or "").strip()
        subject_code = (request.form.get("subject_code") or "").strip()
        academic_year = (request.form.get("academic_year") or "").strip()
        exam_year = (request.form.get("exam_year") or "").strip()
        uploaded_file = request.files.get("file")

        if not uploaded_file or not uploaded_file.filename:
            return jsonify({"error": "Please select a PDF or TXT question paper file."}), 400
        if not exam_year:
            return jsonify({"error": "Examination Year is required."}), 400
        if not allowed_file(uploaded_file.filename, {"pdf", "txt"}):
            return jsonify({"error": "Only PDF or TXT files are allowed for previous-year papers."}), 400

        conn = db()
        file_path = None
        try:
            # Allow selecting an existing subject by subject_id OR typing details
            if subject_id_raw:
                subj = conn.execute(
                    """
                    SELECT s.*, c.name AS college_name
                    FROM subjects s JOIN colleges c ON s.college_id = c.id
                    WHERE s.id = ?
                    """,
                    (int(subject_id_raw),),
                ).fetchone()
                if not subj:
                    return jsonify({"error": "Selected subject could not be found."}), 404
                college_id = subj["college_id"]
                subject_id = subj["id"]
                branch = branch or subj["branch"]
                semester = semester or subj["semester"]
                college_name = college_name or subj["college_name"]
                subject_name = subj["subject_name"]
            else:
                missing = []
                if not college_name:
                    missing.append("College Name")
                if not branch:
                    missing.append("Branch")
                if not semester:
                    missing.append("Semester")
                if not subject_name:
                    missing.append("Subject")
                if missing:
                    return jsonify({"error": f"Please provide: {', '.join(missing)}."}), 400
                code = subject_code or "".join(ch for ch in subject_name.upper() if ch.isalnum())[:8]
                year_for_subject = academic_year or exam_year
                college_id = get_or_create_college(conn, college_name)
                subject_id = get_or_create_subject(
                    conn, college_id, branch, year_for_subject, semester, subject_name, code
                )

            orig_name, file_path = save_uploaded_file(uploaded_file, PAPERS_UPLOAD_DIR, "paper")
            raw_text = extract_text_from_file(file_path)

            user = get_current_user()
            cursor = conn.execute(
                """
                INSERT INTO previous_papers (
                    college_id, subject_id, branch, semester, exam_year,
                    file_name, file_path, raw_text, uploaded_by, status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Uploaded')
                """,
                (college_id, subject_id, branch, semester, exam_year, orig_name, file_path, raw_text, user["id"]),
            )
            paper_id = cursor.lastrowid
            conn.commit()

            paper_row = conn.execute("SELECT * FROM previous_papers WHERE id = ?", (paper_id,)).fetchone()
            summary = _process_previous_paper_questions(conn, paper_row)

            msg = (
                f"Uploaded '{orig_name}' and extracted {summary['extracted_count']} question(s). "
                f"{summary['matched_count']} matched to syllabus unit(s)."
            )
            if not summary["has_syllabus"]:
                msg += " Note: Upload and save the subject's syllabus to enable automatic unit matching."
            elif summary["unassigned_count"] > 0:
                msg += f" {summary['unassigned_count']} question(s) need manual unit assignment (click View)."

            return jsonify({
                "message": msg,
                "paper_id": paper_id,
                "subject_id": subject_id,
                "summary": summary,
            }), 201
        except ValueError as exc:
            if file_path and os.path.exists(file_path):
                os.remove(file_path)
            return jsonify({"error": str(exc)}), 400
        except sqlite3.Error as exc:
            print(f"[DB ERROR] admin_upload_previous_paper: {exc}")
            if file_path and os.path.exists(file_path):
                os.remove(file_path)
            return jsonify({"error": "Database error while saving previous-year paper."}), 500
        finally:
            conn.close()

    @app.route("/api/admin/previous-paper/<int:paper_id>", methods=["GET"])
    @role_required_api("admin")
    def admin_get_previous_paper(paper_id):
        conn = db()
        try:
            paper = conn.execute(
                """
                SELECT pp.*, s.subject_name, s.subject_code, c.name AS college_name
                FROM previous_papers pp
                JOIN subjects s ON pp.subject_id = s.id
                JOIN colleges c ON pp.college_id = c.id
                WHERE pp.id = ?
                """,
                (paper_id,),
            ).fetchone()
            if not paper:
                return jsonify({"error": "Previous-year paper not found."}), 404

            questions = [
                dict(r) for r in conn.execute(
                    """
                    SELECT q.*, u.unit_number, u.unit_name
                    FROM questions q
                    LEFT JOIN units u ON q.unit_id = u.id
                    WHERE q.paper_id = ?
                    ORDER BY q.id ASC
                    """,
                    (paper_id,),
                ).fetchall()
            ]
            syllabus = get_latest_syllabus_for_subject(conn, paper["subject_id"], require_processed=True)
            units = fetch_units_with_topics(conn, syllabus["id"]) if syllabus else []

            return jsonify({
                "paper": {
                    "id": paper["id"],
                    "college_name": paper["college_name"],
                    "subject_id": paper["subject_id"],
                    "subject_name": paper["subject_name"],
                    "subject_code": paper["subject_code"],
                    "branch": paper["branch"],
                    "semester": paper["semester"],
                    "exam_year": paper["exam_year"],
                    "file_name": paper["file_name"],
                    "status": paper["status"],
                    "raw_text_preview": (paper["raw_text"] or "")[:4000],
                },
                "questions": questions,
                "available_units": units,
            }), 200
        finally:
            conn.close()

    @app.route("/api/admin/previous-paper/<int:paper_id>/process", methods=["POST"])
    @role_required_api("admin")
    def admin_reprocess_previous_paper(paper_id):
        conn = db()
        try:
            paper_row = conn.execute("SELECT * FROM previous_papers WHERE id = ?", (paper_id,)).fetchone()
            if not paper_row:
                return jsonify({"error": "Previous-year paper not found."}), 404
            summary = _process_previous_paper_questions(conn, paper_row)
            return jsonify({
                "message": f"Re-processed! Found {summary['extracted_count']} question(s), {summary['matched_count']} matched to units.",
                "summary": summary,
            }), 200
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        finally:
            conn.close()

    @app.route("/api/admin/questions/<int:question_id>", methods=["PUT"])
    @role_required_api("admin")
    def admin_update_question(question_id):
        data = get_json_body()
        conn = db()
        try:
            existing = conn.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
            if not existing:
                return jsonify({"error": "Question not found."}), 404

            question_text = (data.get("question_text") or existing["question_text"]).strip()
            if not question_text:
                return jsonify({"error": "Question text cannot be empty."}), 400

            try:
                marks = int(data.get("marks", existing["marks"]))
            except (TypeError, ValueError):
                return jsonify({"error": "Marks must be a valid integer."}), 400
            if marks <= 0 or marks > 50:
                return jsonify({"error": "Marks must be between 1 and 50."}), 400

            difficulty = data.get("difficulty", existing["difficulty"])
            if difficulty not in ("Easy", "Medium", "Hard"):
                return jsonify({"error": "Difficulty must be Easy, Medium, or Hard."}), 400

            raw_unit_id = data.get("unit_id", existing["unit_id"])
            unit_id = int(raw_unit_id) if raw_unit_id not in (None, "", "null") else None

            conn.execute(
                """
                UPDATE questions
                SET question_text = ?, normalized_text = ?, marks = ?, difficulty = ?, unit_id = ?
                WHERE id = ?
                """,
                (question_text, normalize_text(question_text), marks, difficulty, unit_id, question_id),
            )
            conn.commit()
            recalculate_subject_frequencies(existing["subject_id"], app.config["DB_PATH"])
            return jsonify({"message": "Question updated successfully."}), 200
        finally:
            conn.close()

    @app.route("/api/admin/questions/<int:question_id>", methods=["DELETE"])
    @role_required_api("admin")
    def admin_delete_question(question_id):
        conn = db()
        try:
            existing = conn.execute("SELECT subject_id FROM questions WHERE id = ?", (question_id,)).fetchone()
            if not existing:
                return jsonify({"error": "Question not found."}), 404
            conn.execute("DELETE FROM questions WHERE id = ?", (question_id,))
            conn.commit()
            recalculate_subject_frequencies(existing["subject_id"], app.config["DB_PATH"])
            return jsonify({"message": "Question deleted."}), 200
        finally:
            conn.close()

    @app.route("/api/admin/documents", methods=["GET"])
    @role_required_api("admin")
    def admin_list_documents():
        conn = db()
        try:
            syl_rows = conn.execute(
                """
                SELECT sy.id, 'syllabus' AS doc_type, 'Syllabus' AS doc_label,
                       s.subject_name, s.subject_code, c.name AS college_name,
                       sy.file_name, sy.upload_year, sy.status, sy.created_at,
                       (SELECT COUNT(*) FROM units u WHERE u.syllabus_id = sy.id) AS item_count
                FROM syllabuses sy
                JOIN subjects s ON sy.subject_id = s.id
                JOIN colleges c ON s.college_id = c.id
                ORDER BY sy.created_at DESC
                """
            ).fetchall()

            paper_rows = conn.execute(
                """
                SELECT pp.id, 'previous_paper' AS doc_type, 'Previous Paper' AS doc_label,
                       s.subject_name, s.subject_code, c.name AS college_name,
                       pp.file_name, pp.exam_year AS upload_year, pp.status, pp.created_at,
                       (SELECT COUNT(*) FROM questions q WHERE q.paper_id = pp.id) AS item_count
                FROM previous_papers pp
                JOIN subjects s ON pp.subject_id = s.id
                JOIN colleges c ON pp.college_id = c.id
                ORDER BY pp.created_at DESC
                """
            ).fetchall()

            documents = [dict(r) for r in syl_rows] + [dict(r) for r in paper_rows]
            documents.sort(key=lambda d: d.get("created_at") or "", reverse=True)
            return jsonify({"documents": documents}), 200
        finally:
            conn.close()

    @app.route("/api/admin/documents/<doc_type>/<int:doc_id>/file", methods=["GET"])
    @role_required_api("admin")
    def admin_download_document(doc_type, doc_id):
        conn = db()
        try:
            if doc_type == "syllabus":
                row = conn.execute("SELECT file_name, file_path FROM syllabuses WHERE id = ?", (doc_id,)).fetchone()
            elif doc_type == "previous_paper":
                row = conn.execute("SELECT file_name, file_path FROM previous_papers WHERE id = ?", (doc_id,)).fetchone()
            else:
                return jsonify({"error": "Invalid document type."}), 400

            if not row:
                return jsonify({"error": "Document not found."}), 404

            target_path = row["file_path"]
            if (not target_path or not os.path.exists(target_path)) and target_path:
                # Fallback to bundled uploads/ directory on Vercel for pre-committed files
                subfolder = "syllabus" if doc_type == "syllabus" else "previous_papers"
                fallback_path = os.path.join(BASE_DIR, "uploads", subfolder, os.path.basename(target_path))
                if os.path.exists(fallback_path):
                    target_path = fallback_path

            if not target_path or not os.path.exists(target_path):
                return jsonify({"error": "File is missing on disk."}), 404

            return send_file(target_path, as_attachment=False, download_name=row["file_name"])
        finally:
            conn.close()

    @app.route("/api/admin/documents/<doc_type>/<int:doc_id>", methods=["DELETE"])
    @role_required_api("admin")
    def admin_delete_document(doc_type, doc_id):
        conn = db()
        try:
            if doc_type == "syllabus":
                row = conn.execute("SELECT file_path FROM syllabuses WHERE id = ?", (doc_id,)).fetchone()
                if not row:
                    return jsonify({"error": "Syllabus not found."}), 404
                conn.execute("DELETE FROM syllabuses WHERE id = ?", (doc_id,))
                conn.commit()
            elif doc_type == "previous_paper":
                row = conn.execute(
                    "SELECT file_path, subject_id FROM previous_papers WHERE id = ?", (doc_id,)
                ).fetchone()
                if not row:
                    return jsonify({"error": "Previous-year paper not found."}), 404
                subject_id = row["subject_id"]
                conn.execute("DELETE FROM previous_papers WHERE id = ?", (doc_id,))
                conn.commit()
                recalculate_subject_frequencies(subject_id, app.config["DB_PATH"])
            else:
                return jsonify({"error": "Invalid document type."}), 400

            if row["file_path"] and os.path.exists(row["file_path"]):
                try:
                    os.remove(row["file_path"])
                except OSError as exc:
                    print(f"[FILE WARN] Could not remove {row['file_path']}: {exc}")

            return jsonify({"message": "Document deleted successfully."}), 200
        finally:
            conn.close()

    # =========================================================================
    # Teacher-Only API Routes (Strict Ownership & Role Verification)
    # =========================================================================

    @app.route("/api/teacher/dashboard", methods=["GET"])
    @role_required_api("teacher")
    def teacher_dashboard_data():
        user = get_current_user()
        conn = db()
        try:
            subjects = [
                dict(r) for r in conn.execute(
                    """
                    SELECT s.id, s.subject_name, s.subject_code, s.branch, s.semester, s.academic_year,
                           c.name AS college_name,
                           (SELECT COUNT(*) FROM units u
                            JOIN syllabuses sy ON u.syllabus_id = sy.id
                            WHERE sy.subject_id = s.id AND sy.status = 'Processed'
                              AND sy.id = (SELECT id FROM syllabuses WHERE subject_id = s.id AND status = 'Processed' ORDER BY id DESC LIMIT 1)
                           ) AS unit_count,
                           (SELECT COUNT(*) FROM questions q WHERE q.subject_id = s.id) AS question_count
                    FROM subjects s
                    JOIN colleges c ON s.college_id = c.id
                    ORDER BY s.subject_name ASC
                    """
                ).fetchall()
            ]

            papers = [
                dict(r) for r in conn.execute(
                    """
                    SELECT gp.id, gp.exam_type, gp.total_marks, gp.duration_hours, gp.branch, gp.semester,
                           gp.academic_year, gp.pdf_filename, gp.created_at,
                           s.subject_name, s.subject_code, c.name AS college_name,
                           gp.questions_json
                    FROM generated_papers gp
                    JOIN subjects s ON gp.subject_id = s.id
                    JOIN colleges c ON gp.college_id = c.id
                    WHERE gp.teacher_id = ?
                    ORDER BY gp.created_at DESC
                    """,
                    (user["id"],),
                ).fetchall()
            ]

            # Summarize achieved marks for each paper
            for p in papers:
                try:
                    units_data = json.loads(p.pop("questions_json"))
                    p["achieved_marks"] = sum(
                        int(q.get("marks", 0)) for u in units_data for q in u.get("questions", [])
                    )
                    p["unit_count"] = len(units_data)
                except Exception:
                    p["achieved_marks"] = 0
                    p["unit_count"] = 0

            return jsonify({
                "teacher": user,
                "available_subjects": subjects,
                "total_papers": len(papers),
                "recent_papers": papers[:10],
                "all_papers": papers,
            }), 200
        finally:
            conn.close()

    @app.route("/api/papers/my-papers", methods=["GET"])
    @role_required_api("teacher")
    def teacher_my_papers():
        user = get_current_user()
        conn = db()
        try:
            rows = conn.execute(
                """
                SELECT gp.id, gp.exam_type, gp.total_marks, gp.duration_hours, gp.branch, gp.semester,
                       gp.academic_year, gp.selection_mode, gp.difficulty, gp.pdf_filename, gp.created_at,
                       s.subject_name, s.subject_code, c.name AS college_name, gp.questions_json
                FROM generated_papers gp
                JOIN subjects s ON gp.subject_id = s.id
                JOIN colleges c ON gp.college_id = c.id
                WHERE gp.teacher_id = ?
                ORDER BY gp.created_at DESC
                """,
                (user["id"],),
            ).fetchall()
            papers = []
            for r in rows:
                item = dict(r)
                units_data = json.loads(item.pop("questions_json"))
                item["achieved_marks"] = sum(
                    int(q.get("marks", 0)) for u in units_data for q in u.get("questions", [])
                )
                item["unit_count"] = len(units_data)
                papers.append(item)
            return jsonify({"papers": papers}), 200
        finally:
            conn.close()

    @app.route("/api/papers/generate", methods=["POST"])
    @role_required_api("teacher")
    def generate_paper_api():
        data = get_json_body()
        user = get_current_user()

        try:
            subject_id = int(data.get("subject_id"))
        except (TypeError, ValueError):
            return jsonify({"error": "Please select a valid subject."}), 400

        exam_type = (data.get("exam_type") or "Semester").strip()
        duration_hours = (data.get("duration_hours") or "3 Hours").strip()
        selection_mode = (data.get("selection_mode") or "Most Repeated Questions").strip()
        difficulty = (data.get("difficulty") or "Mixed").strip()

        try:
            total_marks = int(data.get("total_marks", 0))
        except (TypeError, ValueError):
            return jsonify({"error": "Please select a valid Total Marks value."}), 400
        if total_marks <= 0 or total_marks > 500:
            return jsonify({"error": "Total marks must be between 1 and 500."}), 400

        conn = db()
        try:
            subj = conn.execute(
                """
                SELECT s.*, c.name AS college_name
                FROM subjects s
                JOIN colleges c ON s.college_id = c.id
                WHERE s.id = ?
                """,
                (subject_id,),
            ).fetchone()
            if not subj:
                return jsonify({"error": "Selected subject not found."}), 404

            syllabus = get_latest_syllabus_for_subject(conn, subject_id, require_processed=True)
            if not syllabus:
                return jsonify({
                    "error": "Missing syllabus for this subject. Please ask the administrator to upload and process the syllabus."
                }), 400

            units = fetch_units_with_topics(conn, syllabus["id"])
            if not units:
                return jsonify({"error": "This syllabus has no saved units yet."}), 400

            # Load questions strictly for this subject grouped by their assigned unit_id
            q_rows = conn.execute(
                """
                SELECT id, unit_id, exam_year, marks, difficulty, question_text, frequency
                FROM questions
                WHERE subject_id = ? AND unit_id IS NOT NULL
                ORDER BY frequency DESC, exam_year DESC
                """,
                (subject_id,),
            ).fetchall()

            if not q_rows:
                return jsonify({
                    "error": "No previous-year questions are assigned to units for this subject yet. "
                    "Please ask the administrator to upload previous-year question papers."
                }), 400

            questions_by_unit = {}
            for q in q_rows:
                questions_by_unit.setdefault(q["unit_id"], []).append(dict(q))

            seed = random.randint(1, 1_000_000) if selection_mode == "Mixed Questions" else None
            result = generate_question_paper(
                units=units,
                questions_by_unit=questions_by_unit,
                total_marks=total_marks,
                selection_mode=selection_mode,
                difficulty=difficulty,
                seed=seed,
            )

            cursor = conn.execute(
                """
                INSERT INTO generated_papers (
                    teacher_id, college_id, subject_id, syllabus_id,
                    branch, academic_year, semester, exam_type, total_marks,
                    duration_hours, selection_mode, difficulty,
                    distribution_json, questions_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user["id"],
                    subj["college_id"],
                    subj["id"],
                    syllabus["id"],
                    subj["branch"],
                    subj["academic_year"],
                    subj["semester"],
                    exam_type,
                    total_marks,
                    duration_hours,
                    selection_mode,
                    difficulty,
                    json.dumps(result["distribution"]),
                    json.dumps(result["units"]),
                ),
            )
            paper_id = cursor.lastrowid
            conn.commit()

            # Build PDF only if complete (or wait until teacher edits/downloads)
            pdf_filename = None
            if result["is_complete"]:
                pdf_filename, _pdf_path = build_and_store_paper_pdf(conn, paper_id)

            return jsonify({
                "message": (
                    "Question paper generated successfully!"
                    if result["is_complete"]
                    else "Draft paper generated with warnings. Please review the warnings below before downloading."
                ),
                "paper": {
                    "id": paper_id,
                    "college_name": subj["college_name"],
                    "subject_id": subj["id"],
                    "subject_name": subj["subject_name"],
                    "subject_code": subj["subject_code"],
                    "branch": subj["branch"],
                    "academic_year": subj["academic_year"],
                    "semester": subj["semester"],
                    "exam_type": exam_type,
                    "total_marks": total_marks,
                    "achieved_marks": result["achieved_marks"],
                    "duration_hours": duration_hours,
                    "selection_mode": selection_mode,
                    "difficulty": difficulty,
                    "is_complete": result["is_complete"],
                    "warnings": result["warnings"],
                    "analysis_method": result["analysis_method"],
                    "distribution": result["distribution"],
                    "units": result["units"],
                    "pdf_filename": pdf_filename,
                },
                "unit_question_bank": questions_by_unit,
            }), 201
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except sqlite3.Error as exc:
            print(f"[DB ERROR] generate_paper_api: {exc}")
            return jsonify({"error": "Database error while generating question paper."}), 500
        finally:
            conn.close()

    @app.route("/api/papers/<int:paper_id>", methods=["GET"])
    @role_required_api("teacher")
    def get_teacher_paper(paper_id):
        user = get_current_user()
        conn = db()
        try:
            row = conn.execute(
                """
                SELECT gp.*, c.name AS college_name, s.subject_name, s.subject_code
                FROM generated_papers gp
                JOIN colleges c ON gp.college_id = c.id
                JOIN subjects s ON gp.subject_id = s.id
                WHERE gp.id = ?
                """,
                (paper_id,),
            ).fetchone()
            if not row:
                return jsonify({"error": "Generated paper not found."}), 404
            if row["teacher_id"] != user["id"]:
                return jsonify({"error": "Access denied. You can only view your own generated papers."}), 403

            units = json.loads(row["questions_json"])
            distribution = json.loads(row["distribution_json"])
            validation = validate_paper_marks(units, row["total_marks"])

            q_rows = conn.execute(
                """
                SELECT id, unit_id, exam_year, marks, difficulty, question_text, frequency
                FROM questions
                WHERE subject_id = ? AND unit_id IS NOT NULL
                ORDER BY frequency DESC, exam_year DESC
                """,
                (row["subject_id"],),
            ).fetchall()
            bank = {}
            for q in q_rows:
                bank.setdefault(str(q["unit_id"]), []).append(dict(q))

            return jsonify({
                "paper": {
                    "id": row["id"],
                    "college_name": row["college_name"],
                    "subject_id": row["subject_id"],
                    "subject_name": row["subject_name"],
                    "subject_code": row["subject_code"],
                    "branch": row["branch"],
                    "academic_year": row["academic_year"],
                    "semester": row["semester"],
                    "exam_type": row["exam_type"],
                    "total_marks": row["total_marks"],
                    "achieved_marks": validation["computed_total"],
                    "duration_hours": row["duration_hours"],
                    "selection_mode": row["selection_mode"],
                    "difficulty": row["difficulty"],
                    "is_complete": validation["is_valid"],
                    "warnings": validation["errors"],
                    "analysis_method": "Rule-Based Analysis (Keyword Matching & Frequency Counting)",
                    "distribution": distribution,
                    "units": units,
                    "pdf_filename": row["pdf_filename"],
                    "created_at": row["created_at"],
                },
                "unit_question_bank": bank,
            }), 200
        finally:
            conn.close()

    @app.route("/api/papers/<int:paper_id>", methods=["PUT"])
    @role_required_api("teacher")
    def update_teacher_paper(paper_id):
        user = get_current_user()
        data = get_json_body()
        updated_units = data.get("units")

        if not isinstance(updated_units, list):
            return jsonify({"error": "Invalid units payload."}), 400

        conn = db()
        try:
            row = conn.execute("SELECT * FROM generated_papers WHERE id = ?", (paper_id,)).fetchone()
            if not row:
                return jsonify({"error": "Generated paper not found."}), 404
            if row["teacher_id"] != user["id"]:
                return jsonify({"error": "Access denied. You can only edit your own generated papers."}), 403

            validation = validate_paper_marks(updated_units, row["total_marks"])
            conn.execute(
                "UPDATE generated_papers SET questions_json = ? WHERE id = ?",
                (json.dumps(updated_units), paper_id),
            )
            conn.commit()

            pdf_filename = row["pdf_filename"]
            if validation["is_valid"]:
                pdf_filename, _pdf_path = build_and_store_paper_pdf(conn, paper_id)

            return jsonify({
                "message": (
                    "Changes saved and marks validated successfully!"
                    if validation["is_valid"]
                    else "Changes saved, but total marks validation has warnings."
                ),
                "validation": validation,
                "units": updated_units,
                "pdf_filename": pdf_filename,
            }), 200
        finally:
            conn.close()

    @app.route("/api/papers/<int:paper_id>/regenerate", methods=["POST"])
    @role_required_api("teacher")
    def regenerate_teacher_paper(paper_id):
        user = get_current_user()
        conn = db()
        try:
            row = conn.execute(
                """
                SELECT gp.*, c.name AS college_name, s.subject_name, s.subject_code
                FROM generated_papers gp
                JOIN colleges c ON gp.college_id = c.id
                JOIN subjects s ON gp.subject_id = s.id
                WHERE gp.id = ?
                """,
                (paper_id,),
            ).fetchone()
            if not row:
                return jsonify({"error": "Generated paper not found."}), 404
            if row["teacher_id"] != user["id"]:
                return jsonify({"error": "Access denied. You can only regenerate your own papers."}), 403

            syllabus = get_latest_syllabus_for_subject(conn, row["subject_id"], require_processed=True)
            if not syllabus:
                return jsonify({"error": "No processed syllabus found for this subject."}), 400
            units = fetch_units_with_topics(conn, syllabus["id"])

            q_rows = conn.execute(
                """
                SELECT id, unit_id, exam_year, marks, difficulty, question_text, frequency
                FROM questions
                WHERE subject_id = ? AND unit_id IS NOT NULL
                """,
                (row["subject_id"],),
            ).fetchall()
            questions_by_unit = {}
            for q in q_rows:
                questions_by_unit.setdefault(q["unit_id"], []).append(dict(q))

            result = generate_question_paper(
                units=units,
                questions_by_unit=questions_by_unit,
                total_marks=row["total_marks"],
                selection_mode=row["selection_mode"],
                difficulty=row["difficulty"],
                seed=random.randint(1, 1_000_000),
            )

            conn.execute(
                """
                UPDATE generated_papers
                SET distribution_json = ?, questions_json = ?
                WHERE id = ?
                """,
                (json.dumps(result["distribution"]), json.dumps(result["units"]), paper_id),
            )
            conn.commit()

            pdf_filename = row["pdf_filename"]
            if result["is_complete"]:
                pdf_filename, _pdf_path = build_and_store_paper_pdf(conn, paper_id)

            return jsonify({
                "message": "Question paper regenerated!",
                "paper": {
                    "id": paper_id,
                    "college_name": row["college_name"],
                    "subject_id": row["subject_id"],
                    "subject_name": row["subject_name"],
                    "subject_code": row["subject_code"],
                    "branch": row["branch"],
                    "academic_year": row["academic_year"],
                    "semester": row["semester"],
                    "exam_type": row["exam_type"],
                    "total_marks": row["total_marks"],
                    "achieved_marks": result["achieved_marks"],
                    "duration_hours": row["duration_hours"],
                    "selection_mode": row["selection_mode"],
                    "difficulty": row["difficulty"],
                    "is_complete": result["is_complete"],
                    "warnings": result["warnings"],
                    "analysis_method": result["analysis_method"],
                    "distribution": result["distribution"],
                    "units": result["units"],
                    "pdf_filename": pdf_filename,
                },
            }), 200
        finally:
            conn.close()

    @app.route("/api/papers/<int:paper_id>/download", methods=["GET"])
    @role_required_api("teacher")
    def download_teacher_paper(paper_id):
        user = get_current_user()
        conn = db()
        try:
            row = conn.execute("SELECT * FROM generated_papers WHERE id = ?", (paper_id,)).fetchone()
            if not row:
                return jsonify({"error": "Generated paper not found."}), 404
            if row["teacher_id"] != user["id"]:
                return jsonify({"error": "Access denied. You can only download your own generated papers."}), 403

            # Always rebuild fresh PDF so edits are reflected accurately
            try:
                pdf_filename, pdf_path = build_and_store_paper_pdf(conn, paper_id)
            except Exception as exc:
                print(f"[PDF GEN ERROR] paper_id={paper_id}: {exc}")
                return jsonify({"error": "Failed to generate PDF file. Please check the Flask terminal."}), 500

            if not pdf_path or not os.path.exists(pdf_path):
                return jsonify({"error": "PDF file could not be generated."}), 500

            return send_file(pdf_path, as_attachment=True, download_name=pdf_filename)
        finally:
            conn.close()

    @app.route("/api/papers/<int:paper_id>", methods=["DELETE"])
    @role_required_api("teacher")
    def delete_teacher_paper(paper_id):
        user = get_current_user()
        conn = db()
        try:
            row = conn.execute("SELECT * FROM generated_papers WHERE id = ?", (paper_id,)).fetchone()
            if not row:
                return jsonify({"error": "Generated paper not found."}), 404
            if row["teacher_id"] != user["id"]:
                return jsonify({"error": "Access denied. You can only delete your own generated papers."}), 403

            if row["pdf_path"] and os.path.exists(row["pdf_path"]):
                try:
                    os.remove(row["pdf_path"])
                except OSError:
                    pass

            conn.execute("DELETE FROM generated_papers WHERE id = ?", (paper_id,))
            conn.commit()
            return jsonify({"message": "Generated paper deleted successfully."}), 200
        finally:
            conn.close()

    return app


app = create_app()


if __name__ == "__main__":
    print("=" * 65)
    print("  AI-BASED QUESTION PAPER GENERATOR (Flask + SQLite)")
    print("=" * 65)
    print("  Open in your browser: http://127.0.0.1:5000")
    print(f"  Admin Authorization Code (for adding extra admins): {get_admin_setup_code()}")
    print("  (First admin account can be registered directly without a code.)")
    print("=" * 65)
    app.run(host="127.0.0.1", port=5000, debug=True)
