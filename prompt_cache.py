"""Mode-aware exact-prompt response cache.

Only keyed hashes of the prompt and selected mode are stored. The cached answer
is encrypted with the same key material as contact submissions, so neither the
question nor the answer is left in plaintext on disk. If no secret is
configured, the cache is silently disabled rather than writing unprotected
data. Mode is part of the key so a Gemini run can never be answered from a
cached local result (or the other way round).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import data_protection
from security_utils import harden_path

DB_NAME = str(Path(__file__).resolve().with_name("prompt_cache.db"))
TABLE = "response_cache_v2"
MAX_ANSWER_CHARS = 20_000
NON_CACHEABLE_PROVIDERS = {"local demo", "unavailable", "prompt cache"}


def enabled() -> bool:
    return bool(data_protection.secret())


def _key() -> bytes:
    return hashlib.sha256(f"cc-prompt-cache-v2|{data_protection.secret()}".encode("utf-8")).digest()


def _prompt_hash(prompt: str) -> str:
    text = str(prompt or "").strip()
    return hmac.new(_key(), text.encode("utf-8"), hashlib.sha256).hexdigest()


def _entry_hash(prompt: str, mode: str) -> str:
    text = f"{str(mode or '').strip().lower()}\n{str(prompt or '').strip()}"
    return hmac.new(_key(), text.encode("utf-8"), hashlib.sha256).hexdigest()


def create_table() -> bool:
    if not enabled():
        return False
    try:
        with closing(sqlite3.connect(DB_NAME, timeout=5)) as conn, conn:
            conn.execute("DROP TABLE IF EXISTS response_cache")
            conn.execute(f"""
                CREATE TABLE IF NOT EXISTS {TABLE} (
                    entry_hash TEXT PRIMARY KEY,
                    prompt_hash TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    hits INTEGER NOT NULL DEFAULT 0
                )
            """)
        harden_path(Path(DB_NAME))
        return True
    except (OSError, sqlite3.Error):
        logging.warning("Prompt cache table could not be created")
        return False


def get(prompt: str, mode: str = "") -> dict | None:
    """Return a cached result for the same prompt and mode, or None."""
    if not enabled() or not str(prompt or "").strip():
        return None
    digest = _entry_hash(prompt, mode)
    try:
        with closing(sqlite3.connect(DB_NAME, timeout=5)) as conn:
            row = conn.execute(
                f"SELECT payload FROM {TABLE} WHERE entry_hash = ?", (digest,)
            ).fetchone()
        if not row:
            return None
        payload = data_protection.decrypt_row(row[0])
        with closing(sqlite3.connect(DB_NAME, timeout=5)) as conn, conn:
            conn.execute(
                f"UPDATE {TABLE} SET hits = hits + 1 WHERE entry_hash = ?", (digest,)
            )
        return payload
    except Exception:
        logging.warning("Prompt cache lookup failed; running the prompt normally")
        return None


def put(prompt: str, result: dict, mode: str = "") -> bool:
    """Cache a real inference answer. Demo, fallback and cache rows are skipped."""
    if not enabled() or not create_table():
        return False
    answer = str(result.get("answer") or "")
    provider = str(result.get("provider") or "").strip().lower()
    status = str(result.get("request_status") or "").lower()
    if not answer.strip() or provider in NON_CACHEABLE_PROVIDERS or "fallback" in status:
        return False

    payload = {
        "answer": answer[:MAX_ANSWER_CHARS],
        "mode": mode,
        "model": result.get("model"),
        "provider": result.get("provider"),
        "complexity": result.get("complexity"),
        "quality_check": result.get("quality_check"),
        "grid_intensity": result.get("grid_intensity"),
    }
    try:
        encrypted = data_protection.encrypt_row(payload)
        with closing(sqlite3.connect(DB_NAME, timeout=5)) as conn, conn:
            conn.execute(f"""
                INSERT INTO {TABLE} (entry_hash, prompt_hash, payload, created_at, hits)
                VALUES (?, ?, ?, ?, 0)
                ON CONFLICT(entry_hash) DO UPDATE SET
                    payload = excluded.payload,
                    created_at = excluded.created_at
            """, (_entry_hash(prompt, mode), _prompt_hash(prompt), encrypted, time.time()))
        return True
    except Exception:
        logging.warning("Prompt cache write failed")
        return False


def delete(prompt: str, mode: str | None = None) -> int:
    """Remove one mode entry, or every mode for a prompt when mode is None."""
    if not enabled() or not create_table():
        return 0
    column, digest = ("entry_hash", _entry_hash(prompt, mode)) if mode is not None else (
        "prompt_hash", _prompt_hash(prompt)
    )
    try:
        with closing(sqlite3.connect(DB_NAME, timeout=5)) as conn, conn:
            cursor = conn.execute(f"DELETE FROM {TABLE} WHERE {column} = ?", (digest,))
        return int(cursor.rowcount)
    except sqlite3.Error:
        logging.warning("Prompt cache delete failed")
        return 0


def clear() -> int:
    """Remove all cached answers. Returns the number removed."""
    if not enabled() or not create_table():
        return 0
    try:
        with closing(sqlite3.connect(DB_NAME, timeout=5)) as conn, conn:
            count = conn.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0]
            conn.execute(f"DELETE FROM {TABLE}")
        return int(count)
    except sqlite3.Error:
        logging.warning("Prompt cache clear failed")
        return 0


def stats() -> dict:
    """Counts only; never returns prompts, hashes or answers."""
    info = {"enabled": enabled(), "entries": 0, "hits": 0}
    if not enabled():
        return info
    try:
        with closing(sqlite3.connect(DB_NAME, timeout=5)) as conn:
            row = conn.execute(
                f"SELECT COUNT(*), COALESCE(SUM(hits), 0) FROM {TABLE}"
            ).fetchone()
        info["entries"], info["hits"] = int(row[0]), int(row[1])
    except sqlite3.Error:
        logging.warning("Prompt cache stats failed")
    return info
