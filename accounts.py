"""Local user accounts for the public Carbon Cascade dashboard.

Passwords are stored only as PBKDF2-HMAC-SHA256 hashes. This module has no
Streamlit UI so the logic can be unit-tested independently. Sign-ups are always
viewers; administrator rights are granted explicitly by an existing admin.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
DB_PATH = APP_DIR / "accounts.db"
HASH_PREFIX = "pbkdf2_sha256"
ITERATIONS = 600_000
EMAIL_RE = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$")
ROLES = ("admin", "viewer")
MIN_PASSWORD = 10
MAX_PASSWORD = 128
COMMON_PASSWORDS = frozenset({
    "password", "password1", "password123", "123456789", "1234567890",
    "qwerty123", "letmein123", "welcome123", "admin12345", "iloveyou123",
})
_DUMMY_HASH = ""  # filled at the bottom, after hash_password is defined


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    with closing(connect()) as conn, conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'viewer',
                active INTEGER NOT NULL DEFAULT 1,
                created_at REAL NOT NULL,
                last_login REAL,
                password_changed_at REAL NOT NULL DEFAULT 0
            )
            """
        )
        columns = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
        if "password_changed_at" not in columns:
            conn.execute(
                "ALTER TABLE users ADD COLUMN password_changed_at REAL NOT NULL DEFAULT 0"
            )
    try:
        os.chmod(DB_PATH, 0o600)
    except OSError:
        pass


def hash_password(password: str, *, iterations: int = ITERATIONS) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations
    )
    return (
        f"{HASH_PREFIX}${iterations}$"
        f"{base64.b64encode(salt).decode('ascii')}$"
        f"{base64.b64encode(digest).decode('ascii')}"
    )


def verify_password(stored: str, entered: str) -> bool:
    try:
        algo, iterations, salt, digest = stored.split("$", 3)
        if algo != HASH_PREFIX:
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            str(entered or "").encode("utf-8"),
            base64.b64decode(salt),
            int(iterations),
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError, binascii.Error):
        return False


def normalize_email(value: str) -> str:
    email = str(value or "").strip().lower()
    if len(email) > 254 or not EMAIL_RE.fullmatch(email):
        raise ValueError("Enter a valid email address.")
    return email


def validate_password(value: str, *, confirm: str | None = None) -> str:
    password = str(value or "")
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"Password must be at least {MIN_PASSWORD} characters.")
    if len(password) > MAX_PASSWORD:
        raise ValueError(f"Password must be under {MAX_PASSWORD} characters.")
    if password.strip() != password or not password.strip():
        raise ValueError("Password cannot start or end with a space.")
    if password.lower() in COMMON_PASSWORDS:
        raise ValueError("Choose a less common password.")
    if confirm is not None and password != str(confirm or ""):
        raise ValueError("Passwords do not match.")
    return password


def _setting(name: str) -> str:
    value = os.environ.get(name, "")
    if value:
        return str(value).strip()
    try:
        import streamlit as st
        value = str(st.secrets.get(name, ""))
    except Exception:
        value = ""
    return value.strip()


def _row_to_user(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": int(row["id"]),
        "email": row["email"],
        "role": row["role"] if row["role"] in ROLES else "viewer",
        "active": bool(row["active"]),
        "created_at": float(row["created_at"]),
        "last_login": float(row["last_login"]) if row["last_login"] else None,
        "password_changed_at": float(row["password_changed_at"])
        if "password_changed_at" in row.keys() and row["password_changed_at"]
        else 0.0,
    }


def bootstrap_admin() -> None:
    """Create the first admin once, reusing the existing generated hash/password."""
    init_db()
    with closing(connect()) as conn, conn:
        if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return
        stored = _setting("CARBON_CASCADE_PASSWORD_HASH")
        legacy = _setting("CARBON_CASCADE_PASSWORD")
        if stored and stored.startswith(HASH_PREFIX + "$"):
            password_hash = stored
        elif legacy:
            password_hash = hash_password(legacy)
        else:
            return
        email = _setting("CARBON_CASCADE_ADMIN_EMAIL") or "admin@carbon-cascade.local"
        try:
            email = normalize_email(email)
        except ValueError:
            email = "admin@carbon-cascade.local"
        conn.execute(
            "INSERT INTO users (email, password_hash, role, active, created_at) "
            "VALUES (?, ?, 'admin', 1, ?)",
            (email, password_hash, time.time()),
        )


def create_user(email: str, password: str) -> dict:
    """Public sign-up: new accounts are always viewers."""
    init_db()
    email = normalize_email(email)
    password = validate_password(password)
    with closing(connect()) as conn, conn:
        try:
            cur = conn.execute(
                "INSERT INTO users (email, password_hash, role, active, created_at) "
                "VALUES (?, ?, 'viewer', 1, ?)",
                (email, hash_password(password), time.time()),
            )
        except sqlite3.IntegrityError:
            raise ValueError("An account with that email already exists.") from None
        row = conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _row_to_user(row)


def authenticate(email: str, password: str) -> dict | None:
    init_db()
    try:
        email = normalize_email(email)
    except ValueError:
        # Spend the same work as a real lookup so invalid emails do not leak via timing.
        verify_password(_DUMMY_HASH, str(password or ""))
        return None
    with closing(connect()) as conn, conn:
        row = conn.execute(
            "SELECT * FROM users WHERE email = ?", (email,)
        ).fetchone()
        if row is None or not row["active"]:
            verify_password(_DUMMY_HASH, str(password or ""))
            return None
        if not verify_password(row["password_hash"], str(password or "")):
            return None
        conn.execute(
            "UPDATE users SET last_login = ? WHERE id = ?", (time.time(), row["id"])
        )
        row = conn.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
    return _row_to_user(row)


def get_user(user_id: int | str) -> dict | None:
    init_db()
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return None
    with closing(connect()) as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    return _row_to_user(row)


def list_users() -> list[dict]:
    init_db()
    with closing(connect()) as conn:
        rows = conn.execute("SELECT * FROM users ORDER BY id").fetchall()
    return [_row_to_user(r) for r in rows if r]


def set_role(user_id: int | str, role: str) -> bool:
    if role not in ROLES:
        return False
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return False
    with closing(connect()) as conn, conn:
        cur = conn.execute("UPDATE users SET role = ? WHERE id = ?", (role, uid))
    return cur.rowcount > 0


def set_active(user_id: int | str, active: bool) -> bool:
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return False
    with closing(connect()) as conn, conn:
        cur = conn.execute(
            "UPDATE users SET active = ? WHERE id = ?", (1 if active else 0, uid)
        )
    return cur.rowcount > 0


def change_password(user_id: int | str, current: str, new_password: str) -> bool:
    """Let a signed-in user replace their own password without an email flow."""
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return False
    new_password = validate_password(new_password)
    with closing(connect()) as conn, conn:
        row = conn.execute(
            "SELECT password_hash FROM users WHERE id = ?", (uid,)
        ).fetchone()
        if row is None or not verify_password(row["password_hash"], str(current or "")):
            return False
        conn.execute(
            "UPDATE users SET password_hash = ?, password_changed_at = ? WHERE id = ?",
            (hash_password(new_password), time.time(), uid),
        )
    return True


_DUMMY_HASH = hash_password(os.urandom(24).hex())
