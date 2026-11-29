
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from config import MAX_PROMPT_CHARS

DB_NAME = str(Path(__file__).resolve().with_name("carbon_cascade.db"))
MAX_ERROR_CHARS = 2_000


def get_connection():
    return sqlite3.connect(DB_NAME, timeout=10)


def create_table():
    with closing(get_connection()) as conn:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS routing_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT,
                    prompt TEXT,
                    complexity TEXT,
                    selected_model TEXT,
                    provider TEXT,
                    latency_ms REAL,
                    energy_wh REAL,
                    co2e_g REAL,
                    measurement_method TEXT,
                    escalated INTEGER,
                    quality_check TEXT,
                    quality_reason TEXT,
                    routing_reason TEXT,
                    request_status TEXT,
                    error_message TEXT,
                    grid_intensity REAL
                )
            """)

            # Upgrade an existing database without deleting old records.
            existing_columns = [
                row[1] for row in conn.execute("PRAGMA table_info(routing_logs)")
            ]
            for column in ("request_status", "error_message", "measurement_method",
                           "grid_intensity", "quality_reason"):
                if column not in existing_columns:
                    conn.execute(
                        f"ALTER TABLE routing_logs ADD COLUMN {column} TEXT"
                    )


def _clip(value, limit):
    if value is None:
        return None
    return str(value)[:limit]


def save_result(result):
    """Insert one result and return its row id, for verifiable run receipts."""
    create_table()

    with closing(get_connection()) as conn:
        with conn:
            cursor = conn.execute("""
                INSERT INTO routing_logs (
                    timestamp, prompt, complexity, selected_model,
                    provider, latency_ms, energy_wh, co2e_g,
                    measurement_method, escalated, quality_check, quality_reason,
                    routing_reason, request_status, error_message, grid_intensity
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                result.get("timestamp") or datetime.now().isoformat(timespec="seconds"),
                _clip(result.get("prompt"), MAX_PROMPT_CHARS),
                result.get("complexity"),
                result.get("model"),
                result.get("provider"),
                result.get("latency_ms"),
                result.get("energy_wh"),
                result.get("co2e_g"),
                result.get("measurement_method"),
                1 if result.get("escalated") else 0,
                result.get("quality_check"),
                _clip(result.get("quality_reason"), 500),
                result.get("routing_reason"),
                result.get("request_status", "completed"),
                _clip(result.get("error_message"), MAX_ERROR_CHARS),
                result.get("grid_intensity"),
            ))
            return int(cursor.lastrowid or 0)


# --------------------------------------------------------------------------- #
# Cost guardrails
# --------------------------------------------------------------------------- #

def _usage_table() -> None:
    with closing(get_connection()) as conn:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS gemini_daily_usage (
                    day TEXT PRIMARY KEY,
                    runs INTEGER NOT NULL DEFAULT 0
                )
            """)


def gemini_runs_today() -> int:
    """Count Gemini runs reserved today. Raises on storage errors so callers fail closed."""
    _usage_table()
    day = datetime.now().strftime("%Y-%m-%d")
    with closing(get_connection()) as conn:
        row = conn.execute(
            "SELECT runs FROM gemini_daily_usage WHERE day = ?", (day,)
        ).fetchone()
    return int(row[0]) if row else 0


def reserve_gemini_run() -> int:
    """Reserve one cloud run before calling Gemini. Returns today's new total."""
    _usage_table()
    day = datetime.now().strftime("%Y-%m-%d")
    with closing(get_connection()) as conn:
        with conn:
            conn.execute("""
                INSERT INTO gemini_daily_usage (day, runs) VALUES (?, 1)
                ON CONFLICT(day) DO UPDATE SET runs = runs + 1
            """, (day,))
            row = conn.execute(
                "SELECT runs FROM gemini_daily_usage WHERE day = ?", (day,)
            ).fetchone()
    return int(row[0]) if row else 0


# Initialize the database when this module is imported.
create_table()

if __name__ == "__main__":
    print("Carbon Cascade database ready!")
