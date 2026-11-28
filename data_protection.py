"""Encryption and file-permission helpers for user-submitted data.

Contact submissions and campaign tags are written as encrypted JSONL lines.
The key is derived from CARBON_CASCADE_SECRET, so no plaintext PII is left on
disk. If no secret is configured, writes fail closed instead of falling back
to plaintext.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import stat
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
PREFIX = "enc:v1:"
PROTECTED_FILES = (
    ".env", ".admin-password.txt", "accounts.db", "carbon_cascade.db",
    "contact_messages.jsonl", "utm_log.jsonl",
)


def _secret() -> str:
    value = os.environ.get("CARBON_CASCADE_SECRET", "")
    if not value:
        try:
            import streamlit as st
            value = str(st.secrets.get("CARBON_CASCADE_SECRET", ""))
        except Exception:
            value = ""
    if not value:
        value = os.environ.get("CARBON_CASCADE_PASSWORD_HASH", "")
    return str(value or "").strip()


def _cipher():
    secret = _secret()
    if not secret:
        return None
    from cryptography.fernet import Fernet

    digest = hashlib.sha256(f"cc-userdata-v1|{secret}".encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_row(row: dict) -> str:
    cipher = _cipher()
    if cipher is None:
        raise RuntimeError("No encryption secret is configured")
    payload = json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return PREFIX + cipher.encrypt(payload).decode("ascii")


def harden_file(path: Path) -> bool:
    """Best-effort owner-only permissions (POSIX enforces, Windows is advisory)."""
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
        return True
    except OSError:
        return False


def harden_app_files() -> int:
    count = 0
    for name in PROTECTED_FILES:
        path = APP_DIR / name
        if path.exists() and harden_file(path):
            count += 1
    return count


def append_protected(path: Path, row: dict) -> bool:
    if _cipher() is None:
        return False
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(encrypt_row(row) + "\n")
        harden_file(path)
        return True
    except (OSError, ValueError, RuntimeError):
        return False


def migrate_plaintext(path: Path) -> bool:
    """Encrypt any legacy plaintext JSONL rows. Safe to call repeatedly."""
    if not path.exists() or _cipher() is None:
        return False
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    out, changed = [], False
    for line in lines:
        value = line.strip()
        if not value:
            continue
        if value.startswith(PREFIX):
            out.append(value)
            continue
        try:
            out.append(encrypt_row(json.loads(value)))
            changed = True
        except (ValueError, TypeError, RuntimeError):
            out.append(value)  # never discard unrecognised data
    if changed:
        try:
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
            harden_file(tmp)
            os.replace(tmp, path)
        except OSError:
            return False
    harden_file(path)
    return changed
