import sqlite3
import time
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "bank.db"
DB = DB_PATH.as_uri() + "?mode=ro"

conn = sqlite3.connect(DB, uri=True, timeout=5)
conn.execute("PRAGMA query_only=ON")

last_id, old_count = conn.execute(
    "SELECT COALESCE(MAX(rowid), 0), COUNT(*) FROM operations"
).fetchone()

print("=== LIVE BANKING TRANSACTION MONITOR ===", flush=True)
print(f"Historical operations: {old_count}")
print("Watching newly committed transactions...", flush=True)

new_count = 0
success_count = 0
failed_count = 0

try:
    while True:
        rows = conn.execute("""
            SELECT rowid, created_at, request_id, account_id,
                   action, amount_units, status,
                   balance_before, balance_after, error_code
            FROM operations
            WHERE rowid > ?
            ORDER BY rowid
        """, (last_id,)).fetchall()

        for row in rows:
            (rid, ts, req, account, action, amount,
             status, before, after, error) = row

            last_id = rid
            new_count += 1
            if status == "success":
                success_count += 1
            else:
                failed_count += 1

            if status == "success":
                sign = "+" if action == "deposit" else "-"
                print(
                    f"[{ts}] {action.upper()} | {account} | "
                    f"APPLIED {sign}{amount} | "
                    f"balance: {before} -> {after} | "
                    f"SUCCESS | ID: {req}",
                    flush=True
                )
            else:
                print(
                    f"[{ts}] {action.upper()} | {account} | "
                    f"REQUESTED {amount} | "
                    f"REJECTED ({error or status}) | "
                    f"NO BALANCE CHANGE BY THIS REQUEST | "
                    f"balance_before={before} | ID: {req}",
                    flush=True
                )

            if new_count % 25 == 0:
                print(
                    f"--- LIVE TOTAL: {new_count} | "
                    f"SUCCESS: {success_count} | "
                    f"FAILED: {failed_count} ---",
                    flush=True
                )

        time.sleep(0.5)

except KeyboardInterrupt:
    print("Monitor stopped. Banking server unchanged.")
finally:
    conn.close()
