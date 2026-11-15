
import sqlite3

conn = sqlite3.connect("carbon_cascade.db")
cursor = conn.cursor()

cursor.execute("""
    SELECT
        id,
        prompt,
        selected_model,
        provider,
        complexity,
        latency_ms,
        escalated,
        request_status,
        error_message
    FROM routing_logs
    ORDER BY id DESC
""")

rows = cursor.fetchall()

print("\n========== CARBON CASCADE LOGS ==========")

for row in rows:
    print("\nID:", row[0])
    print("Prompt:", row[1])
    print("Model:", row[2])
    print("Provider:", row[3])
    print("Complexity:", row[4])
    print("Latency:", row[5], "ms")
    print("Escalated:", row[6])
    print("Status:", row[7])
    print("Error:", row[8])

print("\n=========================================")

conn.close()
