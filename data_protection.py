"""Encryption and file-permission helpers for user-submitted data.

Contact submissions and campaign tags are written as encrypted JSONL lines.
The key is derived from CARBON_CASCADE_SECRET, so no plaintext PII is left on
disk. If no secret is configured, writes fail closed instead of falling back
to plaintext.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from pathlib import Path

from config import get_setting
from security_utils import harden_path

APP_DIR = Path(__file__).resolve().parent
PREFIX = "enc:v1:"
PROTECTED_FILES = (
    ".env", ".admin-password.txt", "accounts.db", "carbon_cascade.db",
    "contact_messages.jsonl", "utm_log.jsonl", "prompt_cache.db",
)


def secret() -> str:
    """Return the key material used for all user-data encryption."""
    return _secret()


def _secret() -> str:
    # The legacy password-hash fallback is intentionally env-only; changing that
    # would alter the decryption key for rows already written.
    return get_setting("CARBON_CASCADE_SECRET") or get_setting(
        "CARBON_CASCADE_PASSWORD_HASH", use_secrets=False
    )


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


def decrypt_row(value: str) -> dict:
    """Reverse encrypt_row. Corrupt or unencrypted values raise, never guess."""
    cipher = _cipher()
    if cipher is None:
        raise RuntimeError("No encryption secret is configured")
    text = str(value or "")
    if not text.startswith(PREFIX):
        raise ValueError("Stored value is not an encrypted row")
    payload = cipher.decrypt(text[len(PREFIX):].encode("ascii"))
    row = json.loads(payload.decode("utf-8"))
    if not isinstance(row, dict):
        raise ValueError("Stored value is not a JSON object")
    return row


def prompt_fingerprint(prompt: str) -> str:
    """Keyed prompt digest for receipts; never exposes the question or the key.

    Returns N/A when no encryption secret is configured, because an unkeyed hash
    of a short prompt is easy to guess with a dictionary attack.
    """
    secret = _secret()
    if not secret:
        return "N/A"
    key = hashlib.sha256(f"cc-run-receipt-v1|{secret}".encode("utf-8")).digest()
    text = str(prompt or "").strip().encode("utf-8")
    return hmac.new(key, text, hashlib.sha256).hexdigest()


def harden_app_files() -> int:
    count = 0
    for name in PROTECTED_FILES:
        path = APP_DIR / name
        if path.exists() and harden_path(path):
            count += 1
    return count


def append_protected(path: Path, row: dict) -> bool:
    if _cipher() is None:
        return False
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(encrypt_row(row) + "\n")
        harden_path(path)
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
            harden_path(tmp)
            os.replace(tmp, path)
        except OSError:
            return False
    harden_path(path)
    return changed
