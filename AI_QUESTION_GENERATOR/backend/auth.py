"""
auth.py
Handles user registration, password hashing, login, logout,
and strict role-based access control using Flask sessions.
"""

import os
import re
import hmac
import sqlite3
from functools import wraps
from flask import session, jsonify, redirect, request
from werkzeug.security import generate_password_hash, check_password_hash

from database import get_db_connection

# Regular expression for basic email validation
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_REGEX = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")

# Admin Authorization Code used when registering ADDITIONAL admins after the first one.
# You can override this by setting the ADMIN_SETUP_CODE environment variable in Windows.
DEFAULT_ADMIN_SETUP_CODE = os.environ.get("ADMIN_SETUP_CODE", "AIQG-ADMIN-2026")


def get_admin_setup_code():
    """Return the active admin authorization code (never expose this to the frontend)."""
    return os.environ.get("ADMIN_SETUP_CODE", DEFAULT_ADMIN_SETUP_CODE)


def hash_password(plain_password):
    """Hash a plain-text password securely using Werkzeug."""
    return generate_password_hash(plain_password, method="pbkdf2:sha256")


def verify_password(password_hash, plain_password):
    """Verify a plain-text password against a stored hash."""
    return check_password_hash(password_hash, plain_password)


def count_admins(db_path=None):
    """Return the number of administrator accounts currently in the database."""
    conn = get_db_connection(db_path)
    try:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM users WHERE role = 'admin'").fetchone()
        return row["cnt"] if row else 0
    finally:
        conn.close()


def validate_registration_fields(full_name, email, username, password, confirm_password):
    """Validate common registration inputs and return an error message or None."""
    if not full_name or not full_name.strip():
        return "Full name is required."
    if len(full_name.strip()) < 2:
        return "Full name must be at least 2 characters long."

    if not email or not email.strip():
        return "Email address is required."
    if not EMAIL_REGEX.match(email.strip()):
        return "Please enter a valid email address."

    if not username or not username.strip():
        return "Username is required."
    if not USERNAME_REGEX.match(username.strip()):
        return "Username must be 3-30 characters and contain only letters, numbers, dots, underscores, or hyphens."

    if not password:
        return "Password is required."
    if len(password) < 6:
        return "Password must be at least 6 characters long."

    if password != confirm_password:
        return "Password and Confirm Password do not match."

    return None


def register_user(full_name, email, username, password, confirm_password, role, db_path=None):
    """
    Create a new user account ('teacher' or 'admin') in SQLite.
    Returns (success: bool, message: str, status_code: int, user_dict: dict | None).
    """
    if role not in ("teacher", "admin"):
        return False, "Invalid account role specified.", 400, None

    error = validate_registration_fields(full_name, email, username, password, confirm_password)
    if error:
        return False, error, 400, None

    full_name = full_name.strip()
    email = email.strip().lower()
    username = username.strip()

    conn = get_db_connection(db_path)
    try:
        # Check duplicate username
        existing_username = conn.execute(
            "SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (username,)
        ).fetchone()
        if existing_username:
            return False, "This username is already registered. Please choose another username.", 409, None

        # Check duplicate email
        existing_email = conn.execute(
            "SELECT id FROM users WHERE LOWER(email) = LOWER(?)", (email,)
        ).fetchone()
        if existing_email:
            return False, "This email address is already registered. Please use another email or log in.", 409, None

        password_hash = hash_password(password)
        cursor = conn.execute(
            """
            INSERT INTO users (full_name, email, username, password_hash, role)
            VALUES (?, ?, ?, ?, ?)
            """,
            (full_name, email, username, password_hash, role),
        )
        conn.commit()

        user = {
            "id": cursor.lastrowid,
            "full_name": full_name,
            "email": email,
            "username": username,
            "role": role,
        }
        return True, f"{role.capitalize()} account created successfully.", 201, user

    except sqlite3.IntegrityError:
        return False, "An account with this username or email already exists.", 409, None
    except sqlite3.Error as exc:
        print(f"[AUTH DB ERROR] register_user: {exc}")
        return False, "A database error occurred while creating the account. Please try again.", 500, None
    finally:
        conn.close()


