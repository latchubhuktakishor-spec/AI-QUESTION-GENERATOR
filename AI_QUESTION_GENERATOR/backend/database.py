"""
database.py
Handles SQLite database connection, folder setup, and table creation.
All tables use proper foreign key relationships to keep data organized.
"""

import os
import shutil
import sqlite3
import tempfile

# Project root directory (one level above backend/)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Detect serverless read-only environments such as Vercel.
# On Vercel (Linux), tempfile.gettempdir() resolves to /tmp (the only writable directory).
IS_VERCEL = bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))
WRITABLE_BASE_DIR = os.path.join(tempfile.gettempdir(), "aiqg") if IS_VERCEL else BASE_DIR

BUNDLED_DB_PATH = os.path.join(BASE_DIR, "database", "questions.db")
DATABASE_DIR = os.path.join(WRITABLE_BASE_DIR, "database")
DB_PATH = os.path.join(DATABASE_DIR, "questions.db")

SYLLABUS_UPLOAD_DIR = os.path.join(WRITABLE_BASE_DIR, "uploads", "syllabus")
PAPERS_UPLOAD_DIR = os.path.join(WRITABLE_BASE_DIR, "uploads", "previous_papers")
GENERATED_PAPERS_DIR = os.path.join(WRITABLE_BASE_DIR, "generated_papers")


def ensure_directories():
    """Make sure all required writable project folders exist."""
    for folder in (DATABASE_DIR, SYLLABUS_UPLOAD_DIR, PAPERS_UPLOAD_DIR, GENERATED_PAPERS_DIR):
        os.makedirs(folder, exist_ok=True)

    # On Vercel cold starts, seed /tmp/aiqg/database/questions.db from the bundled DB if present.
    if IS_VERCEL and os.path.exists(BUNDLED_DB_PATH) and not os.path.exists(DB_PATH):
        try:
            shutil.copy2(BUNDLED_DB_PATH, DB_PATH)
        except OSError as exc:
            print(f"[DB WARN] Could not seed /tmp database from bundle: {exc}")


