"""Step 6: actual SQLite banking outcomes, idempotency and basic concurrency."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from server.banking_service import process_banking_request
from server.database import database_connection, initialize_database
from server.protocol import BankRequest
from server.settings import ServerSettings


class BankingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.settings = ServerSettings(
            host="127.0.0.1", port=0, max_clients=5,
            db_path=root / "bank.db", log_path=root / "server.jsonl",
            socket_timeout_seconds=2, db_busy_timeout_ms=5000, max_request_bytes=512,
        )
        initialize_database(self.settings)

    def op(self, name, action="balance", account="A1001", amount=None):
        return process_banking_request(BankRequest(name, action, account, amount), self.settings)

    def balance(self, account="A1001"):
        answer = self.op("check-balance", account=account)
        self.assertEqual(answer["status"], "success")
        return answer["balance"]

    def operations(self):
        with database_connection(self.settings) as conn:
            return conn.execute("SELECT * FROM operations ORDER BY request_id").fetchall()

    def test_initial_balances(self):
        self.assertEqual(self.balance(), 1000)
        self.assertEqual(self.balance("A1002"), 500)
        self.assertEqual(self.balance("A1003"), 0)
        self.assertEqual(len(self.operations()), 0)

    def test_deposit_and_withdraw_and_history(self):
        dep = self.op("d1", "deposit", amount=150)
        self.assertEqual((dep["status"], dep["balance_before"], dep["balance"]), ("success", 1000, 1150))
        wd = self.op("w1", "withdraw", amount=30)
        self.assertEqual((wd["status"], wd["balance_before"], wd["balance"]), ("success", 1150, 1120))
        self.assertEqual(self.balance(), 1120)
        self.assertEqual(len(self.operations()), 2)

    def test_exact_balance_withdrawal_is_allowed(self):
        answer = self.op("all", "withdraw", amount=1000)
        self.assertEqual(answer["balance"], 0)
        self.assertEqual(self.balance(), 0)

    def test_insufficient_funds_preserves_balance_and_records_error(self):
        response = self.op("poor", "withdraw", amount=1001)
        self.assertEqual(response["error"]["code"], "INSUFFICIENT_FUNDS")
        self.assertEqual(self.balance(), 1000)
        row = self.operations()[0]
        self.assertEqual((row["status"], row["error_code"]), ("error", "INSUFFICIENT_FUNDS"))

    def test_unknown_account_rejected_and_recorded(self):
        answer = self.op("not-here", "deposit", "A9999", 20)
        self.assertEqual(answer["error"]["code"], "ACCOUNT_NOT_FOUND")
        self.assertEqual(self.op("read-missing", account="A9999")["error"]["code"], "ACCOUNT_NOT_FOUND")
        self.assertEqual(len(self.operations()), 1)

    def test_idempotent_replay_and_conflicting_request_id(self):
        first = self.op("once", "deposit", amount=50)
        replay = self.op("once", "deposit", amount=50)
        self.assertEqual(first["balance"], 1050)
        self.assertEqual(replay["balance"], 1050)
        self.assertTrue(replay["replayed"])
        self.assertEqual(self.op("once", "withdraw", amount=10)["error"]["code"], "REQUEST_ID_CONFLICT")
        self.assertEqual(self.op("once", "deposit", amount=51)["error"]["code"], "REQUEST_ID_CONFLICT")
        self.assertEqual(self.balance(), 1050)
        self.assertEqual(len(self.operations()), 1)

    def test_repeated_failed_withdraw_remains_failure(self):
        first = self.op("too-much", "withdraw", amount=1001)
        self.assertEqual(first["error"]["code"], "INSUFFICIENT_FUNDS")
        self.op("help", "deposit", amount=500)
        second = self.op("too-much", "withdraw", amount=1001)
        self.assertEqual(second["error"]["code"], "INSUFFICIENT_FUNDS")
        self.assertEqual(self.balance(), 1500)
        self.assertEqual(len(self.operations()), 2)

    def test_overflow_does_not_mutate(self):
        with database_connection(self.settings) as conn:
            conn.execute("UPDATE accounts SET balance_units=? WHERE account_id=?", (2**63-2, "A1001"))
        response = self.op("overflow", "deposit", amount=2)
        self.assertEqual(response["error"]["code"], "BALANCE_OVERFLOW")
        self.assertEqual(self.balance(), 2**63-2)
        self.assertEqual(len(self.operations()), 1)

    def test_reopen_sees_committed_balance(self):
        self.op("persist", "deposit", amount=80)
        self.assertEqual(self.balance(), 1080)
        with database_connection(self.settings) as fresh:
            actual = fresh.execute("SELECT balance_units FROM accounts WHERE account_id='A1001'").fetchone()[0]
            self.assertEqual(actual, 1080)

    def test_exception_while_recording_rolls_back_balance(self):
        from server import banking_service
        def fail_record(*args, **kwargs):
            raise RuntimeError("simulated crash before ledger insert")
        with patch.object(banking_service, "_record", side_effect=fail_record):
            with self.assertRaisesRegex(RuntimeError, "simulated crash"):
                self.op("fault", "deposit", amount=99)
        self.assertEqual(self.balance(), 1000)
        self.assertEqual(len(self.operations()), 0)

    def test_parallel_unique_deposits_no_lost_updates(self):
        def deposit(i):
            return self.op(f"p-{i}", "deposit", amount=1)
        with ThreadPoolExecutor(max_workers=8) as pool:
            replies = list(pool.map(deposit, range(30)))
        self.assertTrue(all(a["status"] == "success" for a in replies))
        self.assertEqual(self.balance(), 1030)
        self.assertEqual(len(self.operations()), 30)

    def test_parallel_replays_apply_only_once(self):
        def try_once(_):
            return self.op("shared-id", "withdraw", amount=100)
        with ThreadPoolExecutor(max_workers=8) as pool:
            replies = list(pool.map(try_once, range(12)))
        self.assertTrue(all(a["status"] == "success" and a["balance"] == 900 for a in replies))
        self.assertEqual(self.balance(), 900)
        self.assertEqual(len(self.operations()), 1)

    def test_parallel_withdrawals_never_go_negative(self):
        def take(i):
            return self.op(f"take-{i}", "withdraw", amount=120)
        with ThreadPoolExecutor(max_workers=8) as pool:
            replies = list(pool.map(take, range(15)))
        self.assertEqual(sum(1 for r in replies if r["status"] == "success"), 8)
        self.assertEqual(sum(1 for r in replies if r.get("error", {}).get("code") == "INSUFFICIENT_FUNDS"), 7)
        self.assertEqual(self.balance(), 40)
        self.assertEqual(len(self.operations()), 15)

    def test_busy_database_returns_retriable_error_without_record(self):
        short = replace(self.settings, db_busy_timeout_ms=100)
        with database_connection(self.settings) as locking:
            locking.execute("BEGIN IMMEDIATE")
            try:
                result = process_banking_request(BankRequest("busy", "deposit", "A1001", 10), short)
                self.assertEqual(result["error"]["code"], "DATABASE_BUSY")
            finally:
                locking.rollback()
        self.assertEqual(self.balance(), 1000)
        self.assertEqual(len(self.operations()), 0)


if __name__ == "__main__":
    unittest.main()
