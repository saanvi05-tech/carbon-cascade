
import sqlite3
from datetime import datetime

DB_NAME = "carbon_cascade.db"


def get_connection():
    return sqlite3.connect(DB_NAME)


def create_table():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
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
    cursor.execute("PRAGMA table_info(routing_logs)")
    existing_columns = [row[1] for row in cursor.fetchall()]

    if "request_status" not in existing_columns:
        cursor.execute("""
            ALTER TABLE routing_logs
            ADD COLUMN request_status TEXT
        """)

    if "error_message" not in existing_columns:
        cursor.execute("""
            ALTER TABLE routing_logs
            ADD COLUMN error_message TEXT
        """)
    if "measurement_method" not in existing_columns:
        cursor.execute("""
        ALTER TABLE routing_logs
        ADD COLUMN measurement_method TEXT
    """)    
    

    conn.commit()
    conn.close()



def save_result(result):
    create_table()

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        INSERT INTO routing_logs (
            timestamp, prompt, complexity, selected_model,
            provider, latency_ms, energy_wh, co2e_g,
            measurement_method, escalated, quality_check,
            routing_reason, request_status, error_message
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        datetime.now().isoformat(timespec="seconds"),
        result.get("prompt"),
        result.get("complexity"),
        result.get("model"),
        result.get("provider"),
        result.get("latency_ms"),
        result.get("energy_wh"),
        result.get("co2e_g"),
        result.get("measurement_method"),
        int(result.get("escalated", False)),
        result.get("quality_check"),
        result.get("routing_reason"),
        result.get("request_status", "completed"),
        result.get("error_message")
    ))

    conn.commit()
    conn.close()



if __name__ == "__main__":
    create_table()
    print("Carbon Cascade database ready!")
