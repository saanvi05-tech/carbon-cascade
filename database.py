
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

DB_NAME = str(Path(__file__).resolve().with_name("carbon_cascade.db"))
MAX_PROMPT_CHARS = 8_000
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
                    routing_reason TEXT,
                    request_status TEXT,
                    error_message TEXT
                )
            """)

            # Upgrade an existing database without deleting old records.
            existing_columns = [
                row[1] for row in conn.execute("PRAGMA table_info(routing_logs)")
            ]
            for column in ("request_status", "error_message", "measurement_method"):
                if column not in existing_columns:
                    conn.execute(
                        f"ALTER TABLE routing_logs ADD COLUMN {column} TEXT"
                    )


def _clip(value, limit):
    if value is None:
        return None
    return str(value)[:limit]


def save_result(result):
    create_table()

    with closing(get_connection()) as conn:
        with conn:
            conn.execute("""
                INSERT INTO routing_logs (
                    timestamp, prompt, complexity, selected_model,
                    provider, latency_ms, energy_wh, co2e_g,
                    measurement_method, escalated, quality_check,
                    routing_reason, request_status, error_message
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                datetime.now().isoformat(timespec="seconds"),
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
                result.get("routing_reason"),
                result.get("request_status", "completed"),
                _clip(result.get("error_message"), MAX_ERROR_CHARS),
            ))


if __name__ == "__main__":
    create_table()
    print("Carbon Cascade database ready!")