def get_db_connection(db_path=None):
    """
    Create and return a SQLite connection.
    Rows can be accessed by column name like a dictionary (row['column_name']).
    """
    path = db_path or DB_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path=None):
    """Create all required tables if they do not already exist."""
    ensure_directories()
    conn = get_db_connection(db_path)
    cursor = conn.cursor()

    try:
        # 1. Users table (separate roles for 'teacher' and 'admin')
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('teacher', 'admin')),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 2. Colleges table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS colleges (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 3. Subjects table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS subjects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                college_id INTEGER NOT NULL,
                branch TEXT NOT NULL,
                academic_year TEXT NOT NULL,
                semester TEXT NOT NULL,
                subject_name TEXT NOT NULL,
                subject_code TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (college_id) REFERENCES colleges(id) ON DELETE CASCADE,
                UNIQUE(college_id, branch, academic_year, semester, subject_code)
            )
        """)

        # 4. Syllabuses table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS syllabuses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                subject_id INTEGER NOT NULL,
                file_name TEXT NOT NULL,
                file_path TEXT NOT NULL,
                raw_text TEXT DEFAULT '',
                uploaded_by INTEGER,
                upload_year TEXT,
                status TEXT DEFAULT 'Pending Review',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE,
                FOREIGN KEY (uploaded_by) REFERENCES users(id) ON DELETE SET NULL
            )
        """)

        # 5. Units table (supports ANY number of units per syllabus)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS units (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                syllabus_id INTEGER NOT NULL,
                unit_number INTEGER NOT NULL,
                unit_name TEXT NOT NULL,
                FOREIGN KEY (syllabus_id) REFERENCES syllabuses(id) ON DELETE CASCADE,
                UNIQUE(syllabus_id, unit_number)
            )
        """)

        # 6. Unit Topics table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS unit_topics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                unit_id INTEGER NOT NULL,
                topic_name TEXT NOT NULL,
                FOREIGN KEY (unit_id) REFERENCES units(id) ON DELETE CASCADE
            )
        """)

        # 7. Previous-Year Papers table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS previous_papers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                college_id INTEGER NOT NULL,
                subject_id INTEGER NOT NULL,
                branch TEXT NOT NULL,
                semester TEXT NOT NULL,
                exam_year TEXT NOT NULL,
                file_name TEXT NOT NULL,
                file_path TEXT NOT NULL,
                raw_text TEXT DEFAULT '',
                uploaded_by INTEGER,
                status TEXT DEFAULT 'Uploaded',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (college_id) REFERENCES colleges(id) ON DELETE CASCADE,
                FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE,
                FOREIGN KEY (uploaded_by) REFERENCES users(id) ON DELETE SET NULL
            )
        """)

        # 8. Questions table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                college_id INTEGER NOT NULL,
                subject_id INTEGER NOT NULL,
                paper_id INTEGER,
                unit_id INTEGER,
                exam_year TEXT NOT NULL,
                marks INTEGER NOT NULL DEFAULT 5,
                difficulty TEXT DEFAULT 'Medium' CHECK(difficulty IN ('Easy', 'Medium', 'Hard')),
                question_text TEXT NOT NULL,
                normalized_text TEXT NOT NULL,
                frequency INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (college_id) REFERENCES colleges(id) ON DELETE CASCADE,
                FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE,
                FOREIGN KEY (paper_id) REFERENCES previous_papers(id) ON DELETE CASCADE,
                FOREIGN KEY (unit_id) REFERENCES units(id) ON DELETE SET NULL
            )
        """)

        # 9. Generated Papers table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS generated_papers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                teacher_id INTEGER NOT NULL,
                college_id INTEGER NOT NULL,
                subject_id INTEGER NOT NULL,
                syllabus_id INTEGER,
                branch TEXT NOT NULL,
                academic_year TEXT NOT NULL,
                semester TEXT NOT NULL,
                exam_type TEXT NOT NULL,
                total_marks INTEGER NOT NULL,
                duration_hours TEXT NOT NULL,
                selection_mode TEXT NOT NULL,
                difficulty TEXT NOT NULL,
                distribution_json TEXT NOT NULL,
                questions_json TEXT NOT NULL,
                pdf_filename TEXT,
                pdf_path TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (teacher_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (college_id) REFERENCES colleges(id) ON DELETE CASCADE,
                FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE,
                FOREIGN KEY (syllabus_id) REFERENCES syllabuses(id) ON DELETE SET NULL
            )
        """)

        conn.commit()
    finally:
        conn.close()


def get_or_create_college(conn, college_name):
    """Find an existing college by name or insert a new one, returning its id."""
    cleaned = college_name.strip()
    row = conn.execute(
        "SELECT id FROM colleges WHERE LOWER(name) = LOWER(?)", (cleaned,)
    ).fetchone()
    if row:
        return row["id"]
    cursor = conn.execute("INSERT INTO colleges (name) VALUES (?)", (cleaned,))
    return cursor.lastrowid


def get_or_create_subject(conn, college_id, branch, academic_year, semester, subject_name, subject_code):
    """Find an existing subject or insert a new one, returning its id."""
    branch = branch.strip()
    academic_year = academic_year.strip()
    semester = semester.strip()
    subject_name = subject_name.strip()
    subject_code = subject_code.strip().upper()

    row = conn.execute(
        """
        SELECT id FROM subjects
        WHERE college_id = ?
          AND LOWER(branch) = LOWER(?)
          AND LOWER(academic_year) = LOWER(?)
          AND LOWER(semester) = LOWER(?)
          AND LOWER(subject_code) = LOWER(?)
        """,
        (college_id, branch, academic_year, semester, subject_code),
    ).fetchone()
    if row:
        # Update subject name if it changed
        conn.execute(
            "UPDATE subjects SET subject_name = ? WHERE id = ?",
            (subject_name, row["id"]),
        )
        return row["id"]

    cursor = conn.execute(
        """
        INSERT INTO subjects (college_id, branch, academic_year, semester, subject_name, subject_code)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (college_id, branch, academic_year, semester, subject_name, subject_code),
    )
    return cursor.lastrowid
