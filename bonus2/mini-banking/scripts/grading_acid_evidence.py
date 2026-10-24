"""Print concrete ACID evidence using ONLY disposable SQLite databases.

This is NOT a production-server kill. It performs 24 actual concurrent
withdrawals against a fresh isolated account and injects a mid-transaction
exception to prove both the balance and ledger insert roll back together.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import sqlite3
import sys
import tempfile

from server.banking_service import process_banking_request
from server.database import database_connection, immediate_transaction, initialize_database
from server.protocol import BankRequest
from server.settings import ServerSettings
from server.transaction_audit import audit_seeded_bank


def run() -> bool:
    with tempfile.TemporaryDirectory(prefix="mini-banking-grading-proof-") as directory:
        root = Path(directory)
        settings = ServerSettings(
            host="127.0.0.1", port=0, max_clients=5, db_path=root / "bank.db",
            log_path=root / "audit.jsonl", socket_timeout_seconds=5,
            db_busy_timeout_ms=10000, max_request_bytes=4096,
        )
        initialize_database(settings)
        def read() -> int:
            with database_connection(settings) as conn:
                return conn.execute("SELECT balance_units FROM accounts WHERE account_id='A1001'").fetchone()[0]
        def count() -> int:
            with database_connection(settings) as conn:
                return conn.execute("SELECT count(*) FROM operations").fetchone()[0]
        before = read()
        with ThreadPoolExecutor(max_workers=8) as pool:
            answers = list(pool.map(lambda n: process_banking_request(
                BankRequest(f"grading-take-{n:02d}", "withdraw", "A1001", 125), settings), range(24)))
        ok = sum(item.get("status") == "success" for item in answers)
        refused = sum(item.get("error", {}).get("code") == "INSUFFICIENT_FUNDS" for item in answers)
        after, recorded = read(), count()
        if (before, ok, refused, after, recorded) != (1000, 8, 16, 0, 24):
            print(f"FAIL [24 concurrent withdrawals]: before={before}, success={ok}, rejected={refused}, final={after}, ledger={recorded}")
            return False
        print(f"PASS [24 simultaneous withdrawals]: before={before}; 24 requests/8 workers; success={ok}; insufficient_funds={refused}; final={after}; ledger={recorded}; no negative balance")
        if not audit_seeded_bank(settings).passed:
            print("FAIL [consistency]: ledger audit failed")
            return False
        print("PASS [consistency + isolation]: balance nonnegative; all 24 outcomes in ledger; no lost updates")

    with tempfile.TemporaryDirectory(prefix="mini-banking-grading-rollback-") as directory:
        root = Path(directory)
        settings = replace(settings, db_path=root / "bank.db", log_path=root / "audit.jsonl")
        initialize_database(settings)
        before = read_balance(settings)
        try:
            with database_connection(settings) as conn:
                with immediate_transaction(conn):
                    conn.execute("UPDATE accounts SET balance_units=1111 WHERE account_id='A1001'")
                    conn.execute("INSERT INTO operations VALUES (?,?,?,?,?,?,?,?,?)", (
                        "grading-failed", "A1001", "deposit", 111, "success", 1000, 1111, None, "time"))
                    raise RuntimeError("intentionally injected failure BEFORE COMMIT")
        except RuntimeError as exc:
            if "injected" not in str(exc):
                raise
        after = read_balance(settings)
        with database_connection(settings) as conn:
            records = conn.execute("SELECT count(*) FROM operations").fetchone()[0]
        if (before, after, records) != (1000, 1000, 0) or not audit_seeded_bank(settings).passed:
            print(f"FAIL [atomic rollback]: before={before}; after={after}; uncommitted_ledger={records}")
            return False
        print(f"PASS [failure halfway / atomic rollback]: before={before}; attempted=1111; raised BEFORE COMMIT; after={after}; ledger_rows={records}")
    print("PASS: Both demonstrations used disposable SQLite; original bank.db and presentation_demo_bank.db untouched")
    return True


def read_balance(settings: ServerSettings) -> int:
    with database_connection(settings) as conn:
        return conn.execute("SELECT balance_units FROM accounts WHERE account_id='A1001'").fetchone()[0]


def main() -> int:
    try:
        return 0 if run() else 1
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        print(f"FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
