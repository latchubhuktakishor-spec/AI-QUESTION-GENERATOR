"""
app.py
Root Flask entrypoint wrapper for tools/platforms (e.g., Flask CLI or hosting
runners) that expect `app` at the project root.
All backend implementation remains organized inside `backend/app.py`.
"""

import importlib.util
import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.join(BASE_DIR, "backend")

if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

# Load backend/app.py explicitly to avoid circular imports with this root app.py
_backend_app_path = os.path.join(BACKEND_DIR, "app.py")
_spec = importlib.util.spec_from_file_location("backend_app", _backend_app_path)
_backend_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_backend_module)

app = _backend_module.app


if __name__ == "__main__":
    print("=" * 65)
    print("  AI-BASED QUESTION PAPER GENERATOR (Flask + SQLite)")
    print("=" * 65)
    print("  Open in your browser: http://127.0.0.1:5000")
    print(f"  Admin Authorization Code (for adding extra admins): {_backend_module.get_admin_setup_code()}")
    print("  (First admin account can be registered directly without a code.)")
    print("=" * 65)
    app.run(host="127.0.0.1", port=5000, debug=True)
