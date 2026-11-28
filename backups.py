"""Automatic local backups for the app's user data.

Only application data is copied: the analytics SQLite database, the account
SQLite database, and encrypted contact/UTM logs. Secrets such as `.env` and the
admin password file are deliberately excluded. Backups are written to a
restricted local directory and pruned to a bounded count.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
DB_FILES = ("carbon_cascade.db", "accounts.db")
TEXT_FILES = ("contact_messages.jsonl", "utm_log.jsonl")
PROTECTED_FILES = DB_FILES + TEXT_FILES


def _env_int(name: str, default: int, low: int, high: int) -> int:
    try:
        return min(max(int(os.environ.get(name, default)), low), high)
    except (TypeError, ValueError):
        return default


def backup_dir(source_dir: Path = APP_DIR) -> Path:
    raw = os.environ.get("CARBON_CASCADE_BACKUP_DIR", "").strip()
    path = Path(raw).expanduser() if raw else Path(source_dir) / "backups"
    return path.resolve()


def _harden(path: Path) -> None:
    try:
        os.chmod(path, 0o700 if path.is_dir() else 0o600)
    except OSError:
        pass


def _copy_sqlite(src: Path, dst: Path) -> None:
    """Use SQLite's online backup API so live databases copy consistently."""
    # closing() matters on Windows: an open connection prevents old copies being pruned.
    with closing(sqlite3.connect(src)) as source, closing(sqlite3.connect(dst)) as target:
        source.backup(target)
        target.commit()


def _prune(dest: Path, keep: int) -> None:
    for name in PROTECTED_FILES:
        copies = sorted(
            dest.glob(f"{name}.*.bak"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old in copies[keep:]:
            try:
                old.unlink()
            except OSError:
                pass


def make_backup(source_dir: Path = APP_DIR, destination: Path | None = None) -> dict:
    dest = Path(destination).resolve() if destination else backup_dir(source_dir)
    dest.mkdir(parents=True, exist_ok=True)
    _harden(dest)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    written: list[str] = []
    for name in PROTECTED_FILES:
        src = Path(source_dir) / name
        if not src.exists():
            continue
        out = dest / f"{name}.{stamp}.bak"
        try:
            if name.endswith(".db"):
                _copy_sqlite(src, out)
            else:
                shutil.copy2(src, out)
            _harden(out)
            written.append(out.name)
        except (OSError, sqlite3.Error):
            continue

    keep = _env_int("CARBON_CASCADE_BACKUP_KEEP", 7, 1, 60)
    _prune(dest, keep)
    state = dest / ".last_backup"
    try:
        state.write_text(str(time.time()), encoding="ascii")
        _harden(state)
    except OSError:
        pass
    return {"dir": str(dest), "files": written, "kept": keep}


def maybe_backup(source_dir: Path = APP_DIR) -> dict:
    """Run at most once per configured interval; safe on repeated Streamlit runs."""
    dest = backup_dir(source_dir)
    interval = _env_int("CARBON_CASCADE_BACKUP_INTERVAL_HOURS", 24, 1, 720) * 3600
    try:
        dest.mkdir(parents=True, exist_ok=True)
        _harden(dest)
    except OSError:
        return {"skipped": "unavailable"}

    state = dest / ".last_backup"
    try:
        if state.exists() and time.time() - state.stat().st_mtime < interval:
            return {"skipped": "recent"}
    except OSError:
        return {"skipped": "unavailable"}

    lock = dest / ".backup.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        try:
            if time.time() - lock.stat().st_mtime > 3600:
                lock.unlink()
                fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            else:
                return {"skipped": "locked"}
        except OSError:
            return {"skipped": "locked"}

    try:
        if state.exists() and time.time() - state.stat().st_mtime < interval:
            return {"skipped": "recent"}
        return make_backup(source_dir, dest)
    finally:
        try:
            os.close(fd)
            lock.unlink()
        except OSError:
            pass