def can_register_admin(admin_code=None, db_path=None):
    """
    Protected admin registration policy:
    1. A logged-in teacher is NEVER allowed to register an admin account.
    2. If ZERO admins exist yet (initial setup), allow creating the first admin.
    3. If at least one admin already exists:
       - Allow if the requester is already logged in as an 'admin', OR
       - Allow if a valid Admin Authorization Code is provided (constant-time check).
    Returns (allowed: bool, message: str).
    """
    current_role = session.get("role")
    if current_role == "teacher":
        return False, "Access denied. Teachers are not permitted to register administrator accounts."

    admin_count = count_admins(db_path)
    if admin_count == 0:
        return True, "Initial administrator setup authorized."

    if current_role == "admin":
        return True, "Authorized by active administrator session."

    expected_code = get_admin_setup_code()
    provided_code = (admin_code or "").strip()
    if provided_code and hmac.compare_digest(provided_code, expected_code):
        return True, "Authorized by valid Admin Authorization Code."

    return (
        False,
        "An administrator already exists. Please enter the valid Admin Authorization Code "
        "(shown in the Flask server terminal) or log in as an existing administrator.",
    )


def authenticate_user(identifier, password, required_role, db_path=None):
    """
    Authenticate a user by username or email and verify their role.
    Returns (success: bool, message: str, status_code: int, user_dict: dict | None).
    """
    if not identifier or not identifier.strip():
        label = "Admin username" if required_role == "admin" else "Email or username"
        return False, f"{label} is required.", 400, None
    if not password:
        return False, "Password is required.", 400, None

    identifier = identifier.strip()

    conn = get_db_connection(db_path)
    try:
        if required_role == "admin":
            # Admin login checks username or email for usability, matching role strictly
            user_row = conn.execute(
                "SELECT * FROM users WHERE LOWER(username) = LOWER(?) OR LOWER(email) = LOWER(?)",
                (identifier, identifier),
            ).fetchone()
        else:
            user_row = conn.execute(
                "SELECT * FROM users WHERE LOWER(username) = LOWER(?) OR LOWER(email) = LOWER(?)",
                (identifier, identifier),
            ).fetchone()

        if not user_row:
            return False, "Invalid username/email or password.", 401, None

        if not verify_password(user_row["password_hash"], password):
            return False, "Invalid username/email or password.", 401, None

        if user_row["role"] != required_role:
            if required_role == "admin":
                return (
                    False,
                    "This account does not have administrator privileges. Please use Teacher Login.",
                    403,
                    None,
                )
            else:
                return (
                    False,
                    "Administrator accounts must sign in through the Admin Login page.",
                    403,
                    None,
                )

        user_dict = {
            "id": user_row["id"],
            "full_name": user_row["full_name"],
            "email": user_row["email"],
            "username": user_row["username"],
            "role": user_row["role"],
        }
        return True, "Login successful.", 200, user_dict

    except sqlite3.Error as exc:
        print(f"[AUTH DB ERROR] authenticate_user: {exc}")
        return False, "A database error occurred during login. Please try again.", 500, None
    finally:
        conn.close()


def create_user_session(user_dict):
    """Clear any old session data and create a fresh session for the logged-in user."""
    session.clear()
    session["user_id"] = user_dict["id"]
    session["full_name"] = user_dict["full_name"]
    session["email"] = user_dict["email"]
    session["username"] = user_dict["username"]
    session["role"] = user_dict["role"]
    session.permanent = False


def clear_user_session():
    """Completely log out the current user."""
    session.clear()


def get_current_user():
    """Return the logged-in user dictionary from the Flask session, or None."""
    user_id = session.get("user_id")
    role = session.get("role")
    if not user_id or not role:
        return None
    return {
        "id": user_id,
        "full_name": session.get("full_name", ""),
        "email": session.get("email", ""),
        "username": session.get("username", ""),
        "role": role,
    }


def login_required_api(view_func):
    """Decorator for API endpoints that require any logged-in user."""
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not get_current_user():
            return jsonify({"error": "Authentication required. Please log in first."}), 401
        return view_func(*args, **kwargs)
    return wrapped


def role_required_api(required_role):
    """Decorator for API endpoints that strictly require a specific role ('teacher' or 'admin')."""
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            user = get_current_user()
            if not user:
                return jsonify({"error": "Authentication required. Please log in first."}), 401
            if user["role"] != required_role:
                return (
                    jsonify({
                        "error": f"Access denied. This action requires {required_role} privileges."
                    }),
                    403,
                )
            return view_func(*args, **kwargs)
        return wrapped
    return decorator


def role_required_page(required_role, login_url):
    """
    Decorator for HTML page routes.
    - Unauthenticated user -> redirected to the appropriate login page.
    - Wrong role -> redirected to their own dashboard with an access_denied message.
    """
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            user = get_current_user()
            if not user:
                return redirect(login_url)
            if user["role"] != required_role:
                if user["role"] == "teacher":
                    return redirect("/dashboard.html?error=access_denied")
                if user["role"] == "admin":
                    return redirect("/admin.html?error=access_denied")
                return redirect(login_url)
            return view_func(*args, **kwargs)
        return wrapped
    return decorator
