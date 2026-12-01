"""Small, testable security helpers shared by the dashboard."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pandas as pd

APP_ROOT = Path(__file__).resolve().parent
DB_SUFFIXES = {".db", ".sqlite", ".sqlite3"}
CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def allowed_db_roots(app_root: Path) -> list[Path]:
    """Folders a user-supplied database path may live in."""
    roots = [app_root]
    raw = os.environ.get("CARBON_CASCADE_DB_DIR", "")
    # os.pathsep is ';' on Windows, where ':' is part of a drive letter.
    # Splitting on both characters silently broke absolute Windows paths.
    for part in raw.split(os.pathsep):
        part = part.strip()
        if not part:
            continue
        try:
            roots.append(Path(part).expanduser().resolve())
        except (OSError, ValueError, RuntimeError):
            continue
    return roots


def is_within(path: Path, root: Path) -> bool:
    try:
        return os.path.commonpath(
            [os.path.normcase(str(path)), os.path.normcase(str(root))]
        ) == os.path.normcase(str(root))
    except ValueError:
        return False


def safe_db_path(path: str, app_root: Path, *, allow_env: bool = False) -> str:
    """Resolve a user-supplied database path and keep it inside allowed roots."""
    if not path:
        return ""
    try:
        candidate = Path(str(path)).expanduser()
        if not candidate.is_absolute():
            candidate = app_root / candidate
        resolved = candidate.resolve()
    except (OSError, ValueError, RuntimeError):
        return ""
    if resolved.suffix.lower() not in DB_SUFFIXES or not resolved.is_file():
        return ""
    if allow_env:
        env = os.environ.get("CARBON_CASCADE_DB", "")
        if env:
            try:
                if resolved == Path(env).expanduser().resolve():
                    return str(resolved)
            except (OSError, ValueError, RuntimeError):
                pass
    for root in allowed_db_roots(app_root):
        if is_within(resolved, root):
            return str(resolved)
    return ""


def harden_path(path: Path) -> bool:
    """Best-effort owner-only permissions for a file or directory."""
    mode = stat.S_IRWXU if path.is_dir() else stat.S_IRUSR | stat.S_IWUSR
    try:
        os.chmod(path, mode)
        return True
    except OSError:
        return False


def csv_safe(df: pd.DataFrame) -> pd.DataFrame:
    """Neutralise spreadsheet formulas in exported text cells (CSV injection)."""
    def cell(value):
        if isinstance(value, str) and value[:1] in CSV_FORMULA_PREFIXES:
            return "'" + value
        return value
    return df.map(cell)
